"""Umsatzlisten beliebiger Banken (seit 0.99): Lesen, Zuordnen, Merken, Doppelte, Karten ohne
IBAN. Alle Dateien sind erfunden."""

import json
from datetime import date, timedelta
from decimal import Decimal

import pytest
from auvo_erp.core_api import read_rows
from camtdata import KONTO, Tx, camt053
from test_bank import account, company, open_lines, sql, upload  # noqa: F401
from test_karte import card_csv, card_row

from auvo_erp_bank import tabular

URL = "/api/bank/imports"
D1, D2, D3 = "01.12.2026", "02.12.2026", "03.12.2026"
OTHER = "DE12500105170648489890"
HEAD = (
    "Buchungstag;Valutadatum;Buchungstext;Verwendungszweck;Beguenstigter/Zahlungspflichtiger;"
    "IBAN;Betrag;Waehrung;Info"
)


def bank_csv(*rows: str, head: str = HEAD, before: str = "") -> bytes:
    return (before + "\n".join([head, *rows]) + "\n").encode("cp1252")


def read(data: bytes, **changes) -> tabular.Report:
    table = read_rows(data)
    layout, _ = tabular.find(table, None)
    return tabular.parse(table, tabular.Layout(layout.header, layout.mapping, **changes))


def amounts(report: tabular.Report) -> list[str]:
    return [str(e.amount) for e, _ in report.rows]


# ---------- Lesen ----------


def test_betrag_mit_vorzeichen_und_vorgemerkte():
    r = read(
        bank_csv(
            f"{D1};{D1};Gutschrift;Rechnung 1;Müller;{OTHER};1.234,56;EUR;Umsatz gebucht",
            f"{D2};{D2};Lastschrift;Strom;Stadtwerke;;-80,00;EUR;Umsatz gebucht",
            f"{D3};;Karte;Tanken;Tankstelle;;-50,00;EUR;Umsatz vorgemerkt",
            ";;;;Summe;;;;",
        )
    )
    assert amounts(r) == ["1234.56", "-80.00"] and r.pending == 1 and r.ignored == 1
    entry = r.rows[0][0]
    assert (entry.counterparty_name, entry.counterparty_iban) == ("Müller", OTHER)
    assert entry.remittance == "Rechnung 1" and entry.info == "Gutschrift"
    assert not r.problems


def test_vorspann_empfaenger_zahler_und_saldo():
    head = (
        "Buchungsdatum;Status;Zahlungspflichtige*r;Zahlungsempfänger*in;Verwendungszweck;"
        "Betrag (€);Saldo"
    )
    before = f"Girokonto;{KONTO}\nZeitraum:;01.12.2026 - 03.12.2026\n\n"
    rows = (
        "03.12.26;Gebucht;Muster;Lieferant;Ware;-20,5;1.079,5",
        "02.12.26;Gebucht;Kunde;Muster;RE 1;100;1.100",
        "01.12.26;Gebucht;Muster;Bank;Gebühr;-5;1.000",
    )
    data = bank_csv(*rows, head=head, before=before)
    r = read(data)
    assert [e.counterparty_name for e, _ in r.rows] == ["Lieferant", "Kunde", "Bank"]
    assert r.balance_check == "ok" and r.closing == (Decimal("1079.50"), date(2026, 12, 3))
    table = read_rows(data)
    assert tabular.own_ibans(table, tabular.find(table, None)[0]) == {KONTO}
    assert read(data, flip=True).balance_check == "flipped"
    broken = bank_csv(*rows[:2], rows[2].replace("-5", "-6"), head=head)
    assert read(broken).balance_check == "ok"  # zum ältesten Betrag fehlt der Saldo davor
    broken = bank_csv(rows[0], rows[1].replace("1.100", "999"), rows[2], head=head)
    assert read(broken).balance_check == "mismatch" and read(broken).closing is None


@pytest.mark.parametrize(
    ("head", "rows"),
    [
        ("Datum;Zweck;Soll;Haben", ("2026-12-01;a;12,50;", "2026-12-02;b;;7,00")),
        ("Datum;Zweck;Soll;Haben", ("2026-12-01;a;-12,50;0,00", "2026-12-02;b;0,00;7,00")),
        ("Datum;Zweck;Umsatz;Soll/Haben", ("01-12-2026 10:15:00;a;12,50;S", "02-12-2026;b;7,00;H")),
        ("Datum;Zweck;Betrag", ("01/12/2026;a;12,50-", "02/12/2026;b;7,00")),
        ("Datum;Zweck;Betrag", ("01.12.2026;a;12,50 S", "02.12.2026;b;7,00 H")),
        ("Date,Description,Amount", ("2026-12-01,a,-12.50", "2026-12-02,b,7.00")),
    ],
)
def test_schreibweisen(head, rows):
    r = read(bank_csv(*rows, head=head))
    assert amounts(r) == ["-12.50", "7.00"], r.problems
    assert r.rows[0][0].booking_date == date(2026, 12, 1)


def test_nichts_faellt_still_weg():
    r = read(
        bank_csv(
            f"{D1};a;1,00;EUR",
            "31.02.2026;b;2,00;EUR",
            f"{D2};c;zwei;EUR",
            f"{D3};d;;EUR",
            head="Datum;Zweck;Betrag;Währung",
        )
    )
    assert amounts(r) == ["1.00"]
    assert [p.split(":")[0] for p in r.problems] == ["Zeile 3", "Zeile 4", "Zeile 5"]
    # gleiche Zeilen bleiben zwei Buchungen
    twice = read(bank_csv(f"{D1};a;1,00", f"{D1};a;1,00", head="Datum;Zweck;Betrag"))
    assert len({ref for _, ref in twice.rows}) == 2


def test_zuordnung_pruefen():
    table = read_rows(bank_csv(f"{D1};a;1,00", head="Datum;Zweck;Betrag"))

    def problem(mapping, header=0):
        return tabular.check_layout(table, tabular.Layout(header, mapping))

    assert problem({0: "date", 2: "amount"}) is None
    assert "Buchungstag" in problem({2: "amount"})
    assert "Betrag" in problem({0: "date", 2: "debit"})
    assert "mehrfach" in problem({0: "date", 1: "date", 2: "amount"})
    assert "getrennt" in problem({0: "date", 1: "debit", 2: "amount"})
    assert "nicht zur Datei" in problem({0: "date", 9: "amount"})
    assert "Überschriften" in problem({0: "date"}, header=50)


# ---------- Über die API ----------


def post(api, path: str, data: bytes, status: int, **body) -> dict:
    r = api.post(
        f"{URL}/{path}", files={"file": ("umsatz.csv", data)}, data={"data": json.dumps(body)}
    )
    assert r.status_code == status, r.text
    return r.json()


def look(api, data: bytes, status: int = 200, **body) -> dict:
    return post(api, "preview", data, status, **body)


def take(api, data: bytes, status: int = 201, **body) -> dict:
    return post(api, "table", data, status, **body)


def business(api, a: dict) -> dict:
    r = api.patch(f"/api/bank/accounts/{a['id']}", json={"business_only": True})
    assert r.status_code == 200, r.text
    return r.json()


ROWS = (
    f"{D1};{D1};Gutschrift;Rechnung 1;Müller;{OTHER};100,00;EUR;Umsatz gebucht",
    f"{D2};{D2};Lastschrift;Strom;Stadtwerke;;-80,00;EUR;Umsatz gebucht",
)


def test_einlesen_und_merken(api, db_url):
    a = business(api, account(api))
    data = bank_csv(*ROWS, before=f"Konto;{KONTO}\n")
    p = look(api, data)
    assert (
        p["account_id"] == a["id"] and not p["remembered"] and not p["guessed"]
    )  # über die IBAN erkannt
    assert p["result"]["rows"] == 2 and p["result"]["incoming"] == "100.00"
    assert open_lines(api) == []  # Vorschau speichert nichts
    result = take(api, data, account_id=a["id"], layout=p["layout"])
    assert (result["business"], result["outgoing"], result["known"]) == (2, 1, 0)
    assert {x["counterparty_name"] for x in open_lines(api)} == {"Müller", "Stadtwerke"}
    # beim nächsten Mal passt die Zuordnung, auch mit anderem Vorspann
    data = bank_csv(*ROWS, f"{D3};{D3};Karte;Papier;Laden;;-9,99;EUR;Umsatz gebucht")
    p = look(api, data, account_id=a["id"])
    assert p["remembered"]
    result = take(api, data, account_id=a["id"], layout=p["layout"])
    assert (result["business"], result["known"]) == (1, 2)
    stored = str(sql(db_url, "SELECT table_format FROM bank_accounts"))
    assert "Buchungstag" in stored and "Müller" not in stored
    # gleiche Überschriften, aber keine IBAN in der Datei: Konto nur vorgeschlagen
    p = look(api, bank_csv(*ROWS))
    assert p["account_id"] == a["id"] and p["remembered"] and p["guessed"]
    # gleiche Bank, aber die IBAN eines anderen Kontos: nicht raten, sondern fragen
    p = look(api, bank_csv(*ROWS, before=f"Konto;{OTHER}\n"))
    assert p["account_id"] is None and not p["guessed"]
    # andere Überschriften: neu zuordnen
    assert not look(api, bank_csv(f"{D1};1,00", head="Datum;Betrag"), account_id=a["id"])[
        "remembered"
    ]


def test_andere_formate_und_falsches_konto(api):
    a = account(api)
    assert look(api, card_csv([card_row("-5,00")]))["recognized"]
    assert look(api, camt053([Tx("1.00", date(2026, 12, 1))]))["recognized"]
    data = bank_csv(*ROWS, before=f"Konto;{OTHER}\n")
    assert "andere IBAN" in look(api, data, 422, account_id=a["id"])["detail"]
    assert look(api, data)["account_id"] is None
    look(api, b"%PDF-1.7", 422)
    p = look(api, bank_csv(*ROWS))
    assert p["account_id"] is None and p["result"]["rows"] == 2
    take(api, bank_csv(*ROWS), 422, layout=p["layout"])
    paypal = api.post(
        "/api/bank/accounts", json={"name": "PayPal", "kind": "paypal", "email": "a@example.com"}
    ).json()
    look(api, bank_csv(*ROWS), 422, account_id=paypal["id"])
    assert look(api, bank_csv("a;b", head="x;y"))["problem"]


def test_unstimmiges_nur_mit_bestaetigung(api):
    a = business(api, account(api))
    data = bank_csv(*ROWS, f"{D3};;;;;;kaputt;EUR;")
    p = look(api, data, account_id=a["id"])
    assert p["result"]["problems"] == ["Zeile 4: „kaputt“ ist keine Zahl"]
    body = {"account_id": a["id"], "layout": p["layout"]}
    assert "bestätigen" in take(api, data, 422, **body)["detail"]
    result = take(api, data, confirm=True, **body)
    assert result["business"] == 2 and result["other"] == 1


def test_privates_nur_als_pruefsumme(api, db_url):
    a = account(api)
    data = bank_csv(*ROWS)
    result = take(api, data, account_id=a["id"], layout=look(api, data)["layout"])
    assert result["business"] == 0 and len(result["private"]) == 2
    assert "Müller" not in str(sql(db_url, "SELECT * FROM bank_lines"))


def test_doppelte_aus_anderer_quelle(api):
    a = business(api, account(api))
    first = Tx("100.00", date(2026, 12, 1), "MUELLER GMBH", OTHER, "RE 1")
    upload(api, camt053([first, Tx("7.00", date(2026, 12, 1), "X", OTHER, "Y")]))
    third = f"{D1};{D1};Gutschrift;Anzahlung;Schulz;{KONTO};7,00;EUR;Umsatz gebucht"
    data = bank_csv(ROWS[0], ROWS[0], third)
    result = take(api, data, account_id=a["id"], layout=look(api, data)["layout"])
    # eine der zwei gleichen deckt der CAMT-Auszug; anderes Gegenkonto ist eine andere Buchung
    assert result["business"] == 2
    [double] = result["private"]
    assert double["duplicate"] and double["amount"] == "100.00"
    body = {"account_id": a["id"], "items": [double], "rule": False}
    assert api.post(f"{URL}/promote", json=body).json() == {"promoted": 1}
    assert api.post(f"{URL}/promote", json=body).json() == {"promoted": 0}
    assert len(open_lines(api)) == 5
    # zurück zu CAMT: auch dort wird nichts doppelt übernommen
    strom = Tx("80.00", date(2026, 12, 2), "SW", "", "Strom 12", debit=True)
    assert upload(api, camt053([strom]))["business"] == 1
    data = bank_csv(ROWS[1])
    result = take(api, data, account_id=a["id"], layout=look(api, data)["layout"])
    assert result["business"] == 0 and result["private"][0]["duplicate"]


def test_karte_ohne_iban(api):
    bank = business(api, account(api))
    r = api.post("/api/bank/accounts", json={"name": "Visa", "kind": "card", "business_only": True})
    assert r.status_code == 201 and r.json()["iban"] is None, r.text
    card = r.json()
    assert api.post("/api/bank/accounts", json={"name": "Giro"}).status_code == 422
    r = api.patch(f"/api/bank/accounts/{card['id']}", json={"kind": "bank"})
    assert r.status_code == 422
    # ohne IBAN bearbeiten, eine IBAN eintragen und wieder entfernen
    for iban, expected in (("", None), (OTHER, OTHER), ("", None)):
        r = api.patch(f"/api/bank/accounts/{card['id']}", json={"name": "Visa", "iban": iban})
        assert r.status_code == 200, r.text
        assert (r.json()["iban"] or "").replace(" ", "") == (expected or "")
    today = date.today()
    data = bank_csv(
        f"{today - timedelta(days=1):%d.%m.%Y};Hotel;250,00",
        f"{today:%d.%m.%Y};Ausgleich;-250,00",
        head="Datum;Beschreibung;Betrag",
    )
    layout = look(api, data)["layout"] | {"flip": True}
    take(api, data, account_id=card["id"], layout=layout)
    upload(api, camt053([Tx("250.00", today, "Kartenbank", "", debit=True)]))
    lines = {(x["account_id"], x["amount"]): x for x in open_lines(api)}
    settled = lines[(bank["id"], "-250.00")]
    [found] = settled["suggestion"]["transfers"]
    assert found["id"] == lines[(card["id"], "250.00")]["id"]
    r = api.post(f"/api/bank/lines/{settled['id']}/transfer", json={"line_id": found["id"]})
    assert r.status_code == 200, r.text
