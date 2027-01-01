"""Bank 0.44: Karten (C24-Umsätze als CSV, erfundene Daten) und Konten bearbeiten."""

import csv
import io
from datetime import date, timedelta
from decimal import Decimal

import pytest
from camtdata import KONTO, Tx, camt053
from test_bank import account, company, open_lines, upload  # noqa: F401
from test_paypal import csv_bytes as paypal_csv
from test_paypal import payment, paypal_account

from auvo_erp_bank import c24

TODAY = date.today()
CARD_IBAN = "DE09100100101234567890"  # erfunden, gültige Prüfziffer
CARD_SHOWN = "DE09 1001 0010 1234 5678 90"  # so gibt die API sie aus
HEADER = [
    "Transaktionstyp", "Buchungsdatum", "Karteneinsatz", "Betrag", "Zahlungsempfänger", "IBAN",
    "BIC", "Verwendungszweck", "Beschreibung", "Kontonummer", "Kontoname", "Kategorie",
    "Unterkategorie", "Bargeldabhebung",
]  # fmt: skip


def card_row(
    amount: str,
    *,
    typ: str = "Kartenzahlung",
    on: date = TODAY,
    time: str = "10:15",
    name: str = "Baumarkt Muster",
    iban: str = "",
    purpose: str = "",
    description: str = "Musterstadt DE",
    number: str = CARD_IBAN[-10:],
) -> list[str]:
    # wie im echten Export: Datenzeilen ohne die letzte Spalte „Bargeldabhebung“
    return [
        typ,
        on.strftime("%d.%m.%Y"),
        f"{on.strftime('%d.%m.%Y')} {time}" if time else "",
        f"{amount} €",
        name,
        iban,
        "MUSTDEFFXXX" if iban else "",
        purpose,
        description,
        number,
        "C24 Smartkonto",
        "Shopping",
        "Sonstiges",
    ]


def card_csv(rows: list[list[str]]) -> bytes:
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(HEADER)
    w.writerows(rows)
    return b"\xef\xbb\xbf" + out.getvalue().encode()


def top_up(on: date = TODAY) -> list[str]:
    return card_row(
        "200,00",
        typ="SEPA-Überweisung",
        on=on,
        time="",
        name="Muster Werbetechnik",
        iban=KONTO,
        purpose="Aufladung",
        description="",
    )


def card_account(api, **values) -> dict:
    data = {"name": "C24 Karte", "kind": "card", "iban": CARD_IBAN} | values
    r = api.post("/api/bank/accounts", json=data)
    assert r.status_code == 201, r.text
    return r.json()


def upload_card(api, data: bytes, status: int = 201, account_id: str | None = None) -> dict:
    form = {"account_id": account_id} if account_id else {}
    r = api.post(
        "/api/bank/imports", files={"file": ("Transaktionen.csv", data, "text/csv")}, data=form
    )
    assert r.status_code == status, r.text
    return r.json()


# ---------- Parser ----------


def test_parser():
    data = card_csv(
        [
            card_row("-12,34"),
            card_row("-12,34"),  # gleiche Zeile zweimal: zwei Buchungen
            card_row("-1.234,50", typ="Online-Kartenzahlung", name="Shop Muster"),
            top_up(),
            card_row("0,07", typ="Zinszahlung", time="", name="C24 Bank", description=""),
            card_row("", name="ohne Betrag"),
        ]
    )
    assert c24.looks_like(data)
    assert not c24.looks_like(paypal_csv([payment()]))
    report = c24.parse(data)
    assert report.account_number == "1234567890"
    assert report.other == 1
    assert [r.entry.amount for r in report.rows] == [
        Decimal("-12.34"), Decimal("-12.34"), Decimal("-1234.50"), Decimal("200.00"),
        Decimal("0.07"),
    ]  # fmt: skip
    first, second, online, topup, interest = report.rows
    assert first.ref != second.ref
    assert first.entry.info == f"Kartenzahlung {TODAY:%d.%m.%Y} 10:15"
    assert first.entry.counterparty_name == "Baumarkt Muster"
    assert first.entry.remittance == "Musterstadt DE"
    assert (topup.entry.counterparty_iban, topup.entry.info) == (KONTO, "SEPA-Überweisung")
    assert topup.entry.remittance == "Aufladung"
    assert interest.entry.info == "Zinszahlung"
    # gleiche Datei, gleiche Prüfsummen
    assert [r.ref for r in c24.parse(data).rows] == [r.ref for r in report.rows]

    mixed = card_csv([card_row("-1,00"), card_row("-2,00", number="9999999999")])
    with pytest.raises(c24.C24Error, match="mehrerer Konten"):
        c24.parse(mixed)
    with pytest.raises(c24.C24Error, match="keine Kontonummer"):
        c24.parse(card_csv([]))


# ---------- Einlesen ----------


def test_karte_einlesen_privat_und_erneut(api):
    r = upload_card(api, card_csv([card_row("-12,34")]), 422)
    assert "Keine Karte mit der Kontonummer 1234567890" in r["detail"]
    card = card_account(api)
    assert (card["kind"], card["iban"]) == ("card", CARD_SHOWN)
    # mehrere PayPal-Konten stören nicht: die Karte kommt über die Kontonummer
    paypal_account(api)
    paypal_account(api, email="zweites@muster-werbetechnik.example", name="PayPal 2")

    data = card_csv([card_row("-12,34"), card_row("-45,00", name="Tankstelle Muster")])
    result = upload_card(api, data)
    assert result["account_id"] == card["id"]
    assert (result["entries"], result["business"]) == (2, 0)
    assert len(result["private"]) == 2  # ohne Hinweis: nur als Prüfsumme
    assert open_lines(api) == []

    again = upload_card(api, data)
    assert (again["entries"], again["known"], again["private"]) == (2, 2, [])

    # falsches Konto gewählt
    r = upload_card(api, data, 422, account_id=account(api)["id"])
    assert "gehört zum Konto „C24 Karte“" in r["detail"]


def test_karte_rein_geschaeftlich(api):
    card_account(api, business_only=True)
    result = upload_card(api, card_csv([card_row("-12,34")]))
    assert result["business"] == 1
    [line] = open_lines(api)
    assert line["counterparty_name"] == "Baumarkt Muster"
    assert Decimal(line["amount"]) == Decimal("-12.34")


def test_aufladung_ist_umbuchung(api):
    giro = account(api)
    card = card_account(api)
    upload(
        api,
        camt053(
            [Tx("200.00", TODAY, name="C24 Bank", iban=CARD_IBAN, text="Aufladung", debit=True)]
        ),
    )
    result = upload_card(api, card_csv([top_up(TODAY + timedelta(days=1))]))
    assert result["business"] == 1  # eigenes Konto: nie privat
    lines = {x["account_id"]: x for x in open_lines(api)}
    giro_line, card_line = lines[giro["id"]], lines[card["id"]]
    [candidate] = card_line["suggestion"]["transfers"]
    assert candidate["id"] == giro_line["id"]
    r = api.post(f"/api/bank/lines/{card_line['id']}/transfer", json={"line_id": giro_line["id"]})
    assert r.status_code == 200, r.text
    assert open_lines(api) == []


# ---------- Konten bearbeiten ----------


def test_konto_bearbeiten(api):
    giro = account(api)
    r = api.patch(
        f"/api/bank/accounts/{giro['id']}",
        json={"name": "C24", "kind": "card", "iban": CARD_IBAN, "bic": "mustdeffxxx"},
    )
    assert r.status_code == 200, r.text
    assert (r.json()["name"], r.json()["kind"], r.json()["iban"], r.json()["bic"]) == (
        "C24", "card", CARD_SHOWN, "MUSTDEFFXXX",
    )  # fmt: skip
    r = api.patch(f"/api/bank/accounts/{giro['id']}", json={"kind": "paypal"})
    assert r.status_code == 422 and "PayPal" in r.text
    r = api.patch(f"/api/bank/accounts/{giro['id']}", json={"iban": "DE00123"})
    assert r.status_code == 422 and "ungültig" in r.text

    # nach dem ersten Einlesen bleibt die IBAN
    upload_card(api, card_csv([card_row("-12,34")]))
    r = api.patch(f"/api/bank/accounts/{giro['id']}", json={"iban": KONTO})
    assert r.status_code == 409 and "nicht mehr ändern" in r.text
    r = api.patch(f"/api/bank/accounts/{giro['id']}", json={"iban": CARD_IBAN, "name": "Karte"})
    assert r.status_code == 200 and r.json()["name"] == "Karte"

    # zweites Konto mit derselben IBAN
    other = account(api, iban=KONTO)
    r = api.patch(f"/api/bank/accounts/{other['id']}", json={"iban": CARD_IBAN})
    assert r.status_code == 409

    pp = paypal_account(api)
    r = api.patch(f"/api/bank/accounts/{pp['id']}", json={"email": "Neu@Muster.example"})
    assert r.status_code == 200 and r.json()["email"] == "neu@muster.example"
    r = api.patch(f"/api/bank/accounts/{pp['id']}", json={"kind": "bank"})
    assert r.status_code == 422

    audit = api.get("/api/audit", params={"entity_type": "bank.account", "entity_id": giro["id"]})
    assert audit.status_code == 200, audit.text
    assert any("C24" in e["summary"] for e in audit.json()["items"])
