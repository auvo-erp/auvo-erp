"""Aufträge über die API: Anlegen, aus Angebot, Bestätigung mit Fassungen, Lieferschein,
Status, Versand, Rechte und Schnittstelle für Rechnungen."""

import json
from datetime import date

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from auvo_erp import core_api
from auvo_erp.testing import CSRF, add_user, assign_role, login, make_app
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

import auvo_erp_auftraege.models  # noqa: F401 – Tabellen in den Metadaten
from auvo_erp_auftraege.template import confirmation_template, delivery_note_template

TABLES = [
    "auftraege_orders",
    "auftraege_lines",
    "auftraege_documents",
    "auftraege_texts",
    "auftraege_files",
    "auftraege_approvals",
    "auftraege_shipping_methods",
    "auftraege_shipments",
    "auftraege_carrier_accounts",
    "auftraege_approval_files",
    "auftraege_delivery_lines",
]
FIRMA = {
    "kind": "company",
    "company_name": "Brandt Logistik GmbH",
    "email": "info@brandt.example.com",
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
}
YEAR = date.today().year


def party(api, data=FIRMA) -> dict:
    r = api.post("/api/parties", json=data)
    assert r.status_code == 201, r.text
    return r.json()


def article(api, **values) -> dict:
    data = {"name": "T-Shirt Basic", "price_gross": "20.00", "unit": "C62"} | values
    r = api.post("/api/artikel/items", json=data)
    assert r.status_code == 201, r.text
    return r.json()


def order(api, p: dict, **values) -> dict:
    lines = [{"kind": "free", "name": "Folierung", "unit_price_gross": 119}]
    r = api.post("/api/auftraege/orders", json={"party_id": p["id"], "lines": lines} | values)
    assert r.status_code == 201, r.text
    return r.json()


def confirmed(api, p: dict, **values) -> dict:
    o = order(api, p, **values)
    r = api.post(f"/api/auftraege/orders/{o['id']}/confirm")
    assert r.status_code == 200, r.text
    return r.json()


def sql(db_url: str, query: str) -> list:
    engine = create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(
            text("SELECT set_config('app.tenant_id', (SELECT id::text FROM tenants), true)")
        )
        result = conn.execute(text(query))
        rows = result.all() if result.returns_rows else []
    engine.dispose()
    return rows


def mail_account(api) -> None:
    r = api.post(
        "/api/mail/accounts",
        json={
            "purpose": "offer",
            "host": "127.0.0.1",
            "port": 2525,
            "security": "starttls",
            "username": "test",
            "password": "geheim-genug-123",
            "from_name": "Aufträge",
            "from_address": "auftraege@example.com",
        },
    )
    assert r.status_code == 201, r.text


# ---------- Datenbank ----------


def test_migration_entspricht_dem_modell(db_url):
    engine = create_engine(db_url)
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), core_api.Base.metadata)
    engine.dispose()
    assert [d for d in diff if any(t in repr(d) for t in TABLES)] == [], diff


def test_alle_tabellen_mit_rls(db_url):
    engine = create_engine(db_url)
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT relname, relrowsecurity AND relforcerowsecurity FROM pg_class "
                "WHERE relname LIKE 'auftraege\\_%' AND relkind = 'r'"
            )
        ).all()
    engine.dispose()
    assert dict(rows) == dict.fromkeys(TABLES, True)


# ---------- Anlegen und Bearbeiten ----------


def test_auftrag_mit_artikel_staffel_und_summen(api):
    a = article(api, price_gross="20.00")
    r = api.put(f"/api/artikel/items/{a['id']}/tiers", json=[{"min_qty": 10, "price_gross": 15}])
    assert r.status_code == 200, r.text
    p = party(api)
    o = order(
        api,
        p,
        delivery_date="2026-12-20",
        customer_reference="PO-4711",
        discount_percent="10",
        lines=[
            {"kind": "heading", "name": "Textil"},
            {"kind": "item", "item_id": a["id"], "quantity": 10},
            {"kind": "free", "name": "Druck", "unit_price_gross": 7, "tax_rate": 7},
        ],
    )
    assert o["status"] == "draft" and o["number"] is None
    assert o["delivery_date"] == "2026-12-20" and o["customer_reference"] == "PO-4711"
    item = o["lines"][1]
    assert item["unit_price_gross"] == "15.0000" and not item["price_manual"]
    assert o["lines_gross"] == "157.00" and o["total_gross"] == "141.30"
    assert {v["rate"] for v in o["vat_groups"]} == {"19.00", "7.00"}
    assert o["party_name"] == "Brandt Logistik GmbH"


def test_artikelbeschreibung_nicht_in_positionen(api):
    a = article(api, description="Langer Text für den Shop")
    o = order(
        api,
        party(api),
        lines=[
            {"kind": "item", "item_id": a["id"], "quantity": 1},
            {"kind": "item", "item_id": a["id"], "quantity": 1, "description": "Druck vorne"},
        ],
    )
    assert [ln["description"] for ln in o["lines"]] == [None, "Druck vorne"]


def test_pruefung_beim_anlegen(api):
    p = party(api)
    other = party(api, {"kind": "person", "last_name": "Meier"})
    r = api.post(
        "/api/auftraege/orders",
        json={"party_id": p["id"], "contact_id": other["id"], "lines": []},
    )
    assert r.status_code == 422
    r = api.post("/api/auftraege/orders", json={"party_id": p["id"], "lines": [{"kind": "free"}]})
    assert r.status_code == 422 and "lines" in r.text


def test_bestaetigung_vergibt_nummer_und_bewahrt_fassungen(api):
    api.put("/api/company", json=COMPANY)
    p = party(api)
    empty = order(api, p, lines=[{"kind": "text", "description": "nur Text"}])
    assert api.post(f"/api/auftraege/orders/{empty['id']}/confirm").status_code == 422

    o = confirmed(api, p)
    assert o["number"] == f"AT{YEAR}00001" and o["status"] == "confirmed"
    assert [(d["kind"], d["revision"]) for d in o["documents"]] == [("confirmation", 1)]
    assert o["changed_since_confirmation"] is False
    doc = o["documents"][0]
    pdf = api.get(f"/api/auftraege/orders/{o['id']}/documents/{doc['id']}/pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF-")
    assert pdf.headers["content-type"] == "application/octet-stream"
    assert f"Auftragsbestaetigung_AT{YEAR}00001.pdf" in pdf.headers["content-disposition"]
    assert api.post(f"/api/auftraege/orders/{o['id']}/confirm").status_code == 409

    # ohne Änderung keine neue Fassung
    url = f"/api/auftraege/orders/{o['id']}"
    same = api.post(f"{url}/documents", json={"kind": "confirmation"}).json()
    assert len(same["documents"]) == 1

    # bestätigte Aufträge bleiben änderbar; danach neue Fassung
    r = api.patch(url, json={"delivery_date": "2027-01-15"})
    assert r.status_code == 200 and r.json()["changed_since_confirmation"] is True
    r = api.patch(url, json={"party_id": party(api)["id"]})
    assert r.status_code == 422  # Kunde nur im Entwurf
    new = api.post(f"{url}/documents", json={"kind": "confirmation"}).json()
    assert [d["revision"] for d in new["documents"]] == [2, 1]
    assert new["changed_since_confirmation"] is False
    assert api.delete(url).status_code == 409  # nicht mehr löschbar

    log = api.get("/api/audit", params={"entity_type": "auftraege.order", "entity_id": o["id"]})
    assert any(e["action"] == "auftraege.order.confirmed" for e in log.json()["items"])


def test_lieferschein_und_vorschau(api):
    p = party(api)
    o = order(api, p)
    r = api.get(f"/api/auftraege/orders/{o['id']}/preview", params={"kind": "delivery_note"})
    assert r.status_code == 200 and r.content.startswith(b"%PDF-")
    assert "Lieferschein_Vorschau.pdf" in r.headers["content-disposition"]
    assert api.get(f"/api/auftraege/orders/{o['id']}").json()["status"] == "draft"
    r = api.post(f"/api/auftraege/orders/{o['id']}/documents", json={"kind": "delivery_note"})
    assert r.status_code == 409  # erst bestätigen

    o = confirmed(api, p, delivery_address="Lager Nord\nLagerweg 2\n20457 Hamburg")
    r = api.post(f"/api/auftraege/orders/{o['id']}/documents", json={"kind": "delivery_note"})
    assert r.status_code == 200
    kinds = sorted((d["kind"], d["revision"]) for d in r.json()["documents"])
    assert kinds == [("confirmation", 1), ("delivery_note", 1)]


def test_status_ablauf(api):
    p = party(api)
    draft = order(api, p)
    r = api.post(f"/api/auftraege/orders/{draft['id']}/status", json={"status": "done"})
    assert r.status_code == 409  # erst bestätigen
    o = confirmed(api, p)
    url = f"/api/auftraege/orders/{o['id']}"

    def status(value):
        return api.post(f"{url}/status", json={"status": value})

    assert status("in_progress").json()["status"] == "in_progress"
    done = status("done").json()
    assert done["status"] == "done" and done["done_at"]
    assert api.patch(url, json={"subject": "x"}).status_code == 409  # gesperrt
    assert api.patch(url, json={"notes": "geliefert"}).status_code == 200
    assert status("in_progress").status_code == 200  # wieder öffnen
    cancelled = status("cancelled").json()
    assert cancelled["status"] == "cancelled" and cancelled["cancelled_at"]
    assert status("confirmed").status_code == 409
    r = api.post(f"{url}/documents", json={"kind": "confirmation"})
    assert r.status_code == 409


def test_liste_filter_und_suche(api):
    p = party(api)
    other = party(api, {"kind": "person", "last_name": "Meier"})
    order(api, p, subject="Fahrzeugfolierung", delivery_date="2026-12-10")
    confirmed(api, other, subject="Stickerei", delivery_date="2027-01-10", customer_reference="B-9")
    items = api.get("/api/auftraege/orders", params={"q": "brandt"}).json()["items"]
    assert [x["subject"] for x in items] == ["Fahrzeugfolierung"]
    items = api.get("/api/auftraege/orders", params={"q": "B-9"}).json()["items"]
    assert [x["party_name"] for x in items] == ["Meier"]
    items = api.get("/api/auftraege/orders", params={"status": "active"}).json()["items"]
    assert [x["subject"] for x in items] == ["Stickerei"]
    r = api.get("/api/auftraege/orders", params={"delivery_to": "2026-12-31", "sort": "delivery"})
    assert [x["subject"] for x in r.json()["items"]] == ["Fahrzeugfolierung"]


# ---------- Aus Angebot ----------


def test_auftrag_aus_angebot(api):
    api.put("/api/company", json=COMPANY)
    a = article(api, price_gross="20.00")
    p = party(api)
    r = api.post(
        "/api/angebote/quotes",
        json={
            "party_id": p["id"],
            "subject": "Messe",
            "intro": "Danke für Ihre Anfrage",
            "lines": [{"kind": "item", "item_id": a["id"], "quantity": 2}],
        },
    )
    q = r.json()
    r = api.post(f"/api/auftraege/orders/from-quote/{q['id']}")
    assert r.status_code == 409  # Entwurf
    q = api.post(f"/api/angebote/quotes/{q['id']}/finalize").json()
    hits = api.get("/api/auftraege/quotes", params={"party_id": p["id"]}).json()
    assert [(h["number"], h["order_id"]) for h in hits] == [(q["number"], None)]

    # Artikelpreis ändert sich danach: der Auftrag behält den Angebotspreis
    api.patch(f"/api/artikel/items/{a['id']}", json={"price_gross": "25.00"})
    r = api.post(f"/api/auftraege/orders/from-quote/{q['id']}")
    assert r.status_code == 201, r.text
    o = r.json()
    assert o["quote_number"] == q["number"] and o["subject"] == "Messe"
    assert o["intro"] == "Danke für Ihre Anfrage"
    assert o["lines"][0]["unit_price_gross"] == "20.0000" and o["total_gross"] == "40.00"
    assert api.get(f"/api/angebote/quotes/{q['id']}").json()["status"] == "accepted"
    hits = api.get("/api/auftraege/quotes", params={"party_id": p["id"]}).json()
    assert hits[0]["order_id"] == o["id"]
    assert api.post(f"/api/auftraege/orders/from-quote/{q['id']}").status_code == 409


# ---------- Vorlagen ----------


def test_mitgelieferte_vorlagen_ohne_unbekannte_platzhalter(api):
    kinds = {k["key"]: k for k in api.get("/api/document-kinds").json()}
    for kind, build in (
        ("auftraege.bestaetigung", confirmation_template),
        ("auftraege.lieferschein", delivery_note_template),
    ):
        assert kinds[kind]["has_builtin_template"] is True
        r = api.post(
            "/api/document-templates",
            data={"data": json.dumps({"kind": kind, "name": kind})},
            files={"file": ("beleg.odt", build(), "application/vnd.oasis.opendocument.text")},
        )
        assert r.status_code == 201, r.text
        check = r.json()["check"]
        assert check["unknown"] == [] and check["unknown_blocks"] == [], kind


# ---------- Versand ----------


def test_versand_ohne_mailkonto(api):
    o = order(api, party(api))
    body = {"to": ["jana@brandt.example.com"], "subject": "AB", "body": "Hallo"}
    r = api.post(f"/api/auftraege/orders/{o['id']}/send", json=body)
    assert r.status_code == 422 and "Mailkonto" in r.json()["detail"]
    again = api.get(f"/api/auftraege/orders/{o['id']}").json()
    assert again["status"] == "draft" and again["number"] is None


def test_versand_bestaetigt_und_sendet_neue_fassung(api, db_url):
    mail_account(api)
    o = order(api, party(api))
    url = f"/api/auftraege/orders/{o['id']}"
    body = {"to": ["jana@brandt.example.com"], "subject": "Ihre Bestellung", "body": "Hallo"}
    sent = api.post(f"{url}/send", json=body).json()
    assert sent["status"] == "confirmed" and sent["sent_at"]
    assert [d["revision"] for d in sent["documents"]] == [1]
    assert sent["documents"][0]["sent_at"]

    api.patch(url, json={"lines": [{"kind": "free", "name": "Mehr", "unit_price_gross": 200}]})
    sent = api.post(f"{url}/send", json=body | {"subject": "Geändert"}).json()
    assert [d["revision"] for d in sent["documents"]] == [2, 1]
    rows = sql(
        db_url,
        "SELECT o.subject, f.filename FROM mail_outbox o "
        "JOIN mail_attachments a ON a.mail_id = o.id JOIN files f ON f.id = a.file_id "
        "ORDER BY o.created_at",
    )
    number = sent["number"]
    assert rows == [
        ("Ihre Bestellung", f"Auftragsbestaetigung_{number}.pdf"),
        ("Geändert", f"Auftragsbestaetigung_{number}_2.pdf"),
    ]


# ---------- Textbausteine, Rechte, Schnittstelle ----------


def test_textbausteine(api):
    r = api.post("/api/auftraege/texts", json={"name": "Dank", "kind": "intro", "text": "Danke"})
    assert r.status_code == 201
    t = r.json()
    r = api.post("/api/auftraege/texts", json={"name": "Dank", "kind": "closing", "text": "x"})
    assert r.status_code == 409
    r = api.patch(f"/api/auftraege/texts/{t['id']}", json={"archived": True})
    assert r.json()["archived_at"]
    assert api.get("/api/auftraege/texts").json() == []
    assert api.get("/api/auftraege/settings").json() == {"small_business": False}


def test_rechte(db_url, tenant_id, api):
    o = order(api, party(api))
    user = add_user(db_url, tenant_id, "leser@example.com", name="Leser")
    with TestClient(make_app(db_url, _candidates()), headers=CSRF) as c:
        login(c, "leser@example.com")
        assert c.get("/api/auftraege/orders").status_code == 403
        assign_role(db_url, tenant_id, user, "readonly")
        assert c.get("/api/auftraege/orders").status_code == 200
        assert c.get(f"/api/auftraege/orders/{o['id']}").status_code == 200
        r = c.patch(f"/api/auftraege/orders/{o['id']}", json={"subject": "x"})
        assert r.status_code == 403
        assert c.post(f"/api/auftraege/orders/{o['id']}/confirm").status_code == 403


def _candidates():
    from auvo_erp_angebote import AngeboteModul
    from auvo_erp_artikel import ArtikelModul

    from auvo_erp_auftraege import AuftraegeModul

    return [
        ("artikel", lambda: ArtikelModul),
        ("angebote", lambda: AngeboteModul),
        ("auftraege", lambda: AuftraegeModul),
    ]


def test_schnittstelle_fuer_rechnungen(api):
    p = party(api)
    draft = order(api, p)
    assert api.post(f"/api/pruef/invoiced/{draft['id']}").status_code == 409
    o = confirmed(api, p)
    assert api.post(f"/api/pruef/invoiced/{o['id']}").json() == {"invoiced": True, "lines": 1}
    url = f"/api/auftraege/orders/{o['id']}"
    assert api.post(f"{url}/status", json={"status": "cancelled"}).status_code == 409
    api.post(f"{url}/status", json={"status": "in_progress"})
    api.post(f"{url}/status", json={"status": "done"})
    r = api.post(f"{url}/status", json={"status": "in_progress"})
    assert r.status_code == 409  # abgerechnet: nicht wieder öffnen
    r = api.post(f"/api/pruef/invoiced/{o['id']}", params={"value": False})
    assert r.json()["invoiced"] is False
    assert api.get(f"/api/pruef/party/{p['id']}").json() == [o["number"]]


def test_freitext_darf_null_sein(api):
    # vorher Serverfehler: max_length hing an str | None
    p = party(api)
    lines = [{"kind": "free", "name": "Folierung", "description": None}]
    doc = order(
        api,
        p,
        lines=lines,
        subject=None,
        intro=None,
        closing=None,
        notes=None,
        delivery_address=None,
        customer_reference=None,
    )
    assert doc["notes"] is None and doc["lines"][0]["description"] is None
    r = api.patch(f"/api/auftraege/orders/{doc['id']}", json={"subject": None, "notes": None})
    assert r.status_code == 200, r.text
    r = api.post(
        "/api/auftraege/orders", json={"party_id": p["id"], "lines": lines, "notes": "x" * 10001}
    )
    assert r.status_code == 422 and r.json()["detail"][0]["loc"] == ["body", "notes"]


def test_globale_suche(api):
    o = confirmed(api, party(api), customer_reference="PO-5")
    for term in (o["number"], "po-5"):
        groups = {g["key"]: g for g in api.post("/api/search", json={"q": term}).json()["groups"]}
        (hit,) = groups["auftraege.order"]["hits"]
        assert hit["path"] == f"/auftraege/{o['id']}" and hit["exact"] is True
        assert hit["status"] == "Bestätigt"
