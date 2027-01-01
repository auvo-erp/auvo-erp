"""Eingangsrechnungen über die API: Entwurf mit Summen laut Beleg, Belegdatei, Buchen (GoBD),
Stornieren, Zahlungen, Gutschriften, Liste, Kennzahlen, Rechte und Schnittstelle."""

from datetime import date, timedelta

import psycopg
import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from auvo_erp import core_api
from auvo_erp.testing import CSRF, add_user, assign_role, login, make_app
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, exc, text

import auvo_erp_eingangsrechnungen.models  # noqa: F401 – Tabellen in den Metadaten
from auvo_erp_eingangsrechnungen import EingangsrechnungenModul

TABLES = [
    "ei_invoices",
    "ei_lines",
    "ei_taxes",
    "ei_files",
    "ei_payments",
    "ei_item_rules",
    "ei_account_rules",
    "ei_imports",
    "ei_transfers",
    "ei_transfer_items",
]
BASE = "/api/eingangsrechnungen/invoices"
TODAY = date.today()
SUPPLIER = {
    "kind": "company",
    "company_name": "Textil Großhandel Nord GmbH",
    "email": "rechnung@textil-nord.example.com",
    "is_customer": False,
    "is_supplier": True,
    "addresses": [
        {"kind": "billing", "street": "Speicherweg 4", "postal_code": "28195", "city": "Bremen"}
    ],
}
LINES = [
    {"name": "T-Shirt weiß, M", "quantity": 2, "unit_price": "10.00", "tax_rate": 19},
    {"name": "Fachbuch", "quantity": 1, "unit_price": "5.00", "tax_rate": 7},
]
PDF = b"%PDF-1.4 Rechnung 4711"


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


def supplier(api, **values) -> dict:
    r = api.post("/api/parties", json=SUPPLIER | values)
    assert r.status_code == 201, r.text
    return r.json()


def draft(api, p: dict | None, **values) -> dict:
    data = {"lines": LINES, "invoice_date": str(TODAY), "supplier_number": "RE-4711"}
    if p is not None:
        data["party_id"] = p["id"]
    r = api.post(BASE, json=data | values)
    assert r.status_code == 201, r.text
    return r.json()


def upload(api, inv: dict, data: bytes = PDF, name: str = "rechnung.pdf"):
    return api.post(f"{BASE}/{inv['id']}/files", files={"file": (name, data, "application/pdf")})


def booked(api, p: dict | None, data: bytes = PDF, **values) -> dict:
    inv = draft(api, p, **values)
    assert upload(api, inv, data).status_code == 201
    r = api.post(f"{BASE}/{inv['id']}/book")
    assert r.status_code == 200, r.text
    return r.json()


def pay(api, inv: dict, amount: str, method: str = "transfer"):
    return api.post(
        f"{BASE}/{inv['id']}/payments",
        json={"paid_on": str(TODAY), "amount": amount, "method": method},
    )


# ---------- Datenbank ----------


def test_migration_entspricht_dem_modell(db_url):
    engine = create_engine(db_url)
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), core_api.Base.metadata)
    engine.dispose()
    assert [d for d in diff if "ei_" in repr(d)] == [], diff


def test_alle_tabellen_mit_rls(db_url):
    rows = sql(
        db_url,
        "SELECT relname, relrowsecurity AND relforcerowsecurity FROM pg_class "
        "WHERE relname LIKE 'ei\\_%' AND relkind = 'r'",
    )
    assert sorted(rows) == sorted((t, True) for t in TABLES)


# ---------- Entwurf und Summen laut Beleg ----------


def test_entwurf_netto_mit_steuer_je_satz(api):
    inv = draft(api, supplier(api))
    assert inv["status"] == "draft" and inv["number"] is None
    assert inv["supplier"] == "Textil Großhandel Nord GmbH"
    assert [ln["amount"] for ln in inv["lines"]] == ["20.00", "5.00"]
    assert [(t["tax_rate"], t["net"], t["vat"]) for t in inv["taxes"]] == [
        ("19.00", "20.00", "3.80"),
        ("7.00", "5.00", "0.35"),
    ]
    assert (inv["total_net"], inv["total_vat"], inv["total_gross"]) == ("25.00", "4.15", "29.15")
    assert inv["errors"] == ["Belegdatei fehlt (ohne Beleg keine Buchung)"]
    assert inv["warnings"] == []

    # Positionen ändern: Steuer neu gerechnet, Zeilen weiterverwendet
    url = f"{BASE}/{inv['id']}"
    r = api.patch(url, json={"lines": [LINES[1], LINES[0], LINES[0]]})
    assert r.status_code == 200, r.text
    assert r.json()["total_gross"] == "52.95"
    r = api.patch(url, json={"lines": [LINES[0]]})
    assert [t["tax_rate"] for t in r.json()["taxes"]] == ["19.00"]
    assert api.delete(url).status_code == 204
    assert api.get(url).status_code == 404


def test_steuer_laut_beleg_gilt(api):
    inv = draft(api, supplier(api), taxes=[{"tax_rate": 19, "vat": "3.81"}])
    assert inv["total_vat"] == "4.16" and inv["total_gross"] == "29.16"
    assert inv["warnings"] == [
        "Umsatzsteuer 19 %: laut Beleg 3,81 €, gerechnet 3,80 € (Abweichung 0,01 €)"
    ]
    # Änderung ohne neue Positionen behält die Steuer laut Beleg
    r = api.patch(f"{BASE}/{inv['id']}", json={"notes": "geprüft"})
    assert r.json()["total_vat"] == "4.16"
    # deutlich daneben: Tippfehler, Buchen gesperrt
    r = api.patch(f"{BASE}/{inv['id']}", json={"taxes": [{"tax_rate": 19, "vat": "38.00"}]})
    assert any("weicht um mehr als 1,00 €" in e for e in r.json()["errors"])


def test_kassenbon_brutto_ohne_lieferant(api):
    inv = draft(
        api,
        None,
        supplier_name="Aral Tankstelle",
        supplier_number=None,
        prices_gross=True,
        lines=[{"name": "Super E10", "quantity": "40.12", "unit_price": "1.799", "tax_rate": 19}],
    )
    assert inv["supplier"] == "Aral Tankstelle"
    assert inv["lines"][0]["amount"] == "72.18"
    assert (inv["total_net"], inv["total_vat"], inv["total_gross"]) == ("60.66", "11.52", "72.18")
    assert upload(api, inv, b"\xff\xd8\xff\xe0 Bon", "bon.jpg").status_code == 201
    r = api.post(f"{BASE}/{inv['id']}/book")
    assert r.status_code == 200, r.text
    assert r.json()["supplier_name"] == "Aral Tankstelle"


def test_entwurf_ohne_angaben_und_fehler_beim_buchen(api):
    r = api.post(BASE, json={})
    assert r.status_code == 201
    inv = r.json()
    assert set(inv["errors"]) == {
        "Lieferant fehlt",
        "Rechnungsdatum fehlt",
        "Mindestens eine Position fehlt",
        "Belegdatei fehlt (ohne Beleg keine Buchung)",
    }
    r = api.post(f"{BASE}/{inv['id']}/book")
    assert r.status_code == 422
    assert "Lieferant fehlt" in r.json()["detail"]

    p = supplier(api)
    r = api.patch(f"{BASE}/{inv['id']}", json={"party_id": p["id"]})
    assert "Rechnungsnummer des Lieferanten fehlt" in r.json()["errors"]


def test_eingaben_werden_geprueft(api):
    p = supplier(api)
    r = api.post(BASE, json={"party_id": p["id"], "iban": "DE00 1234"})
    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"] == ["body", "iban"]
    r = api.post(BASE, json={"skonto_percent": 2})
    assert r.status_code == 422
    r = api.post(BASE, json={"party_id": "00000000-0000-0000-0000-000000000001"})
    assert r.json()["detail"][0]["loc"] == ["body", "party_id"]
    r = api.post(BASE, json={"party_id": p["id"], "iban": "de02 1203 0000 0000 2020 51"})
    assert r.status_code == 201
    assert r.json()["iban"] == "DE02120300000000202051"


# ---------- Dateien ----------


def test_belegdatei_hochladen_herunterladen_und_doppelt(api):
    p = supplier(api)
    inv = draft(api, p)
    r = upload(api, inv, b"hallo", "notiz.txt")
    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"] == ["body", "file"]

    r = upload(api, inv)
    assert r.status_code == 201
    f = r.json()["files"][0]
    assert (f["role"], f["content_type"], f["size"]) == ("original", "application/pdf", len(PDF))
    r = upload(api, inv, b"<?xml version='1.0'?><Invoice/>", "rechnung.xml")
    assert [x["role"] for x in r.json()["files"]] == ["original", "attachment"]

    r = api.get(f"{BASE}/{inv['id']}/files/{f['id']}")
    assert r.status_code == 200 and r.content == PDF
    assert r.headers["content-type"] == "application/octet-stream"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "attachment" in r.headers["content-disposition"]

    other = draft(api, p, supplier_number="RE-4712")
    r = upload(api, other)
    assert r.status_code == 409
    assert "gehört schon zu einem Entwurf" in r.json()["detail"]

    # Original entfernen: der Anhang wird Original
    r = api.delete(f"{BASE}/{inv['id']}/files/{f['id']}")
    assert [x["role"] for x in r.json()["files"]] == ["original"]


# ---------- Buchen und GoBD ----------


def test_buchen_vergibt_nummer_und_sperrt(db_url, api):
    p = supplier(api)
    inv = booked(api, p)
    assert inv["number"] == f"ER{TODAY.year}-00001"
    assert inv["status"] == "open" and inv["errors"] == []
    assert inv["due_date"] == str(TODAY) and inv["service_date"] == str(TODAY)
    assert inv["supplier_name"] == "Textil Großhandel Nord GmbH"
    assert inv["open_amount"] == "29.15"
    url = f"{BASE}/{inv['id']}"

    assert api.post(f"{url}/book").status_code == 409
    assert api.patch(url, json={"notes": "x"}).status_code == 409
    assert api.delete(url).status_code == 409
    assert upload(api, inv, b"%PDF-1.4 Nachtrag").status_code == 409
    file_id = inv["files"][0]["id"]
    assert api.delete(f"{url}/files/{file_id}").status_code == 409
    r = api.put(f"{url}/notes", json={"notes": "mit Lieferschein abgeglichen"})
    assert r.status_code == 200 and r.json()["notes"] == "mit Lieferschein abgeglichen"

    # auch an der API vorbei unveränderbar
    for query in (
        "UPDATE ei_invoices SET total_gross = 1",
        "DELETE FROM ei_invoices",
        "UPDATE ei_lines SET amount = 1",
        "DELETE FROM ei_taxes",
        "DELETE FROM ei_files",
    ):
        with pytest.raises(exc.DBAPIError) as caught:
            sql(db_url, query)
        assert isinstance(caught.value.orig, psycopg.errors.RaiseException), query

    second = booked(api, p, b"%PDF-1.4 zweite", supplier_number="RE-4712")
    assert second["number"] == f"ER{TODAY.year}-00002"


def test_doppelte_rechnungsnummer(api):
    p = supplier(api)
    first = draft(api, p)
    second = draft(api, p, supplier_number=" re-4711 ")
    assert second["warnings"] == [
        "Rechnungsnummer re-4711 dieses Lieferanten gibt es schon (ein Entwurf, 29,15 €)"
    ]
    assert upload(api, first).status_code == 201
    assert api.post(f"{BASE}/{first['id']}/book").status_code == 200
    assert upload(api, second, b"%PDF-1.4 Kopie").status_code == 201
    r = api.post(f"{BASE}/{second['id']}/book")
    assert r.status_code == 422
    assert "schon gebucht (doppelte Rechnung?)" in r.json()["detail"]
    # anderer Lieferant mit derselben Nummer ist kein Problem
    other = supplier(api, company_name="Folien Süd KG")
    assert booked(api, other, b"%PDF-1.4 Folien")["status"] == "open"


def test_stornieren_und_neu_erfassen(api):
    p = supplier(api)
    inv = booked(api, p)
    url = f"{BASE}/{inv['id']}"
    assert api.post(f"{url}/cancel", json={"reason": ""}).status_code == 422
    r = api.post(f"{url}/cancel", json={"reason": "Betrag falsch erfasst"})
    assert r.status_code == 200
    assert (
        r.json()["status"] == "cancelled" and r.json()["cancel_reason"] == "Betrag falsch erfasst"
    )
    assert api.post(f"{url}/cancel", json={"reason": "nochmal"}).status_code == 409
    # dieselbe Datei und Nummer lassen sich neu erfassen
    again = booked(api, p)
    assert again["number"] == f"ER{TODAY.year}-00002"
    r = api.post(BASE, json={"party_id": p["id"]})
    assert (
        api.post(f"{BASE}/{r.json()['id']}/cancel", json={"reason": "Entwurf"}).status_code == 409
    )


# ---------- Zahlungen und Gutschriften ----------


def test_zahlungen_skonto_und_entfernen(api):
    inv = booked(api, supplier(api), skonto_percent=2, skonto_days=10)
    assert inv["skonto_amount"] == "0.58"
    assert inv["skonto_until"] == str(TODAY + timedelta(days=10))
    url = f"{BASE}/{inv['id']}"
    r = pay(api, inv, "20.00")
    assert r.status_code == 201
    assert r.json()["status"] == "partial" and r.json()["open_amount"] == "9.15"
    r = pay(api, inv, "10.00")
    assert r.status_code == 422
    assert "Höchstens der offene Betrag (9,15 €)" in r.json()["detail"][0]["msg"]
    assert pay(api, inv, "8.57").json()["status"] == "partial"
    r = pay(api, inv, "0.58", method="skonto")
    assert r.json()["status"] == "paid" and r.json()["open_amount"] == "0"
    assert pay(api, inv, "1.00").status_code == 409

    assert api.post(f"{url}/cancel", json={"reason": "falsch"}).status_code == 409
    for payment in r.json()["payments"]:
        r = api.delete(f"{url}/payments/{payment['id']}")
        assert r.status_code == 200
    assert r.json()["status"] == "open" and r.json()["paid_amount"] == "0.00"


def test_gutschrift_verrechnen(api):
    p = supplier(api)
    inv = booked(api, p)
    credit = draft(
        api,
        p,
        kind="credit_note",
        supplier_number="GS-12",
        credit_for_id=inv["id"],
        lines=[{"name": "Reklamation", "unit_price": "5.00", "tax_rate": 19}],
    )
    assert upload(api, credit, b"%PDF-1.4 Gutschrift").status_code == 201
    credit = api.post(f"{BASE}/{credit['id']}/book").json()
    assert credit["credit_for_number"] == inv["number"]
    assert credit["total_gross"] == "5.95"

    targets = api.get(f"{BASE}/{credit['id']}/credit-targets").json()
    assert [t["number"] for t in targets] == [inv["number"]]
    r = api.post(f"{BASE}/{credit['id']}/offset", json={"invoice_id": inv["id"]})
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "paid"
    target = api.get(f"{BASE}/{inv['id']}").json()
    assert target["status"] == "partial" and target["open_amount"] == "23.20"
    assert target["payments"][0]["method"] == "offset"

    # Rechnung mit Gutschrift lässt sich nicht stornieren
    r = api.delete(f"{BASE}/{inv['id']}/payments/{target['payments'][0]['id']}")
    assert r.json()["status"] == "open"
    assert api.get(f"{BASE}/{credit['id']}").json()["status"] == "open"
    r = api.post(f"{BASE}/{inv['id']}/cancel", json={"reason": "falsch"})
    assert r.status_code == 409 and "Gutschrift" in r.json()["detail"]

    # Gutschrift nur zu Rechnungen desselben Lieferanten
    other = supplier(api, company_name="Folien Süd KG")
    r = api.post(
        BASE, json={"party_id": other["id"], "kind": "credit_note", "credit_for_id": inv["id"]}
    )
    assert r.status_code == 422


# ---------- Liste und Kennzahlen ----------


def test_liste_filter_und_summe(api):
    p = supplier(api)
    overdue = booked(
        api,
        p,
        invoice_date=str(TODAY - timedelta(days=40)),
        due_date=str(TODAY - timedelta(days=10)),
    )
    skonto = booked(api, p, b"%PDF-1.4 b", supplier_number="RE-2", skonto_percent=3, skonto_days=7)
    paid = booked(api, p, b"%PDF-1.4 c", supplier_number="RE-3")
    pay(api, paid, "29.15")
    draft(api, p, supplier_number="RE-4")

    def numbers(**params):
        r = api.get(BASE, params=params)
        assert r.status_code == 200, r.text
        return {x["number"] for x in r.json()["items"]}, r.json()

    found, data = numbers(status="open")
    assert found == {overdue["number"], skonto["number"]}
    assert data["open_total"] == "58.30"
    assert numbers(status="overdue")[0] == {overdue["number"]}
    assert numbers(status="skonto")[0] == {skonto["number"]}
    assert numbers(status="paid")[0] == {paid["number"]}
    assert numbers(status="draft")[0] == {None}
    assert numbers(q="RE-2")[0] == {skonto["number"]}
    assert len(numbers(q="Textil Großhandel")[0]) == 4
    item = numbers(status="overdue")[1]["items"][0]
    assert item["overdue"] is True and item["has_file"] is True


def test_kennzahlen_des_lieferanten(api):
    p = supplier(api)
    inv = booked(api, p, due_date=str(TODAY - timedelta(days=5)))
    credit = draft(
        api,
        p,
        kind="credit_note",
        supplier_number="GS-1",
        lines=[{"name": "Bonus", "unit_price": "5.00", "tax_rate": 19}],
    )
    upload(api, credit, b"%PDF-1.4 gs")
    api.post(f"{BASE}/{credit['id']}/book")
    r = api.get(f"/api/eingangsrechnungen/parties/{p['id']}/summary")
    assert r.status_code == 200
    data = r.json()
    assert data["count"] == 2
    assert data["open_total"] == "29.15" and data["overdue_total"] == "29.15"
    assert data["years"][-1] == {"year": TODAY.year, "net": "20.00"}
    assert len(data["years"]) == 5
    assert inv["status"] == "open"


# ---------- Rechte ----------


def test_zahlen_braucht_eigenes_recht(db_url, tenant_id, api):
    inv = booked(api, supplier(api))
    user = add_user(db_url, tenant_id, "buero@example.com", name="Büro")
    sql(
        db_url,
        "WITH r AS (INSERT INTO roles (id, key, name, description, is_system) "
        "VALUES (gen_random_uuid(), 'einkauf', 'Einkauf', '', false) RETURNING id) "
        "INSERT INTO role_permissions (role_id, permission) "
        "SELECT r.id, p FROM r, unnest(ARRAY['eingangsrechnungen.read', "
        "'eingangsrechnungen.write']) p",
    )
    assign_role(db_url, tenant_id, user, "einkauf")
    candidates = [("eingangsrechnungen", lambda: EingangsrechnungenModul)]
    with TestClient(make_app(db_url, candidates), headers=CSRF) as c:
        login(c, "buero@example.com")
        assert c.get(f"{BASE}/{inv['id']}").status_code == 200
        assert pay(c, inv, "1.00").status_code == 403
    from auvo_erp.auth.mfa import mfa_required

    assert mfa_required(frozenset({"eingangsrechnungen.pay"}))
    assert not mfa_required(frozenset({"eingangsrechnungen.write"}))


def test_beleg_ueber_null_euro(api):
    p = supplier(api)
    lines = [
        {"name": "Glasfaser 300 (Monat 1)", "quantity": 1, "unit_price": "39.99", "tax_rate": 19},
        {"name": "Rabatt Aktion", "quantity": 1, "unit_price": "-39.99", "tax_rate": 19},
    ]
    inv = draft(api, p, lines=lines)
    assert inv["total_gross"] == "0.00"
    assert any("0,00 €" in w for w in inv["warnings"])
    assert upload(api, inv).status_code == 201
    r = api.post(f"{BASE}/{inv['id']}/book")
    assert r.status_code == 200, r.text
    # nichts zu zahlen: gleich bezahlt, nichts offen
    assert (r.json()["status"], r.json()["number"] is not None) == ("paid", True)
    assert r.json()["paid_amount"] == "0.00"
    # Zahlungen nimmt er nicht an, stornieren geht
    assert pay(api, inv, "1.00").status_code == 409
    r = api.post(f"{BASE}/{inv['id']}/cancel", json={"reason": "Test"})
    assert r.status_code == 200 and r.json()["status"] == "cancelled"


def test_faelligkeit_nach_dem_buchen_aenderbar(db_url, tenant_id, api):
    inv = booked(api, supplier(api), invoice_date=str(TODAY), due_date=str(TODAY))
    url = f"{BASE}/{inv['id']}/due-date"
    later = TODAY + timedelta(days=30)
    r = api.put(url, json={"due_date": str(later), "reason": "Zahlungsziel 30 Tage"})
    assert r.status_code == 200, r.text
    assert r.json()["due_date"] == str(later) and r.json()["overdue"] is False
    log = api.get("/api/audit", params={"entity_type": "eingangsrechnungen.invoice"}).json()
    entries = log["items"] if isinstance(log, dict) else log
    assert any(f"→ {later:%d.%m.%Y} (Zahlungsziel 30 Tage)" in e["summary"] for e in entries), (
        entries
    )
    # nicht vor dem Rechnungsdatum, nicht an Entwürfen
    early = str(TODAY - timedelta(days=1))
    assert api.put(url, json={"due_date": early}).status_code == 422
    other = draft(api, supplier(api))
    r = api.put(f"{BASE}/{other['id']}/due-date", json={"due_date": str(later)})
    assert r.status_code == 409
    # an der API vorbei: Fälligkeit ja, Betrag weiterhin nicht
    sql(db_url, "UPDATE ei_invoices SET due_date = due_date + 1 WHERE number IS NOT NULL")
    with pytest.raises(exc.DBAPIError):
        sql(db_url, "UPDATE ei_invoices SET total_gross = 1 WHERE number IS NOT NULL")
    # storniert: nicht mehr
    assert api.post(f"{BASE}/{inv['id']}/cancel", json={"reason": "Test"}).status_code == 200
    assert api.put(url, json={"due_date": str(later)}).status_code == 409

    # nur mit Schreibrecht
    user = add_user(db_url, tenant_id, "lesen@example.com", name="Lesen")
    sql(
        db_url,
        "WITH r AS (INSERT INTO roles (id, key, name, description, is_system) "
        "VALUES (gen_random_uuid(), 'lesen', 'Lesen', '', false) RETURNING id) "
        "INSERT INTO role_permissions (role_id, permission) "
        "SELECT r.id, 'eingangsrechnungen.read' FROM r",
    )
    assign_role(db_url, tenant_id, user, "lesen")
    candidates = [("eingangsrechnungen", lambda: EingangsrechnungenModul)]
    with TestClient(make_app(db_url, candidates), headers=CSRF) as c:
        login(c, "lesen@example.com")
        assert c.put(url, json={"due_date": str(later)}).status_code == 403


# ---------- Schnittstelle für andere Module ----------


def test_schnittstelle_entwurf_zahlung_und_herkunft(api):
    p = supplier(api)
    r = api.post(
        "/api/pruef/draft",
        json={"party_id": p["id"], "supplier_number": "IMP-1", "gross": "119.00"},
    )
    assert r.status_code == 200, r.text
    assert (r.json()["net"], r.json()["vat"]) == ("100.00", "19.00")
    inv = api.get(f"{BASE}/{r.json()['id']}").json()
    assert [f["role"] for f in inv["files"]] == ["original"]
    # dieselbe Datei ein zweites Mal: abgelehnt
    r = api.post("/api/pruef/draft", json={"supplier_name": "X", "gross": "1"})
    assert r.status_code == 409

    inv = api.post(f"{BASE}/{inv['id']}/book").json()
    assert api.get("/api/pruef/open").json()[0]["open"] == "119.00"

    r = api.post("/api/pruef/pay", json={"invoice_id": inv["id"], "amount": "200"})
    assert r.status_code == 409
    r = api.post("/api/pruef/pay", json={"invoice_id": inv["id"], "amount": "19.00"})
    manual_id = r.json()["id"]
    assert api.get("/api/pruef/manual", params={"amount": "19.00"}).json() == [manual_id]
    assert api.post(f"/api/pruef/link/{manual_id}").json() == {"source": "bank", "ref": "buchung-1"}
    assert api.get("/api/pruef/manual", params={"amount": "19.00"}).json() == []

    r = api.post(
        "/api/pruef/pay", json={"invoice_id": inv["id"], "amount": "100.00", "source_ref": "b-2"}
    )
    assert r.json()["number"] == inv["number"]
    detail = api.get(f"{BASE}/{inv['id']}").json()
    assert detail["status"] == "paid"
    assert {x["source"] for x in detail["payments"]} == {"bank"}
    api.delete(f"/api/pruef/payment/{manual_id}")
    assert api.get(f"{BASE}/{inv['id']}").json()["status"] == "partial"


def test_globale_suche(api):
    r = api.post(
        BASE, json={"supplier_name": "Farben Süd", "supplier_number": "RE-9", "lines": LINES}
    )
    assert r.status_code == 201, r.text
    invoice = r.json()
    amount = invoice["total_gross"].replace(".", ",")
    for q in ("farben", "re-9", amount):
        groups = {g["key"]: g for g in api.post("/api/search", json={"q": q}).json()["groups"]}
        (hit,) = groups["eingangsrechnungen.invoice"]["hits"]
        assert hit["id"] == invoice["id"] and hit["title"] == "Farben Süd", q
        assert hit["path"] == f"/eingangsrechnungen/{invoice['id']}"
        assert hit["exact"] is (q == "re-9")
        assert api.get(BASE, params={"q": q}).json()["total"] == 1
