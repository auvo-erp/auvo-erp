"""Kern 0.25: E-Mail-Adresse für Rechnungen am Kunden."""

import uuid

from test_import_schnittstelle import run

from auvo_erp import core_api

FIRMA = {"kind": "company", "company_name": "Brandt Logistik GmbH", "email": "info@example.com"}


def test_rechnungs_email(api, db_url, tenant_id):
    r = api.post("/api/parties", json=FIRMA | {"invoice_email": "  "})
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["invoice_email"] is None  # leer = keine eigene Adresse

    r = api.patch(f"/api/parties/{p['id']}", json={"invoice_email": "keine-mail"})
    assert r.status_code == 422 and r.json()["detail"][0]["loc"] == ["body", "invoice_email"]
    r = api.patch(f"/api/parties/{p['id']}", json={"invoice_email": "rechnung@example.com"})
    assert r.status_code == 200 and r.json()["invoice_email"] == "rechnung@example.com"

    info = run(db_url, tenant_id, lambda s: core_api.get_party(s, uuid.UUID(p["id"])))
    assert info.invoice_email == "rechnung@example.com" and info.email == "info@example.com"

    history = api.get("/api/audit", params={"entity_type": "party", "entity_id": p["id"]}).json()
    assert any("E-Mail für Rechnungen" in e["summary"] for e in history["items"]), history
