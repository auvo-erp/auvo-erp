"""Rechnungen über die API: Entwurf, Festschreiben (GoBD), Storno, Zahlungen, Abschläge und
Schlussrechnung, aus Aufträgen, Versand, Rechte und Schnittstelle für andere Module."""

import json
from datetime import date, timedelta
from decimal import Decimal

import psycopg
import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from auvo_erp import core_api
from auvo_erp.testing import CSRF, add_user, assign_role, login, make_app
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, exc, text

import auvo_erp_rechnungen.models  # noqa: F401 – Tabellen in den Metadaten
from auvo_erp_rechnungen import service
from auvo_erp_rechnungen.models import Deduction, Invoice
from auvo_erp_rechnungen.template import invoice_template

TABLES = [
    "rechnungen_invoices",
    "rechnungen_lines",
    "rechnungen_deductions",
    "rechnungen_payments",
    "rechnungen_proofs",
    "rechnungen_texts",
    "rechnungen_dunning_levels",
    "rechnungen_base_rates",
    "rechnungen_dunnings",
    "rechnungen_dunning_items",
    "rechnungen_invoice_files",
]
FIRMA = {
    "kind": "company",
    "company_name": "Brandt Logistik GmbH",
    "email": "info@brandt.example.com",
    "payment_terms_days": 30,
    "contacts": [
        {
            "salutation": "Frau",
            "first_name": "Jana",
            "last_name": "Brandt",
            "email": "jana@brandt.example.com",
            "is_primary": True,
        }
    ],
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
    "iban": "DE02120300000000202051",
}
TODAY = date.today()
YEAR = TODAY.year
LINES = [{"kind": "free", "name": "Folierung", "unit_price_gross": 119}]


def party(api, data=FIRMA) -> dict:
    r = api.post("/api/parties", json=data)
    assert r.status_code == 201, r.text
    return r.json()


def draft(api, p: dict, **values) -> dict:
    r = api.post("/api/rechnungen/invoices", json={"party_id": p["id"], "lines": LINES} | values)
    assert r.status_code == 201, r.text
    return r.json()


def test_artikelbeschreibung_nicht_in_positionen(api):
    r = api.post(
        "/api/artikel/items",
        json={"name": "Tasse", "price_gross": "11.90", "unit": "C62", "description": "Shoptext"},
    )
    assert r.status_code == 201, r.text
    inv = draft(api, party(api), lines=[{"kind": "item", "item_id": r.json()["id"], "quantity": 1}])
    assert inv["lines"][0]["description"] is None


def finalized(api, p: dict, **values) -> dict:
    inv = draft(api, p, **values)
    r = api.post(f"/api/rechnungen/invoices/{inv['id']}/finalize")
    assert r.status_code == 200, r.text
    return r.json()


def confirmed_order(api, p: dict, **values) -> dict:
    lines = [
        {"kind": "free", "name": "Beschriftung", "quantity": 2, "unit_price_gross": 595},
    ]
    r = api.post("/api/auftraege/orders", json={"party_id": p["id"], "lines": lines} | values)
    assert r.status_code == 201, r.text
    r = api.post(f"/api/auftraege/orders/{r.json()['id']}/confirm")
    assert r.status_code == 200, r.text
    return r.json()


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


def number(n: int) -> str:
    return f"R{YEAR}{n:05}"


def _candidates():
    from auvo_erp_angebote import AngeboteModul
    from auvo_erp_artikel import ArtikelModul
    from auvo_erp_auftraege import AuftraegeModul

    from auvo_erp_rechnungen import RechnungenModul

    return [
        ("artikel", lambda: ArtikelModul),
        ("angebote", lambda: AngeboteModul),
        ("auftraege", lambda: AuftraegeModul),
        ("rechnungen", lambda: RechnungenModul),
    ]


@pytest.fixture(autouse=True)
def company(api):
    assert api.put("/api/company", json=COMPANY).status_code == 200


# ---------- Datenbank ----------


def test_migration_entspricht_dem_modell(db_url):
    engine = create_engine(db_url)
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), core_api.Base.metadata)
    engine.dispose()
    assert [d for d in diff if "rechnungen_" in repr(d)] == [], diff


def test_alle_tabellen_mit_rls(db_url):
    rows = sql(
        db_url,
        "SELECT relname, relrowsecurity AND relforcerowsecurity FROM pg_class "
        "WHERE relname LIKE 'rechnungen\\_%' AND relkind = 'r'",
    )
    assert sorted(rows) == sorted((t, True) for t in TABLES)


# ---------- Entwurf ----------


def test_entwurf_mit_zahlungsziel_und_leistungsdatum(api):
    p = party(api)
    inv = draft(api, p)
    assert inv["status"] == "draft" and inv["number"] is None
    assert inv["payment_terms_days"] == 30
    assert inv["due_date"] == str(TODAY + timedelta(days=30))
    assert inv["service_date"] == str(TODAY)
    assert inv["total_gross"] == "119.00" and inv["total_vat"] == "19.00"
    assert inv["amount_due"] == "119.00"

    url = f"/api/rechnungen/invoices/{inv['id']}"
    r = api.patch(url, json={"payment_terms_days": 7})
    assert r.json()["due_date"] == str(TODAY + timedelta(days=7))
    r = api.patch(url, json={"service_date_end": str(TODAY - timedelta(days=1))})
    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"] == ["body", "service_date_end"]
    r = api.patch(url, json={"due_date": str(TODAY - timedelta(days=1))})
    assert r.status_code == 422
    assert api.delete(url).status_code == 204


def test_schlussrechnung_nur_mit_abschlaegen_des_kunden(api):
    p, other = party(api), party(api, FIRMA | {"company_name": "Andere GmbH"})
    advance = finalized(api, other, kind="advance")
    r = api.post(
        "/api/rechnungen/invoices",
        json={"party_id": p["id"], "kind": "final", "lines": LINES, "advance_ids": [advance["id"]]},
    )
    assert r.status_code == 422
    assert "anderen Kunden" in r.json()["detail"][0]["msg"]
    r = api.post(
        "/api/rechnungen/invoices",
        json={"party_id": p["id"], "lines": LINES, "advance_ids": [advance["id"]]},
    )
    assert r.status_code == 422  # nur in Schlussrechnungen


# ---------- Festschreiben (GoBD) ----------


def test_festschreiben_vergibt_nummer_und_sperrt(api, db_url):
    p = party(api)
    empty = draft(api, p, lines=[])
    r = api.post(f"/api/rechnungen/invoices/{empty['id']}/finalize")
    assert r.status_code == 422  # ohne Positionen; Nummer bleibt frei

    inv = finalized(api, p, customer_reference="B-77")
    assert inv["number"] == number(1) and inv["status"] == "open"
    assert inv["finalized_at"] and len(inv["pdf_sha256"]) == 64
    url = f"/api/rechnungen/invoices/{inv['id']}"

    pdf = api.get(f"{url}/pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert pdf.headers["content-type"] == "application/octet-stream"
    assert f"Rechnung_{number(1)}.pdf" in pdf.headers["content-disposition"]
    assert api.get(f"{url}/preview").status_code == 409

    assert api.patch(url, json={"subject": "anders"}).status_code == 409
    assert api.patch(url, json={"lines": LINES * 2}).status_code == 409
    r = api.patch(url, json={"notes": "Kunde zahlt immer spät"})
    assert r.status_code == 200 and r.json()["notes"] == "Kunde zahlt immer spät"
    assert api.post(f"{url}/finalize").status_code == 409
    assert api.delete(url).status_code == 409

    # zweite Sperre in der Datenbank, auch an der API vorbei
    for query in (
        "UPDATE rechnungen_invoices SET total_gross = 1",
        "UPDATE rechnungen_invoices SET pdf_sha256 = 'x'",
        "UPDATE rechnungen_lines SET unit_price_gross = 1",
        "DELETE FROM rechnungen_lines",
        "DELETE FROM rechnungen_invoices WHERE finalized_at IS NOT NULL",
    ):
        with pytest.raises(exc.DBAPIError) as caught:
            sql(db_url, query)
        assert isinstance(caught.value.orig, psycopg.errors.RaiseException), query
    sql(db_url, "UPDATE rechnungen_invoices SET notes = 'erlaubt'")

    events = api.get("/api/audit", params={"entity_id": inv["id"]}).json()["items"]
    assert any(e["action"] == "rechnungen.invoice.finalized" for e in events)


def test_rechnungsdatum_nicht_vor_der_letzten_rechnung(api):
    p = party(api)
    finalized(api, p)
    earlier = draft(api, p, invoice_date=str(TODAY - timedelta(days=3)))
    r = api.post(f"/api/rechnungen/invoices/{earlier['id']}/finalize")
    assert r.status_code == 422 and "aufsteigen" in r.json()["detail"]
    # die Nummer wurde nicht verbraucht
    assert finalized(api, p)["number"] == number(2)


# ---------- Zahlungen ----------


def test_zahlungen_und_ueberfaellig(api):
    p = party(api)
    past = TODAY - timedelta(days=40)
    inv = finalized(api, p, invoice_date=str(past), payment_terms_days=14)
    assert inv["overdue"] is True
    url = f"/api/rechnungen/invoices/{inv['id']}"
    listed = api.get("/api/rechnungen/invoices", params={"status": "overdue"}).json()
    assert [x["number"] for x in listed["items"]] == [inv["number"]]
    assert listed["open_total"] == "119.00"

    r = api.post(f"{url}/payments", json={"paid_on": str(TODAY), "amount": "100.00"})
    assert r.status_code == 201
    inv = r.json()
    assert inv["status"] == "partial" and inv["paid_amount"] == "100.00"
    assert (
        api.get("/api/rechnungen/invoices", params={"status": "open"}).json()["open_total"]
        == "19.00"
    )
    r = api.post(f"{url}/payments", json={"paid_on": str(TODAY), "amount": "19", "method": "cash"})
    inv = r.json()
    assert inv["status"] == "paid" and inv["overdue"] is False
    first = inv["payments"][0]["id"]
    inv = api.delete(f"{url}/payments/{first}").json()
    assert inv["status"] == "partial" and inv["paid_amount"] == "19.00"

    d = draft(api, p)
    r = api.post(
        f"/api/rechnungen/invoices/{d['id']}/payments", json={"paid_on": str(TODAY), "amount": "1"}
    )
    assert r.status_code == 409  # erst festschreiben


# ---------- Storno ----------


def test_storno_spiegelt_und_bleibt_gesperrt(api):
    p = party(api)
    inv = finalized(api, p, discount_percent=10)
    url = f"/api/rechnungen/invoices/{inv['id']}"
    api.post(f"{url}/payments", json={"paid_on": str(TODAY), "amount": "10"})
    r = api.post(f"{url}/cancel")
    assert r.status_code == 409 and "Zahlungen" in r.json()["detail"]
    payment = api.get(url).json()["payments"][0]["id"]
    api.delete(f"{url}/payments/{payment}")

    r = api.post(f"{url}/cancel")
    assert r.status_code == 201, r.text
    storno = r.json()
    assert storno["kind"] == "cancellation" and storno["number"] == number(2)
    assert storno["cancels_id"] == inv["id"] and storno["cancels_number"] == inv["number"]
    assert storno["total_gross"] == "-107.10" and storno["total_vat"] == "-17.10"
    assert storno["status"] == "cancelled" and storno["pdf_sha256"]
    assert [ln["quantity"] for ln in storno["lines"]] == ["-1.000"]

    original = api.get(url).json()
    assert original["status"] == "cancelled" and original["cancelled_by_number"] == number(2)
    assert api.post(f"{url}/cancel").status_code == 409
    assert api.post(f"/api/rechnungen/invoices/{storno['id']}/cancel").status_code == 409
    r = api.post(f"{url}/payments", json={"paid_on": str(TODAY), "amount": "1"})
    assert r.status_code == 409
    assert api.get("/api/rechnungen/invoices", params={"status": "open"}).json()["total"] == 0


def test_stornieren_braucht_eigenes_recht(db_url, tenant_id, api):
    inv = finalized(api, party(api))
    user = add_user(db_url, tenant_id, "buero@example.com", name="Büro")
    sql(
        db_url,
        "WITH r AS (INSERT INTO roles (id, key, name, description, is_system) "
        "VALUES (gen_random_uuid(), 'rechnung', 'Rechnung', '', false) RETURNING id) "
        "INSERT INTO role_permissions (role_id, permission) "
        "SELECT r.id, p FROM r, unnest(ARRAY['rechnungen.read', 'rechnungen.write']) p",
    )
    assign_role(db_url, tenant_id, user, "rechnung")
    with TestClient(make_app(db_url, _candidates()), headers=CSRF) as c:
        login(c, "buero@example.com")
        assert c.get(f"/api/rechnungen/invoices/{inv['id']}").status_code == 200
        assert c.post(f"/api/rechnungen/invoices/{inv['id']}/cancel").status_code == 403
        r = c.post(
            f"/api/rechnungen/invoices/{inv['id']}/payments",
            json={"paid_on": str(TODAY), "amount": "1"},
        )
        assert r.status_code == 403
    from auvo_erp.auth.mfa import mfa_required

    assert mfa_required(frozenset({"rechnungen.cancel"}))
    assert not mfa_required(frozenset({"rechnungen.write", "rechnungen.payments"}))


# ---------- Aufträge, Abschläge, Schlussrechnung ----------


def test_rechnung_aus_auftrag(api):
    p = party(api)
    delivery = TODAY - timedelta(days=2)
    o = confirmed_order(api, p, delivery_date=str(delivery), customer_reference="PO-9")
    hits = api.get("/api/rechnungen/orders", params={"party_id": p["id"]}).json()
    assert [(h["number"], h["invoiced"]) for h in hits] == [(o["number"], False)]

    r = api.post(f"/api/rechnungen/invoices/from-order/{o['id']}", json={"kind": "invoice"})
    assert r.status_code == 201, r.text
    inv = r.json()
    assert inv["order_number"] == o["number"] and inv["customer_reference"] == "PO-9"
    assert inv["service_date"] == str(delivery) and inv["total_gross"] == "1190.00"
    again = api.post(f"/api/rechnungen/invoices/from-order/{o['id']}", json={"kind": "invoice"})
    assert again.status_code == 409 and "Entwurf" in again.json()["detail"]

    url = f"/api/rechnungen/invoices/{inv['id']}"
    api.post(f"{url}/finalize")
    order_url = f"/api/auftraege/orders/{o['id']}"
    assert api.get(order_url).json()["invoiced_at"]
    api.post(f"{url}/cancel")
    assert api.get(order_url).json()["invoiced_at"] is None
    # nach dem Storno neu abrechenbar
    r = api.post(f"/api/rechnungen/invoices/from-order/{o['id']}", json={"kind": "invoice"})
    assert r.status_code == 201


def test_abschlag_als_kleinunternehmer(api):
    ok = api.put("/api/company", json=COMPANY | {"small_business": True})
    assert ok.status_code == 200, ok.text
    o = confirmed_order(api, party(api))
    from_order = f"/api/rechnungen/invoices/from-order/{o['id']}"
    advance = api.post(from_order, json={"kind": "advance", "advance_percent": 30}).json()
    assert [x["name"] for x in advance["lines"]] == [f"Abschlag 30 % zu Auftrag {o['number']}"]
    assert (advance["total_gross"], advance["total_vat"]) == ("357.00", "0.00")
    r = api.post(f"/api/rechnungen/invoices/{advance['id']}/finalize")
    assert r.status_code == 200, r.text
    final = api.post(from_order, json={"kind": "final"}).json()
    assert (final["deducted_gross"], final["amount_due"]) == ("357.00", "833.00")


def test_abschlag_und_schlussrechnung(api):
    p = party(api)
    o = confirmed_order(api, p)
    from_order = f"/api/rechnungen/invoices/from-order/{o['id']}"
    r = api.post(from_order, json={"kind": "advance"})
    assert r.status_code == 422  # Prozentsatz fehlt
    advance = api.post(from_order, json={"kind": "advance", "advance_percent": 30}).json()
    assert advance["kind"] == "advance" and advance["total_gross"] == "357.00"
    assert advance["lines"][0]["name"] == f"Abschlag 30 % zu Auftrag {o['number']}"
    advance = api.post(f"/api/rechnungen/invoices/{advance['id']}/finalize").json()
    order_url = f"/api/auftraege/orders/{o['id']}"
    assert api.get(order_url).json()["invoiced_at"] is None  # Abschlag rechnet nicht ab

    hits = api.get("/api/rechnungen/advances", params={"party_id": p["id"]}).json()
    assert [h["number"] for h in hits] == [advance["number"]]
    final = api.post(from_order, json={"kind": "final"}).json()
    assert [d["advance_number"] for d in final["deductions"]] == [advance["number"]]
    assert final["deductions"][0]["vat"] == "57.00"
    assert final["deducted_gross"] == "357.00" and final["amount_due"] == "833.00"
    assert api.get("/api/rechnungen/advances", params={"party_id": p["id"]}).json() == []

    advance_url = f"/api/rechnungen/invoices/{advance['id']}"
    r = api.post(f"{advance_url}/cancel")
    assert r.status_code == 409 and "Schlussrechnung" in r.json()["detail"]

    final = api.post(f"/api/rechnungen/invoices/{final['id']}/finalize").json()
    assert final["status"] == "open" and api.get(order_url).json()["invoiced_at"]
    storno = api.post(f"/api/rechnungen/invoices/{final['id']}/cancel").json()
    assert storno["amount_due"] == "-833.00"
    assert [d["gross"] for d in storno["deductions"]] == ["-357.00"]
    # Abschlag wieder frei, Auftrag wieder offen
    hits = api.get("/api/rechnungen/advances", params={"party_id": p["id"]}).json()
    assert [h["number"] for h in hits] == [advance["number"]]
    assert api.get(order_url).json()["invoiced_at"] is None


def test_belegtexte_fuer_schlussrechnung_und_storno():
    inv = Invoice(
        kind="final",
        invoice_date=TODAY,
        service_date=date(2026, 11, 2),
        service_date_end=date(2026, 11, 30),
        due_date=date(2026, 12, 19),
        payment_terms_days=14,
        total_gross=Decimal("1190.00"),
        amount_due=Decimal("833.00"),
        small_business=False,
    )
    inv.deductions = [
        Deduction(
            advance_number="R202600001",
            advance_date=date(2026, 11, 1),
            gross=Decimal("357.00"),
            net=Decimal("300.00"),
            vat=Decimal("57.00"),
        )
    ]
    assert service.service_period(inv) == "02.11.2026 – 30.11.2026"
    assert service.deductions_text(inv) == (
        "abzüglich Abschlagsrechnung R202600001 vom 01.11.2026: 357,00 € "
        "(netto 300,00 €, USt 57,00 €)\nNoch zu zahlen: 833,00 €"
    )
    assert service.payment_text(inv, "R202600002", None) == (
        "Bitte überweisen Sie den Betrag von 833,00 € ohne Abzug bis zum 19.12.2026 unter "
        "Angabe der Rechnungsnummer R202600002."
    )
    storno = Invoice(kind="cancellation", amount_due=Decimal("-833.00"))
    original = Invoice(number="R202600002", invoice_date=date(2026, 12, 5))
    assert service.payment_text(storno, "R202600003", original) == (
        "Diese Stornorechnung hebt die Rechnung R202600002 vom 05.12.2026 vollständig auf."
    )


def test_mitgelieferte_vorlage_ohne_unbekannte_platzhalter(api):
    kinds = {k["key"]: k for k in api.get("/api/document-kinds").json()}
    assert kinds["rechnungen.rechnung"]["has_builtin_template"] is True
    r = api.post(
        "/api/document-templates",
        data={"data": json.dumps({"kind": "rechnungen.rechnung", "name": "Rechnung"})},
        files={"file": ("r.odt", invoice_template(), "application/vnd.oasis.opendocument.text")},
    )
    assert r.status_code == 201, r.text
    check = r.json()["check"]
    assert check["unknown"] == [] and check["unknown_blocks"] == []


# ---------- Versand ----------


def test_versand_schreibt_fest_und_haengt_pdf_an(api, db_url):
    p = party(api)
    inv = draft(api, p)
    url = f"/api/rechnungen/invoices/{inv['id']}"
    body = {"to": ["jana@brandt.example.com"], "subject": "Ihre Rechnung", "body": "Hallo"}
    r = api.post(f"{url}/send", json=body)
    assert r.status_code == 422 and "Mailkonto" in r.json()["detail"]
    assert api.get(url).json()["number"] is None  # nichts festgeschrieben

    r = api.post(
        "/api/mail/accounts",
        json={
            "purpose": "invoice",
            "host": "127.0.0.1",
            "port": 2525,
            "security": "starttls",
            "username": "test",
            "password": "geheim-genug-123",
            "from_name": "Buchhaltung",
            "from_address": "rechnung@example.com",
        },
    )
    assert r.status_code == 201, r.text
    sent = api.post(f"{url}/send", json=body).json()
    assert sent["number"] == number(1) and sent["sent_at"]
    rows = sql(
        db_url,
        "SELECT o.subject, f.filename FROM mail_outbox o "
        "JOIN mail_attachments a ON a.mail_id = o.id JOIN files f ON f.id = a.file_id",
    )
    assert rows == [("Ihre Rechnung", f"Rechnung_{number(1)}.pdf")]


# ---------- Liste, Textbausteine, Schnittstelle ----------


def test_liste_filter_und_suche(api):
    p = party(api)
    other = party(api, FIRMA | {"company_name": "Zander KG"})
    a = finalized(api, p, subject="Fahrzeug")
    draft(api, other)
    items = api.get("/api/rechnungen/invoices").json()
    assert items["total"] == 2 and items["open_total"] == "119.00"
    found = api.get("/api/rechnungen/invoices", params={"q": "Zander"}).json()["items"]
    assert [x["party_name"] for x in found] == ["Zander KG"]
    found = api.get("/api/rechnungen/invoices", params={"q": "Fahrzeug"}).json()["items"]
    assert [x["number"] for x in found] == [a["number"]]
    drafts = api.get("/api/rechnungen/invoices", params={"status": "draft"}).json()
    assert drafts["total"] == 1 and drafts["open_total"] == "0"


def test_textbausteine_und_einstellungen(api):
    r = api.post("/api/rechnungen/texts", json={"name": "Dank", "kind": "closing", "text": "x"})
    assert r.status_code == 201
    r = api.post("/api/rechnungen/texts", json={"name": "Dank", "kind": "intro", "text": "y"})
    assert r.status_code == 409
    assert api.get("/api/rechnungen/settings").json() == {
        "small_business": False,
        "has_iban": True,
    }


def test_altbeleg_uebernehmen(api):
    p = party(api)
    data = {
        "number": "RE-2025-0042",
        "party_id": p["id"],
        "invoice_date": "2025-06-30",
        "gross": "238.00",
        "paid": "238.00",
        "dolibarr_id": 42,
    }
    r = api.post("/api/pruef/legacy", json=data)
    assert r.status_code == 200, r.text
    first = r.json()
    assert first["status"] == "paid" and first["lines"] == 1 and first["pdf"] > 0
    # wiederholbar: gleiche Dolibarr-ID, keine zweite Rechnung
    assert api.post("/api/pruef/legacy", json=data).json()["id"] == first["id"]
    r = api.post("/api/pruef/legacy", json=data | {"dolibarr_id": 43})
    assert r.status_code == 409  # Nummer schon vergeben

    inv = api.get(f"/api/rechnungen/invoices/{first['id']}").json()
    assert inv["legacy"] is True and inv["total_gross"] == "238.00"
    pdf = api.get(f"/api/rechnungen/invoices/{first['id']}/pdf")
    assert pdf.content == b"%PDF-1.4 Altbeleg RE-2025-0042"
    # Altbelege bremsen das Rechnungsdatum neuer Rechnungen nicht, Nummernkreis bleibt frei
    assert finalized(api, p)["number"] == number(1)
    assert api.get(f"/api/pruef/party/{p['id']}").json() == [number(1), "RE-2025-0042"]
    assert api.get(f"/api/pruef/party/{p['id']}", params={"only_open": True}).json() == [number(1)]


def test_rechnungen_zu_einem_auftrag(api):
    """`public.invoices_for_order` (0.52): auch Entwürfe, z. B. bevor ein Auftrag entfernt wird."""
    p = party(api)
    o = confirmed_order(api, p)
    assert api.get(f"/api/pruef/order/{o['id']}").json() == []
    from_order = f"/api/rechnungen/invoices/from-order/{o['id']}"
    advance = api.post(from_order, json={"kind": "advance", "advance_percent": 30}).json()
    advance = api.post(f"/api/rechnungen/invoices/{advance['id']}/finalize").json()
    api.post(from_order, json={"kind": "final"})
    other = confirmed_order(api, p)
    assert api.get(f"/api/pruef/order/{o['id']}").json() == [
        ["advance", advance["status"], advance["number"]],
        ["final", "draft", None],
    ]
    assert api.get(f"/api/pruef/order/{other['id']}").json() == []


def test_globale_suche(api):
    p = party(api)
    first = draft(api, p, subject="Schaufenster", customer_reference="PO-77")
    second = draft(api, p, lines=[LINES[0] | {"unit_price_gross": 1234.5}])

    def find(q: str) -> list[dict]:
        groups = api.post("/api/search", json={"q": q}).json()["groups"]
        hits = [h for g in groups if g["key"] == "rechnungen.invoice" for h in g["hits"]]
        listed = api.get("/api/rechnungen/invoices", params={"q": q}).json()
        assert {h["id"] for h in hits} == {x["id"] for x in listed["items"]}  # Liste wie Suche
        return hits

    assert {h["id"] for h in find("brandt")} == {first["id"], second["id"]}
    (hit,) = find("119,00")
    assert hit["id"] == first["id"] and hit["status"] == "Entwurf" and hit["number"] is None
    assert hit["title"] == "Brandt Logistik GmbH" and hit["subtitle"] == "Schaufenster"
    assert [h["id"] for h in find("1.234,50 €")] == [second["id"]]
    assert find("po-77")[0]["exact"] is True
    assert find("119,01") == []
