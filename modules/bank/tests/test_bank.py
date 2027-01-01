"""Bank über die API: Konten, Einlesen, Einordnung, Zuordnung zu Rechnungen, Skonto, erfasste
Zahlungen, privat, Regeln, Rückgängig."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from auvo_erp import core_api
from camtdata import KONTO, KUNDE_IBAN, PRIVAT_IBAN, Tx, camt053
from sqlalchemy import create_engine, text

import auvo_erp_bank.models  # noqa: F401 – Tabellen in den Metadaten

TODAY = date.today()
TABLES = ["bank_accounts", "bank_line_payments", "bank_lines", "bank_rules", "bank_transfers"]
FIRMA = {
    "kind": "company",
    "company_name": "Musterfirma GmbH",
    "payment_terms_days": 30,
    "addresses": [
        {"kind": "billing", "street": "Hafenstraße 3", "postal_code": "20457", "city": "Hamburg"}
    ],
}
COMPANY = {
    "company_name": "Muster Werbetechnik",
    "street": "Musterweg 1",
    "postal_code": "12345",
    "city": "Musterstadt",
    "small_business": False,
    # Rechnungen ab 0.11 schreiben ZUGFeRD fest: Steuernummer oder USt-IdNr. ist Pflicht
    "vat_id": "DE123456789",
}


def sql(db_url: str, query: str, params: dict | None = None) -> list:
    engine = create_engine(db_url)
    try:
        with engine.begin() as conn:
            conn.execute(
                text("SELECT set_config('app.tenant_id', (SELECT id::text FROM tenants), true)")
            )
            result = conn.execute(text(query), params or {})
            return result.all() if result.returns_rows else []
    finally:
        engine.dispose()


@pytest.fixture(autouse=True)
def company(api):
    assert api.put("/api/company", json=COMPANY).status_code == 200


def party(api, data=FIRMA) -> dict:
    # „Nur PDF“: Rechnungen ohne E-Rechnung, die Tests brauchen keinen KoSIT-Prüfdienst
    r = api.post("/api/parties", json={"invoice_format": "pdf"} | data)
    assert r.status_code == 201, r.text
    return r.json()


def invoice(api, p: dict, gross="119.00", **values) -> dict:
    lines = [{"kind": "free", "name": "Folierung", "unit_price_gross": gross}]
    r = api.post("/api/rechnungen/invoices", json={"party_id": p["id"], "lines": lines} | values)
    assert r.status_code == 201, r.text
    r = api.post(f"/api/rechnungen/invoices/{r.json()['id']}/finalize")
    assert r.status_code == 200, r.text
    return r.json()


def account(api, iban=KONTO) -> dict:
    r = api.post("/api/bank/accounts", json={"name": "Geschäftskonto", "iban": iban})
    assert r.status_code == 201, r.text
    return r.json()


def upload(api, data: bytes, status: int = 201) -> dict:
    r = api.post("/api/bank/imports", files={"file": ("auszug.xml", data, "application/xml")})
    assert r.status_code == status, r.text
    return r.json()


def open_lines(api) -> list[dict]:
    r = api.get("/api/bank/lines")
    assert r.status_code == 200, r.text
    return r.json()["items"]


def get_invoice(api, inv: dict) -> dict:
    return api.get(f"/api/rechnungen/invoices/{inv['id']}").json()


# ---------- Datenbank ----------


def test_migration_entspricht_dem_modell(db_url):
    engine = create_engine(db_url)
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), core_api.Base.metadata)
    engine.dispose()
    assert [d for d in diff if "bank_" in repr(d)] == [], diff


def test_alle_tabellen_mit_rls(db_url):
    rows = sql(
        db_url,
        "SELECT relname, relrowsecurity AND relforcerowsecurity FROM pg_class "
        "WHERE relname LIKE 'bank\\_%' AND relkind = 'r'",
    )
    assert sorted(rows) == [(t, True) for t in TABLES]


# ---------- Konten ----------


def test_konten(api):
    r = api.post("/api/bank/accounts", json={"name": "X", "iban": "DE89370400440532013001"})
    assert r.status_code == 422 and r.json()["detail"][0]["loc"] == ["body", "iban"]
    a = account(api, "de89 3704 0044 0532 0130 00")
    assert a["iban"] == "DE89 3704 0044 0532 0130 00" and a["open_count"] == 0
    assert api.post("/api/bank/accounts", json={"name": "Y", "iban": KONTO}).status_code == 409
    r = api.patch(f"/api/bank/accounts/{a['id']}", json={"archived": True})
    assert r.json()["archived"] is True
    assert api.get("/api/bank/accounts").json() == []
    upload(api, camt053([Tx("1.00", TODAY)]), status=422)  # archiviert


def test_unbekanntes_konto_und_falsche_datei(api):
    r = api.post("/api/bank/imports", files={"file": ("a.xml", camt053([]), "application/xml")})
    assert r.status_code == 422 and "Kein Konto mit der IBAN" in r.json()["detail"]
    r = api.post("/api/bank/imports", files={"file": ("a.xml", b"<x/>", "application/xml")})
    assert r.status_code == 422 and "kein Kontoauszug" in r.json()["detail"]


# ---------- Einlesen und zuordnen ----------


def test_einlesen_einordnen_und_zuordnen(api, db_url):
    p = party(api)
    inv = invoice(api, p)
    account(api)
    data = camt053(
        [
            Tx("119.00", TODAY, text=f"Rechnung {inv['number']}"),
            Tx("50.00", TODAY, name="Oma Erna", iban=PRIVAT_IBAN, text="Geburtstag"),
            Tx("49.90", TODAY, name="Stromversorger AG", debit=True),
            Tx("10.00", TODAY, status="PDNG"),
        ],
        balance=("2500.00", TODAY),
    )
    result = upload(api, data)
    assert {k: result[k] for k in ("entries", "business", "known", "outgoing", "pending")} == {
        "entries": 4,
        "business": 1,
        "known": 0,
        "outgoing": 0,
        "pending": 1,
    }
    # seit 0.4 werden Ausgänge eingelesen; ohne Hinweis auf geschäftlich sind sie privat
    names = [x["counterparty_name"] for x in result["private"]]
    assert names == ["Oma Erna", "Stromversorger AG"]
    assert (result["balance"], result["balance_date"]) == ("2500.00", str(TODAY))

    # privat: nur die Prüfsumme gespeichert
    rows = sql(db_url, "SELECT status, amount, counterparty_name, remittance FROM bank_lines")
    assert sorted(rows, key=lambda r: r[0]) == [
        ("open", Decimal("119.00"), "Musterfirma GmbH", f"Rechnung {inv['number']}"),
        ("private", None, None, None),
        ("private", None, None, None),
    ]
    # noch einmal einlesen: alles bekannt
    again = upload(api, data)
    assert (again["business"], again["known"], again["private"]) == (0, 3, [])

    [line] = open_lines(api)
    s = line["suggestion"]
    assert s["reasons"] == ["invoice_ref"] and s["party_name"] == "Musterfirma GmbH"
    assert s["preselected"] == [inv["id"]] and s["skonto"] is False
    assert api.get("/api/bank/accounts").json()[0]["open_count"] == 1

    url = f"/api/bank/lines/{line['id']}"
    r = api.post(
        f"{url}/invoices", json={"allocations": [{"invoice_id": inv["id"], "amount": "100.00"}]}
    )
    assert r.status_code == 422 and "Verteilt sind 100,00 €" in r.json()["detail"]
    r = api.post(
        f"{url}/invoices", json={"allocations": [{"invoice_id": inv["id"], "amount": "119.00"}]}
    )
    assert r.status_code == 200, r.text
    done = r.json()
    assert done["status"] == "done" and done["result"] == "invoice"
    assert [(x["kind"], x["invoice_number"]) for x in done["payments"]] == [
        ("created", inv["number"])
    ]
    paid = get_invoice(api, inv)
    assert paid["status"] == "paid"
    assert [(x["source"], x["paid_on"]) for x in paid["payments"]] == [("bank", str(TODAY))]
    assert api.post(f"{url}/other", json={"note": "x"}).status_code == 409

    # gelernt: Gegenkonto als Bankverbindung beim Kunden (seit 0.2), keine Regel
    assert api.get("/api/bank/rules").json() == []
    [ba] = api.get(f"/api/parties/{p['id']}").json()["bank_accounts"]
    assert ba["iban"] == KUNDE_IBAN and ba["holder"] == "Musterfirma GmbH"
    assert ba["note"] == f"aus Kontoauszug vom {TODAY:%d.%m.%Y}"

    # rückgängig: Zahlung entfernt, Rechnung wieder offen
    r = api.post(f"{url}/undo")
    assert r.status_code == 200 and r.json()["status"] == "open"
    assert get_invoice(api, inv)["status"] == "open"
    assert get_invoice(api, inv)["payments"] == []

    events = [e["action"] for e in api.get("/api/audit").json()["items"]]
    assert {"bank.imported", "bank.assigned", "bank.undone"} <= set(events)


def test_skonto_und_mehrere_rechnungen(api):
    p = party(api)
    sk = invoice(api, p, skonto_percent="2", skonto_days=10, payment_terms_days=30)
    a1 = invoice(api, p, gross="59.50")
    a2 = invoice(api, p, gross="40.50")
    account(api)
    upload(
        api,
        camt053(
            [
                Tx("116.62", TODAY, text=f"{sk['number']} abzgl. Skonto"),
                Tx("100.00", TODAY, text=f"{a1['number']} {a2['number']}"),
            ]
        ),
    )
    lines = {x["amount"]: x for x in open_lines(api)}
    s = lines["116.62"]["suggestion"]
    assert s["preselected"] == [sk["id"]] and s["skonto"] is True
    r = api.post(
        f"/api/bank/lines/{lines['116.62']['id']}/invoices",
        json={
            "allocations": [
                {"invoice_id": sk["id"], "amount": "116.62", "write_off_rest": "skonto"}
            ]
        },
    )
    assert r.status_code == 200, r.text
    assert {x["method"] for x in r.json()["payments"]} == {"transfer", "skonto"}
    assert get_invoice(api, sk)["status"] == "paid"

    s = lines["100.00"]["suggestion"]
    assert sorted(s["preselected"]) == sorted([a1["id"], a2["id"]])
    r = api.post(
        f"/api/bank/lines/{lines['100.00']['id']}/invoices",
        json={
            "allocations": [
                {"invoice_id": a1["id"], "amount": "59.50"},
                {"invoice_id": a2["id"], "amount": "40.50"},
            ]
        },
    )
    assert r.status_code == 200, r.text
    assert get_invoice(api, a1)["status"] == get_invoice(api, a2)["status"] == "paid"


def test_erfasste_zahlung_zuordnen_und_in_rechnungen_entfernen(api):
    p = party(api)
    inv = invoice(api, p)
    r = api.post(
        f"/api/rechnungen/invoices/{inv['id']}/payments",
        json={"paid_on": str(TODAY - timedelta(days=1)), "amount": "119.00"},
    )
    payment_id = r.json()["payments"][0]["id"]
    account(api)
    # ohne Rechnungsnummer, unbekanntes Konto: geschäftlich wegen der erfassten Zahlung
    upload(api, camt053([Tx("119.00", TODAY, iban=PRIVAT_IBAN, name="Jemand", text="Danke")]))
    [line] = open_lines(api)
    s = line["suggestion"]
    assert s["reasons"] == ["payment"] and [x["id"] for x in s["payments"]] == [payment_id]

    r = api.post(f"/api/bank/lines/{line['id']}/match", json={"payment_ids": [payment_id]})
    assert r.status_code == 200, r.text
    assert r.json()["result"] == "matched"
    assert [x["source"] for x in get_invoice(api, inv)["payments"]] == ["bank"]
    assert open_lines(api) == []

    # in den Rechnungen entfernt: Buchung wieder offen
    api.delete(f"/api/rechnungen/invoices/{inv['id']}/payments/{payment_id}")
    [again] = open_lines(api)
    assert again["id"] == line["id"] and again["payments"] == []


def test_privat_regeln_und_uebernehmen(api, db_url):
    p = party(api)
    invoice(api, p)
    a = account(api)
    # Name wie der Kunde: geschäftlich, aber nichts vorausgewählt
    upload(api, camt053([Tx("20.00", TODAY, name="MUSTERFIRMA GMBH", iban=PRIVAT_IBAN)]))
    [line] = open_lines(api)
    assert line["suggestion"]["by_name"] is True and line["suggestion"]["preselected"] == []

    # privat mit Regel: Inhalt gelöscht, nächste Buchung vom Konto gleich privat
    r = api.post(f"/api/bank/lines/{line['id']}/private", json={"rule": True})
    assert r.status_code == 204
    assert sql(db_url, "SELECT amount, counterparty_iban FROM bank_lines") == [(None, None)]
    result = upload(
        api, camt053([Tx("30.00", TODAY, name="MUSTERFIRMA GMBH", iban=PRIVAT_IBAN, text="x")])
    )
    assert result["business"] == 0 and len(result["private"]) == 1
    [rule] = api.get("/api/bank/rules").json()
    assert rule["classification"] == "private"

    # doch geschäftlich übernehmen; verfälschte Angaben werden abgelehnt
    item = result["private"][0]
    bad = item | {"amount": "3000.00"}
    r = api.post(
        "/api/bank/imports/promote", json={"account_id": a["id"], "items": [bad], "rule": False}
    )
    assert r.status_code == 422
    r = api.post(
        "/api/bank/imports/promote", json={"account_id": a["id"], "items": [item], "rule": True}
    )
    assert r.status_code == 200 and r.json() == {"promoted": 1}
    [promoted] = open_lines(api)
    assert promoted["amount"] == "30.00" and promoted["remittance"] == "x"
    assert api.get("/api/bank/rules").json()[0]["classification"] == "business"

    # ohne Rechnung erledigen
    r = api.post(f"/api/bank/lines/{promoted['id']}/other", json={"note": "Vorauszahlung"})
    assert r.status_code == 200 and r.json()["note"] == "Vorauszahlung"
    done = api.get("/api/bank/lines", params={"status": "done"}).json()["items"]
    assert [x["result"] for x in done] == ["other"]


def test_regeln_und_suche(api):
    p = party(api)
    inv = invoice(api, p)
    r = api.post(
        "/api/bank/rules",
        json={"kind": "iban", "pattern": "DE00 1234", "classification": "business"},
    )
    assert r.status_code == 422 and r.json()["detail"][0]["loc"] == ["body", "pattern"]
    r = api.post(
        "/api/bank/rules",
        json={
            "kind": "iban",
            "pattern": KUNDE_IBAN,
            "classification": "private",
            "party_id": p["id"],
        },
    )
    assert r.status_code == 422 and r.json()["detail"][0]["loc"] == ["body", "party_id"]
    r = api.post(
        "/api/bank/rules",
        json={"kind": "text", "pattern": "PayPal", "classification": "business"},
    )
    assert r.status_code == 201
    assert (
        api.post(
            "/api/bank/rules",
            json={"kind": "text", "pattern": "PayPal", "classification": "private"},
        ).status_code
        == 409
    )
    assert api.delete(f"/api/bank/rules/{r.json()['id']}").status_code == 204

    hits = api.get("/api/bank/invoices", params={"q": "musterfirma"}).json()
    assert [h["number"] for h in hits] == [inv["number"]] and hits[0]["open"] == "119.00"
    assert api.get("/api/bank/invoices", params={"q": "gibtsnicht"}).json() == []
