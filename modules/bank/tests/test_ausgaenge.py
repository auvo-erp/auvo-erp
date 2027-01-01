"""Bank 0.4: Ausgänge einlesen und Eingangsrechnungen zuordnen, ohne Beleg kontieren (Modul
Konten), Regeln mit Konto, Umbuchungen zwischen eigenen Konten, Schnittstelle für die EÜR.

Braucht die Module Eingangsrechnungen und Konten; ohne sie werden die Tests übersprungen."""

import json
from datetime import date, timedelta
from decimal import Decimal

import pytest

pytest.importorskip("auvo_erp_eingangsrechnungen")
pytest.importorskip("auvo_erp_buchhaltung")

from auvo_erp import core_api  # noqa: E402
from auvo_erp.modules import AuvoModule, ModuleContext, ModuleManifest  # noqa: E402
from auvo_erp_angebote import AngeboteModul  # noqa: E402
from auvo_erp_artikel import ArtikelModul  # noqa: E402
from auvo_erp_auftraege import AuftraegeModul  # noqa: E402
from auvo_erp_buchhaltung import BuchhaltungModul  # noqa: E402
from auvo_erp_eingangsrechnungen import EingangsrechnungenModul  # noqa: E402
from auvo_erp_rechnungen import RechnungenModul  # noqa: E402
from camtdata import KONTO, PRIVAT_IBAN, Tx, camt053  # noqa: E402
from fastapi import APIRouter  # noqa: E402
from test_bank import (  # noqa: E402
    account,
    company,  # noqa: F401
    invoice,
    open_lines,
    party,
    sql,
    upload,
)

from auvo_erp_bank import BankModul, public  # noqa: E402

TODAY = date.today()
ER = "/api/eingangsrechnungen/invoices"
LIEFERANT_IBAN = "DE75512108001245126199"
VERSICHERUNG_IBAN = "DE12500105170648489890"
TAGESGELD = "DE02100100109307118603"
HAUSBANK = "DE02300209000106531065"
SUPPLIER = {
    "kind": "company",
    "company_name": "Textil Großhandel Nord GmbH",
    "is_customer": False,
    "is_supplier": True,
    "addresses": [
        {"kind": "billing", "street": "Speicherweg 4", "postal_code": "28195", "city": "Bremen"}
    ],
}
# 2 × 10,00 € + 19 % = 23,80 €; 5,00 € + 7 % = 5,35 €; zusammen 29,15 €
LINES = [
    {"name": "T-Shirt weiß, M", "quantity": 2, "unit_price": "10.00", "tax_rate": 19},
    {"name": "Fachbuch", "quantity": 1, "unit_price": "5.00", "tax_rate": 7},
]

# ---------- Prüfmodul: macht auvo_erp_bank.public über Routen erreichbar ----------

router = APIRouter(dependencies=[core_api.require("bank.read")])


@router.get("/bookings")
async def bookings(session: core_api.Session) -> dict:
    start, end = date(TODAY.year - 1, 1, 1), date(TODAY.year + 1, 12, 31)
    items = await public.account_bookings(session, start, end)
    return {
        "items": [
            {"amount": str(b.amount), "account": b.account, "tax_rate": b.tax_rate, "text": b.text}
            for b in items
        ],
        "unsettled": await public.unsettled_count(session, start, end),
    }


@router.get("/coverage")
async def coverage(session: core_api.Session, year: int) -> list[dict]:
    return [
        {"name": c.name, "until": str(c.covered_until), "months": sorted(c.months)}
        for c in await public.statement_coverage(session, year)
    ]


class PruefModul(AuvoModule):
    manifest = ModuleManifest(id="pruef", name="Prüfung", version="0.1.0", depends=["bank"])

    def register(self, ctx: ModuleContext) -> None:
        ctx.add_router(router)


@pytest.fixture
def module_candidates():
    return [
        ("artikel", lambda: ArtikelModul),
        ("angebote", lambda: AngeboteModul),
        ("auftraege", lambda: AuftraegeModul),
        ("rechnungen", lambda: RechnungenModul),
        ("buchhaltung", lambda: BuchhaltungModul),
        ("eingangsrechnungen", lambda: EingangsrechnungenModul),
        ("bank", lambda: BankModul),
        ("pruef", lambda: PruefModul),
    ]


def supplier(api, **values) -> dict:
    r = api.post("/api/parties", json=SUPPLIER | values)
    assert r.status_code == 201, r.text
    return r.json()


def booked(api, p: dict, **values) -> dict:
    data = {"lines": LINES, "invoice_date": str(TODAY), "supplier_number": "RE-4711"}
    r = api.post(ER, json=data | {"party_id": p["id"]} | values)
    assert r.status_code == 201, r.text
    inv = r.json()
    r = api.post(
        f"{ER}/{inv['id']}/files",
        files={"file": ("rechnung.pdf", f"%PDF-1.4 {inv['id']}".encode(), "application/pdf")},
    )
    assert r.status_code == 201, r.text
    r = api.post(f"{ER}/{inv['id']}/book")
    assert r.status_code == 200, r.text
    return r.json()


def out(amount: str, **values) -> Tx:
    """Ausgang an den Lieferanten."""
    data = {"name": "Textil Großhandel Nord", "iban": LIEFERANT_IBAN} | values
    return Tx(amount, TODAY, debit=True, **data)


# ---------- Eingangsrechnungen ----------


def test_ausgang_bezahlt_eingangsrechnung(api, db_url):
    p = supplier(api)
    inv = booked(api, p)
    account(api)
    result = upload(api, camt053([out("29.15", text="Rechnung RE-4711")]))
    assert (result["business"], result["outgoing"], result["private"]) == (1, 1, [])

    [line] = open_lines(api)
    assert line["amount"] == "-29.15"
    s = line["suggestion"]
    assert s["reasons"] == ["purchase_ref"]
    assert s["purchase_preselected"] == [inv["id"]]
    assert s["purchases"][0]["supplier"] == "Textil Großhandel Nord GmbH"
    assert s["purchases"][0]["supplier_number"] == "RE-4711"
    assert s["invoices"] == [] and s["preselected"] == []

    url = f"/api/bank/lines/{line['id']}"
    # Ausgänge bezahlen keine Rechnungen an Kunden
    r = api.post(f"{url}/invoices", json={"allocations": [{"invoice_id": inv["id"], "amount": 1}]})
    assert r.status_code == 422
    r = api.post(
        f"{url}/purchases", json={"allocations": [{"invoice_id": inv["id"], "amount": 20}]}
    )
    assert r.status_code == 422 and "Verteilt sind 20,00 €" in r.json()["detail"]

    r = api.post(
        f"{url}/purchases", json={"allocations": [{"invoice_id": inv["id"], "amount": "29.15"}]}
    )
    assert r.status_code == 200, r.text
    done = r.json()
    assert done["status"] == "done" and done["result"] == "invoice"
    assert [(x["module"], x["invoice_number"]) for x in done["payments"]] == [
        ("eingangsrechnungen", inv["number"])
    ]
    paid = api.get(f"{ER}/{inv['id']}").json()
    assert paid["status"] == "paid"
    assert [x["source"] for x in paid["payments"]] == ["bank"]
    # Gegenkonto beim Lieferanten gelernt
    banks = api.get(f"/api/parties/{p['id']}").json()["bank_accounts"]
    assert [b["iban"].replace(" ", "") for b in banks] == [LIEFERANT_IBAN]

    # rückgängig: Zahlung in den Eingangsrechnungen wieder entfernt
    r = api.post(f"{url}/undo")
    assert r.status_code == 200 and r.json()["status"] == "open"
    assert api.get(f"{ER}/{inv['id']}").json()["status"] == "open"


def test_lieferant_ueber_konto_und_skonto(api):
    p = supplier(api)
    inv = booked(api, p, skonto_percent=2, skonto_days=10, supplier_number="RE-9")
    assert inv["skonto_amount"] == "0.58"
    other = booked(api, p, supplier_number="RE-10")
    account(api)
    r = api.post(
        f"/api/parties/{p['id']}/bank-accounts", json={"iban": LIEFERANT_IBAN, "holder": "Nord"}
    )
    assert r.status_code == 201, r.text
    # ohne Nummer im Text: über das Konto des Lieferanten, Betrag mit Skonto passt zu RE-9
    upload(api, camt053([out("28.57", text="Sammelzahlung")]))
    [line] = open_lines(api)
    s = line["suggestion"]
    assert "supplier_iban" in s["reasons"]
    assert {c["id"] for c in s["purchases"]} == {inv["id"], other["id"]}
    assert s["purchase_preselected"] == [inv["id"]] and s["purchase_skonto"] is True

    r = api.post(
        f"/api/bank/lines/{line['id']}/purchases",
        json={
            "allocations": [{"invoice_id": inv["id"], "amount": "28.57", "skonto_rest": True}],
            "learn": False,
        },
    )
    assert r.status_code == 200, r.text
    detail = api.get(f"{ER}/{inv['id']}").json()
    assert detail["status"] == "paid"
    assert sorted((x["method"], x["amount"]) for x in detail["payments"]) == [
        ("skonto", "0.58"),
        ("transfer", "28.57"),
    ]
    assert api.get(f"{ER}/{other['id']}").json()["status"] == "open"


def test_erfasste_zahlung_und_gutschrift(api):
    p = supplier(api)
    inv = booked(api, p)
    account(api)
    r = api.post(
        f"{ER}/{inv['id']}/payments",
        json={"paid_on": str(TODAY), "amount": "29.15", "method": "transfer"},
    )
    assert r.status_code == 201, r.text
    credit = booked(api, p, kind="credit_note", supplier_number="GS-2026-1")
    upload(
        api,
        camt053(
            [
                out("29.15", text="Danke"),
                Tx(
                    "29.15",
                    TODAY,
                    name="Textil Nord",
                    iban=LIEFERANT_IBAN,
                    text="Gutschrift GS-2026-1",
                ),
            ]
        ),
    )
    lines = {x["amount"]: x for x in open_lines(api)}
    # Ausgang: von Hand erfasste Zahlung in den Eingangsrechnungen
    s = lines["-29.15"]["suggestion"]
    assert [(c["module"], c["invoice_id"]) for c in s["payments"]] == [
        ("eingangsrechnungen", inv["id"])
    ]
    r = api.post(
        f"/api/bank/lines/{lines['-29.15']['id']}/match",
        json={"payment_ids": [s["payments"][0]["id"]], "module": "eingangsrechnungen"},
    )
    assert r.status_code == 200 and r.json()["result"] == "matched"
    assert [x["source"] for x in api.get(f"{ER}/{inv['id']}").json()["payments"]] == ["bank"]

    # Eingang: Erstattung der Gutschrift
    s = lines["29.15"]["suggestion"]
    assert s["purchase_preselected"] == [credit["id"]] and "purchase_ref" in s["reasons"]
    url = f"/api/bank/lines/{lines['29.15']['id']}/purchases"
    r = api.post(url, json={"allocations": [{"invoice_id": inv["id"], "amount": "29.15"}]})
    assert r.status_code == 422 and "erstattet Gutschriften" in r.json()["detail"]
    r = api.post(url, json={"allocations": [{"invoice_id": credit["id"], "amount": "29.15"}]})
    assert r.status_code == 200, r.text
    assert api.get(f"{ER}/{credit['id']}").json()["status"] == "paid"


def test_zahlung_mit_mahngebuehr(api, db_url):
    p = supplier(api)
    inv = booked(api, p)
    fee = booked(
        api,
        p,
        supplier_number="MA-1",
        lines=[{"name": "Mahngebühr", "quantity": 1, "unit_price": "2.50", "tax_rate": 0}],
    )
    account(api)
    upload(api, camt053([out("31.65", text="Rechnung RE-4711 zzgl. Mahngebuehr")]))
    [line] = open_lines(api)
    s = line["suggestion"]
    # die Mahnung desselben Lieferanten wird mit angeboten und passt genau dazu
    assert [(c["id"], c["why"]) for c in s["purchases"]] == [
        (inv["id"], "ref"),
        (fee["id"], "supplier"),
    ]
    assert s["purchase_preselected"] == [inv["id"], fee["id"]]
    allocations = [
        {"invoice_id": inv["id"], "amount": "29.15"},
        {"invoice_id": fee["id"], "amount": "2.50"},
    ]
    r = api.post(f"/api/bank/lines/{line['id']}/purchases", json={"allocations": allocations})
    assert r.status_code == 200, r.text
    for x in (inv, fee):
        assert api.get(f"{ER}/{x['id']}").json()["status"] == "paid"


def test_privat_wird_nach_buchen_der_rechnung_erkannt(api, db_url):
    # erst eingelesen, als es die Eingangsrechnung noch nicht gab: privat (nur Prüfsumme)
    account(api)
    data = camt053([out("29.15", name="Unbekannt", iban=VERSICHERUNG_IBAN, text="RE-4711")])
    first = upload(api, data)
    assert first["business"] == 0 and len(first["private"]) == 1
    assert first["private"][0]["recognized"] is False

    # Rechnung gebucht, Auszug noch einmal: angeboten (nicht automatisch übernommen)
    booked(api, supplier(api))
    again = upload(api, data)
    assert (again["business"], again["known"]) == (0, 0)
    [item] = again["private"]
    assert item["recognized"] is True and item["amount"] == "-29.15"
    assert open_lines(api) == []
    r = api.post(
        "/api/bank/imports/promote",
        json={"account_id": again["account_id"], "items": [item]},
    )
    assert r.json() == {"promoted": 1}
    [line] = open_lines(api)
    assert line["suggestion"]["reasons"] == ["purchase_ref"]

    # danach ganz normal „schon bekannt“
    third = upload(api, data)
    assert (third["known"], third["private"]) == (1, [])


def test_private_regel_bleibt_beim_erneuten_einlesen(api, db_url):
    account(api)
    r = api.post(
        "/api/bank/rules",
        json={"kind": "iban", "pattern": VERSICHERUNG_IBAN, "classification": "private"},
    )
    assert r.status_code == 201, r.text
    data = camt053([out("29.15", name="Unbekannt", iban=VERSICHERUNG_IBAN, text="RE-4711")])
    first = upload(api, data)
    assert first["private_rule"] == 1
    booked(api, supplier(api))
    again = upload(api, data)
    assert (again["private"], again["private_rule"], again["known"]) == ([], 1, 0)


# ---------- Ohne Beleg ----------


def test_ohne_beleg_kontieren_mit_regel(api, db_url):
    account(api)
    data = camt053([Tx("84.20", TODAY, name="Versicherung AG", iban=VERSICHERUNG_IBAN, debit=True)])
    first = upload(api, data)
    assert first["business"] == 0 and len(first["private"]) == 1
    r = api.post(
        "/api/bank/imports/promote",
        json={"account_id": first["account_id"], "items": first["private"]},
    )
    assert r.json() == {"promoted": 1}
    [line] = open_lines(api)
    url = f"/api/bank/lines/{line['id']}/other"

    r = api.post(url, json={"note": "Betriebshaftpflicht"})
    assert r.status_code == 422 and r.json()["detail"][0]["loc"] == ["body", "account"]
    r = api.post(url, json={"account": "1234"})
    assert r.json()["detail"][0]["msg"] == "Konto 1234 gibt es nicht"
    r = api.post(url, json={"account": "4360", "tax_rate": "19", "rule": True})
    assert r.status_code == 200, r.text
    done = r.json()
    assert (done["result"], done["account"], done["account_label"]) == (
        "other",
        "4360",
        "Versicherungen",
    )
    assert done["tax_rate"] == "19.00"
    [rule] = api.get("/api/bank/rules").json()
    assert (rule["kind"], rule["account"], rule["tax_rate"]) == ("iban", "4360", "19.00")
    assert rule["account_label"] == "Versicherungen"

    # nächster Monat: über die Regel geschäftlich, Konto vorbelegt
    later = TODAY + timedelta(days=31)
    nxt = upload(
        api,
        camt053([Tx("84.20", later, name="Versicherung AG", iban=VERSICHERUNG_IBAN, debit=True)]),
    )
    assert nxt["business"] == 1
    [line] = open_lines(api)
    assert (line["suggestion"]["account"], line["suggestion"]["tax_rate"]) == ("4360", "19.00")
    assert "rule_business" in line["suggestion"]["reasons"]

    # für die EÜR: kontierte Buchungen und noch offene
    r = api.get("/api/pruef/bookings").json()
    assert r["items"] == [
        {"amount": "-84.20", "account": "4360", "tax_rate": "19.00", "text": None}
    ]
    assert r["unsettled"] == 1

    # rückgängig: Konto weg, wieder offen
    r = api.post(f"/api/bank/lines/{done['id']}/undo")
    assert r.json()["status"] == "open" and r.json()["account"] is None


def test_regel_mit_konto_und_filter(api, db_url):
    r = api.post(
        "/api/bank/rules",
        json={
            "kind": "text",
            "pattern": "Kontoführung",
            "classification": "private",
            "account": "4970",
        },
    )
    assert r.status_code == 422 and r.json()["detail"][0]["loc"] == ["body", "account"]
    r = api.post(
        "/api/bank/rules",
        json={
            "kind": "text",
            "pattern": "Kontoführung",
            "classification": "business",
            "tax_rate": "19",
        },
    )
    assert r.json()["detail"][0]["loc"] == ["body", "tax_rate"]
    r = api.post(
        "/api/bank/rules",
        json={
            "kind": "text",
            "pattern": "Kontoführung",
            "classification": "business",
            "account": "4970",
        },
    )
    assert r.status_code == 201, r.text

    account(api)
    result = upload(
        api,
        camt053(
            [
                Tx(
                    "9.90",
                    TODAY,
                    name="Hausbank",
                    iban=HAUSBANK,
                    text="Kontoführung 11/2026",
                    debit=True,
                ),
                Tx("15.00", TODAY, name="Kunde", text="Erstattung Porto"),
            ]
        ),
    )
    r = api.post(
        "/api/bank/imports/promote",
        json={"account_id": result["account_id"], "items": result["private"]},
    )
    assert r.json() == {"promoted": 1}
    assert {x["amount"] for x in api.get("/api/bank/lines?direction=out").json()["items"]} == {
        "-9.90"
    }
    [fee] = api.get("/api/bank/lines?direction=out").json()["items"]
    assert fee["suggestion"]["account"] == "4970"

    # alte Erledigung ohne Konto (wie vor 0.4): Filter „nicht kontiert“
    [refund] = api.get("/api/bank/lines?direction=in").json()["items"]
    sql(
        db_url,
        "UPDATE bank_lines SET status = 'done', result = 'other', note = 'alt' WHERE id = :id",
        {"id": refund["id"]},
    )
    r = api.get("/api/bank/lines?status=done&unassigned=true").json()
    assert [x["id"] for x in r["items"]] == [refund["id"]]
    # Widget „Bankbuchungen“ (seit 0.6) zählt sie mit dem Modul Buchhaltung
    d = api.get("/api/bank/dashboard").json()
    assert (d["open_count"], d["unassigned_count"]) == (1, 1)


def test_ohne_modul_konten_reicht_die_notiz(api):
    assert api.post("/api/modules/buchhaltung/deactivate", json={}).status_code == 200
    account(api)
    result = upload(api, camt053([Tx("15.00", TODAY, name="Kunde", text="Erstattung")]))
    r = api.post(
        "/api/bank/imports/promote",
        json={"account_id": result["account_id"], "items": result["private"]},
    )
    [line] = open_lines(api)
    url = f"/api/bank/lines/{line['id']}/other"
    r = api.post(url, json={})
    assert r.status_code == 422 and r.json()["detail"][0]["loc"] == ["body", "note"]
    r = api.post(url, json={"account": "4970", "note": "x"})
    assert r.json()["detail"][0]["msg"] == "Modul Buchhaltung ist nicht aktiv"
    r = api.post(url, json={"note": "Erstattung Porto"})
    assert r.status_code == 200 and r.json()["account"] is None
    assert api.get("/api/bank/ledger-accounts?q=4970").json() == []


# ---------- Umbuchungen ----------


def test_umbuchung_zwischen_eigenen_konten(api):
    giro = account(api)
    r = api.post("/api/bank/accounts", json={"name": "Tagesgeld", "iban": TAGESGELD})
    assert r.status_code == 201
    upload(api, camt053([Tx("500.00", TODAY, name="Eigenes Konto", iban=TAGESGELD, debit=True)]))
    result = upload(
        api,
        camt053(
            [Tx("500.00", TODAY + timedelta(days=1), name="Testfirma", iban=KONTO)],
            iban=TAGESGELD,
        ),
    )
    assert result["business"] == 1
    lines = {x["account_id"]: x for x in open_lines(api)}
    out_line = lines[giro["id"]]
    assert "own_account" in out_line["suggestion"]["reasons"]
    [candidate] = out_line["suggestion"]["transfers"]
    assert candidate["account_name"] == "Tagesgeld" and candidate["amount"] == "500.00"

    url = f"/api/bank/lines/{out_line['id']}/transfer"
    r = api.post(url, json={"line_id": out_line["id"]})
    assert r.status_code == 422
    r = api.post(url, json={"line_id": candidate["id"]})
    assert r.status_code == 200, r.text
    assert r.json()["result"] == "transfer" and r.json()["transfer"]["id"] == candidate["id"]
    assert open_lines(api) == []
    # nicht in der EÜR
    assert api.get("/api/pruef/bookings").json() == {"items": [], "unsettled": 0}

    # rückgängig öffnet beide
    r = api.post(f"/api/bank/lines/{candidate['id']}/undo")
    assert r.status_code == 200
    assert len(open_lines(api)) == 2
    assert Decimal(lines[r.json()["account_id"]]["amount"]) == Decimal("500.00")


# ---------- PayPal-Gebühren (seit 0.5) ----------


def test_paypal_gebuehr_auf_konto_4970(api):
    from test_paypal import csv_bytes, payment, paypal_account, upload_csv

    paypal_account(api, business_only=True)
    result = upload_csv(api, csv_bytes([payment()]))
    assert (result["business"], result["fees"]) == (1, 1)
    [fee] = api.get("/api/bank/lines", params={"status": "done"}).json()["items"]
    assert (fee["account"], fee["tax_rate"], fee["note"]) == ("4970", None, None)
    assert fee["account_label"]
    r = api.get("/api/pruef/bookings")
    assert [(b["amount"], b["account"]) for b in r.json()["items"]] == [("-2.79", "4970")]


def test_kleinbeleg_mit_karte_ueber_betrag_und_datum(api):
    """Der Händler heißt im Kontoauszug anders als auf dem Bon (seit 0.66)."""

    def receipt(n: int, gross: str, paid_with: str = "card", days: int = 2) -> dict:
        data = {
            "supplier": f"Baumarkt {n}",
            "day": str(TODAY - timedelta(days=days)),
            "category": "werkzeug",
            "paid_with": paid_with,
            "amounts": [{"tax_rate": 19, "gross": gross}],
        }
        r = api.post(
            "/api/eingangsrechnungen/receipts",
            data={"data": json.dumps(data)},
            files={"file": ("bon.jpg", b"\xff\xd8\xff" + str(n).encode(), "image/jpeg")},
        )
        assert r.status_code == 201, r.text
        r = api.post(f"{ER}/{r.json()['id']}/book")
        assert r.status_code == 200, r.text
        return r.json()

    inv = receipt(1, "11.90")
    receipt(2, "22.90", days=30)  # zu lange her
    account(api)
    shop = {"name": "BM SAGT DANKE 0815", "iban": None}
    result = upload(
        api, camt053([out("11.90", **shop), out("11.91", **shop), out("22.90", **shop)])
    )
    assert result["business"] == 1  # nur der passende Betrag, der Rest bleibt privat
    [line] = open_lines(api)
    s = line["suggestion"]
    assert s["reasons"] == ["receipt"] and s["purchase_preselected"] == [inv["id"]]
    r = api.post(
        f"/api/bank/lines/{line['id']}/purchases",
        json={"allocations": [{"invoice_id": inv["id"], "amount": "11.90"}]},
    )
    assert r.status_code == 200, r.text
    assert api.get(f"{ER}/{inv['id']}").json()["status"] == "paid"


def test_eingelesene_auszuege_je_konto(api):
    """Für den Jahresabschluss: Stand des Auszugs und Monate mit geschäftlichen Buchungen."""
    p = party(api)
    inv = invoice(api, p)
    account(api)
    url, params = "/api/pruef/coverage", {"year": TODAY.year}
    assert api.get(url, params=params).json() == [
        {"name": "Geschäftskonto", "until": "None", "months": []}
    ]
    data = camt053(
        [
            Tx("119.00", TODAY, text=f"Rechnung {inv['number']}"),
            Tx("50.00", TODAY - timedelta(days=40), name="Oma Erna", iban=PRIVAT_IBAN, text="x"),
        ],
        balance=("2500.00", TODAY),
    )
    upload(api, data)
    assert api.get(url, params=params).json() == [
        {"name": "Geschäftskonto", "until": str(TODAY), "months": [TODAY.month]}
    ]
    assert api.get(url, params={"year": TODAY.year - 1}).json()[0]["months"] == []
