"""Angebote über die API: Anlegen, Positionen, Summen, Freigabe, Versionen, PDF, Versand, Rechte."""

import json
import uuid
from datetime import date, timedelta

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from auvo_erp import core_api
from auvo_erp.testing import CSRF, add_user, assign_role, login, make_app
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

import auvo_erp_angebote.models  # noqa: F401 – Tabellen in den Metadaten
from auvo_erp_angebote.template import quote_template

TABLES = [
    "angebote_quotes",
    "angebote_lines",
    "angebote_texts",
    "angebote_online",
    "angebote_answers",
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


def party(api) -> dict:
    r = api.post("/api/parties", json=FIRMA)
    assert r.status_code == 201, r.text
    return r.json()


def article(api, **values) -> dict:
    data = {"name": "T-Shirt Basic", "price_gross": "20.00", "unit": "C62"} | values
    r = api.post("/api/artikel/items", json=data)
    assert r.status_code == 201, r.text
    return r.json()


def quote(api, p: dict, **values) -> dict:
    data = {"party_id": p["id"], "lines": [{"kind": "free", "name": "Beratung"}]} | values
    r = api.post("/api/angebote/quotes", json=data)
    assert r.status_code == 201, r.text
    return r.json()


def sql(db_url: str, query: str) -> list:
    engine = create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(
            text("SELECT set_config('app.tenant_id', (SELECT id::text FROM tenants), true)")
        )
        rows = conn.execute(text(query)).all()
    engine.dispose()
    return rows


# ---------- Datenbank ----------


def test_migration_entspricht_dem_modell(db_url):
    engine = create_engine(db_url)
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), core_api.Base.metadata)
    engine.dispose()
    assert [d for d in diff if "angebote_" in repr(d)] == [], diff


def test_alle_tabellen_mit_rls(db_url):
    engine = create_engine(db_url)
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT relname, relrowsecurity AND relforcerowsecurity FROM pg_class "
                "WHERE relname LIKE 'angebote\\_%' AND relkind = 'r'"
            )
        ).all()
    engine.dispose()
    assert dict(rows) == dict.fromkeys(TABLES, True)


# ---------- Anlegen, Positionen, Summen ----------


def test_angebot_mit_artikeln_staffel_und_summen(api):
    p = party(api)
    shirt = article(api)
    r = api.put(
        f"/api/artikel/items/{shirt['id']}/tiers", json=[{"min_qty": 10, "price_gross": 15}]
    )
    assert r.status_code == 200, r.text
    mug = article(api, name="Tasse", price_gross="10.70", tax_rate=7)

    q = quote(
        api,
        p,
        contact_id=p["contacts"][0]["id"],
        subject="Firmenshirts",
        lines=[
            {"kind": "heading", "name": "Textil"},
            {"kind": "item", "item_id": shirt["id"], "quantity": 10},
            {"kind": "item", "item_id": mug["id"], "quantity": 1, "discount_percent": 10},
            {"kind": "subtotal"},
            {"kind": "free", "name": "Druckvorstufe", "unit_price_gross": "59.50"},
            {"kind": "text", "description": "Lieferung frei Haus"},
        ],
    )
    assert q["status"] == "draft" and q["number"] is None and q["version"] == 1
    assert q["party_name"] == "Brandt Logistik GmbH"
    lines = q["lines"]
    assert [ln["position"] for ln in lines] == [1, 2, 3, 4, 5, 6]
    shirt_line = lines[1]
    assert shirt_line["unit_price_gross"] == "15.0000"  # Staffel ab 10
    assert shirt_line["price_manual"] is False and shirt_line["item_number"] == shirt["number"]
    assert shirt_line["name"] == "T-Shirt Basic"
    assert lines[2]["total_gross"] == "9.63"  # 10,70 − 10 %
    assert lines[3]["total_gross"] == "159.63"  # Zwischensumme
    assert lines[0]["total_gross"] is None and lines[5]["total_gross"] is None
    assert q["total_gross"] == "219.13"
    vats = {v["rate"]: v["vat"] for v in q["vat_groups"]}
    assert vats == {"19.00": "33.45", "7.00": "0.63"}  # 209,50 × 19/119; 9,63 × 7/107
    # gültig bis: Angebotsdatum + 30 Tage (Einstellung)
    assert q["valid_until"] == (date.fromisoformat(q["quote_date"]) + timedelta(30)).isoformat()


def test_gesamtrabatt_und_eigener_preis(api):
    p = party(api)
    shirt = article(api)
    q = quote(
        api,
        p,
        discount_percent=10,
        lines=[{"kind": "item", "item_id": shirt["id"], "quantity": 2, "unit_price_gross": 18}],
    )
    line = q["lines"][0]
    assert line["price_manual"] is True and line["unit_price_gross"] == "18.0000"
    assert q["lines_gross"] == "36.00" and q["discount_amount"] == "3.60"
    assert q["total_gross"] == "32.40"


def test_kleinunternehmer_ohne_steuer(api):
    api.put("/api/company", json=COMPANY | {"small_business": True})
    q = quote(api, party(api), lines=[{"kind": "free", "name": "X", "unit_price_gross": 119}])
    assert q["small_business"] is True
    assert q["total_gross"] == q["total_net"] == "119.00" and q["total_vat"] == "0.00"
    assert api.get("/api/angebote/settings").json()["small_business"] is True


def test_artikelbeschreibung_nicht_in_positionen(api):
    a = article(api, description="Langer Text für den Shop")
    q = quote(api, party(api), lines=[{"kind": "item", "item_id": a["id"], "quantity": 1}])
    assert q["lines"][0]["description"] is None and q["lines"][0]["name"] == "T-Shirt Basic"


def test_pruefung_beim_anlegen(api):
    p = party(api)
    other = api.post("/api/parties", json={"kind": "person", "last_name": "Meier"}).json()
    r = api.post(
        "/api/angebote/quotes",
        json={
            "party_id": p["id"],
            "lines": [
                {"kind": "free"},
                {"kind": "item", "item_id": p["id"]},
                {"kind": "text"},
                {"kind": "free", "name": "X", "item_id": p["id"]},
            ],
        },
    )
    assert r.status_code == 422
    locs = {tuple(e["loc"]) for e in r.json()["detail"]}
    assert ("body", "lines", 0, "name") in locs
    assert ("body", "lines", 1, "item_id") in locs
    assert ("body", "lines", 2, "name") in locs
    assert ("body", "lines", 3, "item_id") in locs

    r = api.post("/api/angebote/quotes", json={"party_id": p["id"], "contact_id": other["id"]})
    assert r.status_code == 422 and r.json()["detail"][0]["loc"] == ["body", "contact_id"]
    r = api.post("/api/angebote/quotes", json={"party_id": str(uuid.uuid4())})
    assert r.status_code == 422 and r.json()["detail"][0]["loc"] == ["body", "party_id"]
    r = api.post(
        "/api/angebote/quotes",
        json={"party_id": p["id"], "quote_date": "2026-12-05", "valid_until": "2026-12-01"},
    )
    assert r.status_code == 422 and r.json()["detail"][0]["loc"] == ["body", "valid_until"]
    r = api.post("/api/angebote/quotes", json={"party_id": p["id"], "discount_percent": 101})
    assert r.status_code == 422


def test_entwurf_bearbeiten(api):
    p = party(api)
    q = quote(api, p, contact_id=p["contacts"][0]["id"])
    r = api.patch(
        f"/api/angebote/quotes/{q['id']}",
        json={"subject": "Neu", "lines": [{"kind": "free", "name": "A", "unit_price_gross": 5}]},
    )
    assert r.status_code == 200, r.text
    assert r.json()["subject"] == "Neu" and r.json()["total_gross"] == "5.00"
    assert len(r.json()["lines"]) == 1
    # anderer Kunde: Ansprechpartner fällt weg
    other = api.post("/api/parties", json={"kind": "person", "last_name": "Meier"}).json()
    r = api.patch(f"/api/angebote/quotes/{q['id']}", json={"party_id": other["id"]})
    assert r.status_code == 200 and r.json()["contact_id"] is None
    r = api.patch(f"/api/angebote/quotes/{q['id']}", json={"party_id": None})
    assert r.status_code == 422
    # Entwurf löschen
    assert api.delete(f"/api/angebote/quotes/{q['id']}").status_code == 204
    assert api.get(f"/api/angebote/quotes/{q['id']}").status_code == 404


# ---------- Freigabe, Sperre, Versionen ----------


def test_freigabe_nummer_pdf_und_sperre(api, db_url):
    api.put("/api/company", json=COMPANY)
    p = party(api)
    empty = quote(api, p, lines=[{"kind": "text", "description": "nur Text"}])
    r = api.post(f"/api/angebote/quotes/{empty['id']}/finalize")
    assert r.status_code == 422  # ohne Positionen

    q = quote(api, p, lines=[{"kind": "free", "name": "Folierung", "unit_price_gross": 119}])
    r = api.post(f"/api/angebote/quotes/{q['id']}/finalize")
    assert r.status_code == 200, r.text
    done = r.json()
    year = date.today().year
    assert done["number"] == f"A{year}00001" and done["status"] == "open" and done["has_pdf"]

    pdf = api.get(f"/api/angebote/quotes/{q['id']}/pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF-")
    assert pdf.headers["content-type"] == "application/octet-stream"
    assert f"Angebot_A{year}00001.pdf" in pdf.headers["content-disposition"]

    # gesperrt; Notizen bleiben änderbar
    r = api.patch(f"/api/angebote/quotes/{q['id']}", json={"subject": "x"})
    assert r.status_code == 409
    assert (
        api.patch(f"/api/angebote/quotes/{q['id']}", json={"notes": "angerufen"}).status_code == 200
    )
    assert api.delete(f"/api/angebote/quotes/{q['id']}").status_code == 409
    assert api.post(f"/api/angebote/quotes/{q['id']}/finalize").status_code == 409

    # Audit-Log
    log = api.get(
        "/api/audit", params={"entity_type": "angebote.quote", "entity_id": q["id"]}
    ).json()["items"]
    assert any(e["action"] == "angebote.quote.finalized" for e in log)


def test_neue_version_ersetzt_alte(api):
    p = party(api)
    q = quote(api, p, lines=[{"kind": "free", "name": "A", "unit_price_gross": 10}])
    first = api.post(f"/api/angebote/quotes/{q['id']}/finalize").json()
    assert api.post(f"/api/angebote/quotes/{q['id']}/new-version").status_code == 201
    # nur eine neue Version je Angebot
    assert api.post(f"/api/angebote/quotes/{q['id']}/new-version").status_code == 409
    v2 = api.get("/api/angebote/quotes", params={"status": "draft"}).json()["items"][0]
    assert v2["version"] == 2 and v2["number"] is None
    r = api.patch(f"/api/angebote/quotes/{v2['id']}", json={"discount_percent": 5})
    assert r.json()["replaces_id"] == q["id"]
    done = api.post(f"/api/angebote/quotes/{v2['id']}/finalize").json()
    assert done["number"] == f"{first['number']}-2"
    old = api.get(f"/api/angebote/quotes/{q['id']}").json()
    assert old["status"] == "replaced" and old["replaced_by_id"] == v2["id"]
    # Liste ohne ersetzte
    ids = [x["id"] for x in api.get("/api/angebote/quotes").json()["items"]]
    assert ids == [v2["id"]]
    # Nummernkreis läuft normal weiter
    nxt = quote(api, p)
    assert api.post(f"/api/angebote/quotes/{nxt['id']}/finalize").json()["number"].endswith("02")


def test_status_angenommen_abgelehnt_abgelaufen(api):
    p = party(api)
    q = quote(api, p, quote_date="2026-01-01", valid_until="2026-01-31")
    assert (
        api.post(f"/api/angebote/quotes/{q['id']}/status", json={"status": "accepted"}).status_code
        == 409
    )
    api.post(f"/api/angebote/quotes/{q['id']}/finalize")
    assert api.get(f"/api/angebote/quotes/{q['id']}").json()["expired"] is True
    assert [
        x["id"]
        for x in api.get("/api/angebote/quotes", params={"status": "expired"}).json()["items"]
    ] == [q["id"]]
    assert api.get("/api/angebote/quotes", params={"status": "open"}).json()["total"] == 0

    r = api.post(f"/api/angebote/quotes/{q['id']}/status", json={"status": "accepted"})
    assert r.status_code == 200 and r.json()["status"] == "accepted" and r.json()["decided_at"]
    assert r.json()["expired"] is False
    r = api.post(f"/api/angebote/quotes/{q['id']}/status", json={"status": "open"})
    assert r.json()["status"] == "open" and r.json()["decided_at"] is None
    r = api.post(f"/api/angebote/quotes/{q['id']}/status", json={"status": "declined"})
    assert r.json()["status"] == "declined"
    assert api.post(f"/api/angebote/quotes/{q['id']}/new-version").status_code == 201


def test_kopie_fuer_anderen_kunden_mit_aktuellem_preis(api):
    p = party(api)
    shirt = article(api)
    q = quote(api, p, lines=[{"kind": "item", "item_id": shirt["id"], "quantity": 1}])
    api.post(f"/api/angebote/quotes/{q['id']}/finalize")
    api.patch(f"/api/artikel/items/{shirt['id']}", json={"price_gross": "25.00"})
    other = api.post("/api/parties", json={"kind": "person", "last_name": "Meier"}).json()
    r = api.post(f"/api/angebote/quotes/{q['id']}/copy", json={"party_id": other["id"]})
    assert r.status_code == 201, r.text
    copy = r.json()
    assert copy["party_id"] == other["id"] and copy["status"] == "draft" and copy["version"] == 1
    assert copy["replaces_id"] is None and copy["total_gross"] == "25.00"


def test_entwurf_als_pdf_vorschau(api):
    q = quote(api, party(api))
    r = api.get(f"/api/angebote/quotes/{q['id']}/pdf")
    assert r.status_code == 200 and r.content.startswith(b"%PDF-")
    assert "Angebot_Entwurf.pdf" in r.headers["content-disposition"]
    again = api.get(f"/api/angebote/quotes/{q['id']}").json()
    assert again["status"] == "draft" and again["number"] is None


# ---------- Vorlage ----------


def test_mitgelieferte_vorlage_ohne_unbekannte_platzhalter(api):
    kinds = {k["key"]: k for k in api.get("/api/document-kinds").json()}
    assert kinds["angebote.angebot"]["has_builtin_template"] is True
    r = api.post(
        "/api/document-templates",
        data={"data": json.dumps({"kind": "angebote.angebot", "name": "Angebot"})},
        files={
            "file": ("angebot.odt", quote_template(), "application/vnd.oasis.opendocument.text")
        },
    )
    assert r.status_code == 201, r.text
    check = r.json()["check"]
    assert check["unknown"] == [] and check["unknown_blocks"] == []


# ---------- Versand ----------


def test_versand_ohne_mailkonto(api):
    q = quote(api, party(api))
    body = {"to": ["jana@brandt.example.com"], "subject": "Angebot", "body": "Hallo"}
    r = api.post(f"/api/angebote/quotes/{q['id']}/send", json=body)
    assert r.status_code == 422 and "Mailkonto" in r.json()["detail"]
    # nichts freigegeben, Nummer zurückgegeben
    assert api.get(f"/api/angebote/quotes/{q['id']}").json()["status"] == "draft"


def test_versand_gibt_frei_und_haengt_pdf_an(api, db_url):
    r = api.post(
        "/api/mail/accounts",
        json={
            "purpose": "offer",
            "host": "127.0.0.1",
            "port": 2525,
            "security": "starttls",
            "username": "test",
            "password": "geheim-genug-123",
            "from_name": "Angebote",
            "from_address": "angebote@example.com",
        },
    )
    assert r.status_code == 201, r.text
    q = quote(api, party(api))
    body = {"to": ["jana@brandt.example.com"], "subject": "Ihr Angebot", "body": "Hallo"}
    r = api.post(f"/api/angebote/quotes/{q['id']}/send", json=body)
    assert r.status_code == 200, r.text
    sent = r.json()
    assert sent["status"] == "open" and sent["number"] and sent["sent_at"]
    rows = sql(
        db_url,
        "SELECT o.subject, f.filename FROM mail_outbox o "
        "JOIN mail_attachments a ON a.mail_id = o.id JOIN files f ON f.id = a.file_id",
    )
    assert rows == [("Ihr Angebot", f"Angebot_{sent['number']}.pdf")]


# ---------- Textbausteine und Einstellungen ----------


def test_textbausteine(api):
    r = api.post("/api/angebote/texts", json={"name": "Standard", "kind": "intro", "text": "Gern"})
    assert r.status_code == 201
    t = r.json()
    r = api.post("/api/angebote/texts", json={"name": "Standard", "kind": "closing", "text": "x"})
    assert r.status_code == 409
    r = api.patch(f"/api/angebote/texts/{t['id']}", json={"archived": True})
    assert r.json()["archived_at"]
    assert api.get("/api/angebote/texts").json() == []
    assert len(api.get("/api/angebote/texts", params={"archived": True}).json()) == 1


def test_einstellungen_gueltigkeit(api):
    """Seit 0.6 unter Einstellungen → Module → Angebote (Moduleinstellungen des Kerns)."""
    assert api.get("/api/angebote/settings").json()["validity_days"] == 30
    r = api.put("/api/modules/angebote/settings", json={"values": {"validity_days": 14}})
    assert r.status_code == 200, r.text
    assert api.get("/api/angebote/settings").json()["validity_days"] == 14
    q = quote(api, party(api), quote_date="2026-12-01")
    assert q["valid_until"] == "2026-12-15"
    r = api.put("/api/modules/angebote/settings", json={"values": {"validity_days": 0}})
    assert r.status_code == 422
    # die alte Route zum Speichern gibt es nicht mehr
    assert api.put("/api/angebote/settings", json={"validity_days": 14}).status_code == 405


# ---------- Suche und Rechte ----------


def test_suche_nach_kunde_und_betreff(api):
    p = party(api)
    other = api.post("/api/parties", json={"kind": "person", "last_name": "Meier"}).json()
    quote(api, p, subject="Fahrzeugfolierung")
    quote(api, other, subject="Stickerei")
    found = api.get("/api/angebote/quotes", params={"q": "brandt"}).json()
    assert [x["subject"] for x in found["items"]] == ["Fahrzeugfolierung"]
    found = api.get("/api/angebote/quotes", params={"q": "stick"}).json()
    assert [x["party_name"] for x in found["items"]] == ["Meier"]
    found = api.get("/api/angebote/quotes", params={"party_id": other["id"]}).json()
    assert found["total"] == 1


def test_rechte(db_url, tenant_id, api):
    q = quote(api, party(api))
    user = add_user(db_url, tenant_id, "leser@example.com", name="Leser")
    with TestClient(make_app(db_url, _candidates()), headers=CSRF) as c:
        login(c, "leser@example.com")
        assert c.get("/api/angebote/quotes").status_code == 403
        assign_role(db_url, tenant_id, user, "readonly")
        assert c.get("/api/angebote/quotes").status_code == 200
        assert c.get(f"/api/angebote/quotes/{q['id']}").status_code == 200
        assert c.patch(f"/api/angebote/quotes/{q['id']}", json={"subject": "x"}).status_code == 403
        assert (
            c.post(
                "/api/angebote/texts", json={"name": "a", "kind": "intro", "text": "b"}
            ).status_code
            == 403
        )


def _candidates():
    from auvo_erp_artikel import ArtikelModul

    from auvo_erp_angebote import AngeboteModul

    return [("artikel", lambda: ArtikelModul), ("angebote", lambda: AngeboteModul)]


def test_artikelauswahl(api):
    article(api, name="Kugelschreiber", price_gross="1.19")
    hits = api.get("/api/angebote/items", params={"q": "kugel"}).json()
    assert [(h["name"], h["unit_label"], h["price_gross"]) for h in hits] == [
        ("Kugelschreiber", "Stück", "1.1900")
    ]


def test_schnittstelle_fuer_auftraege(api):
    p = party(api)
    q = quote(api, p, lines=[{"kind": "free", "name": "A", "unit_price_gross": 10}])
    assert api.post(f"/api/pruef/accept/{q['id']}").status_code == 409  # Entwurf
    number = api.post(f"/api/angebote/quotes/{q['id']}/finalize").json()["number"]
    r = api.post(f"/api/pruef/accept/{q['id']}")
    assert r.json() == {"status": "accepted", "lines": 1}
    assert api.post(f"/api/pruef/accept/{q['id']}").status_code == 200  # schon angenommen
    assert api.get(f"/api/angebote/quotes/{q['id']}").json()["decided_at"]
    assert api.get(f"/api/pruef/party/{p['id']}").json() == [number]


def test_freitext_darf_null_sein(api):
    # vorher Serverfehler: max_length hing an str | None
    p = party(api)
    lines = [{"kind": "free", "name": "Beratung", "description": None}]
    doc = quote(api, p, lines=lines, subject=None, intro=None, closing=None, notes=None)
    assert doc["notes"] is None and doc["lines"][0]["description"] is None
    r = api.patch(f"/api/angebote/quotes/{doc['id']}", json={"subject": None, "notes": None})
    assert r.status_code == 200, r.text
    r = api.post(
        "/api/angebote/quotes", json={"party_id": p["id"], "lines": lines, "notes": "x" * 10001}
    )
    assert r.status_code == 422 and r.json()["detail"][0]["loc"] == ["body", "notes"]


def test_globale_suche(api):
    q = quote(api, party(api), subject="Messestand")
    for term in ("messestand", "brandt"):
        groups = {g["key"]: g for g in api.post("/api/search", json={"q": term}).json()["groups"]}
        (hit,) = groups["angebote.quote"]["hits"]
        assert hit["path"] == f"/angebote/{q['id']}" and hit["status"] == "Entwurf"
        assert hit["subtitle"] == "Messestand"
