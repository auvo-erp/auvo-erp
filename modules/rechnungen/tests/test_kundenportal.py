"""Übersicht im Kundenportal (0.87) mit Belegen aus allen Modulen: was der Kunde sieht und was
nicht."""

import pytest
from auvo_erp.portal import create_app
from auvo_erp.testing import CSRF, login, make_app, settings_for
from auvo_erp_angebote import AngeboteModul
from auvo_erp_artikel import ArtikelModul
from auvo_erp_auftraege import AuftraegeModul
from auvo_erp_portal import PortalModul
from auvo_erp_portal.account_api import ADDRESSES, GUESSES, REQUESTS
from fastapi.testclient import TestClient
from test_rechnungen import COMPANY, confirmed_order, draft, finalized, party, sql

from auvo_erp_rechnungen import RechnungenModul

CANDIDATES = [
    ("artikel", lambda: ArtikelModul),
    ("portal", lambda: PortalModul),
    ("angebote", lambda: AngeboteModul),
    ("auftraege", lambda: AuftraegeModul),
    ("rechnungen", lambda: RechnungenModul),
]
URL = "https://kunden.example.com"
ACCOUNT = "/api/portal/account"
MAIL = "kim@example.com"
FREMD = {"kind": "company", "company_name": "Fremd GmbH", "email": "fremd@example.com"}
KUNDE = {"kind": "company", "company_name": "Brandt GmbH", "email": MAIL}


@pytest.fixture
def api(db_url, admin_id):
    app = make_app(db_url, CANDIDATES, portal_url=URL)
    with TestClient(app, headers=CSRF) as client:
        login(client)
        assert client.put("/api/company", json=COMPANY).status_code == 200
        r = client.post(
            "/api/mail/accounts",
            json={
                "purpose": "general",
                "host": "127.0.0.1",
                "port": 2525,
                "security": "starttls",
                "username": "test",
                "password": "geheim-genug-123",
                "from_name": "Muster",
                "from_address": "info@example.com",
            },
        )
        assert r.status_code == 201, r.text
        yield client


@pytest.fixture
def portal(db_url):
    for throttle in (ADDRESSES, GUESSES, REQUESTS):
        throttle.clear()
    settings = settings_for(db_url, portal_url=URL, public_url="https://erp.example.com")
    with TestClient(create_app(settings, CANDIDATES), headers=CSRF) as client:
        yield client


def quote(api, p: dict) -> dict:
    lines = [{"kind": "free", "name": "Shirt", "unit_price_gross": "20.00"}]
    r = api.post("/api/angebote/quotes", json={"party_id": p["id"], "lines": lines})
    assert r.status_code == 201, r.text
    return r.json()


def send_quote(api, q: dict) -> dict:
    mail = {"to": ["einkauf@example.com"], "subject": "Angebot", "body": "Hallo"}
    r = api.post(f"/api/angebote/quotes/{q['id']}/send", json=mail)
    assert r.status_code == 200, r.text
    return r.json()


def sign_in(api, portal, db_url, p: dict) -> None:
    r = api.put(f"/api/portal/parties/{p['id']}/access", json={"enabled": True})
    assert r.status_code == 200, r.text
    assert portal.post(f"{ACCOUNT}/code", json={"email": MAIL}).status_code == 202
    subject = sql(db_url, "SELECT subject FROM mail_outbox WHERE subject LIKE '%Ihr Code%'")[
        -1
    ].subject
    assert portal.post(f"{ACCOUNT}/login", json={"code": subject[:6]}).status_code == 204


def test_uebersicht_mit_allen_belegen(api, portal, db_url):
    p, fremd = party(api, KUNDE), party(api, FREMD)
    offered = send_quote(api, quote(api, p))
    entwurf = quote(api, p)
    ungesendet = quote(api, p)
    assert api.post(f"/api/angebote/quotes/{ungesendet['id']}/finalize").status_code == 200
    o = confirmed_order(api, p)
    line = o["lines"][0]["id"]
    body = {"kind": "delivery_note", "lines": [{"line_id": line, "quantity": 1}]}
    r = api.post(f"/api/auftraege/orders/{o['id']}/documents", json=body)
    assert r.status_code == 200, r.text
    note = next(d for d in r.json()["documents"] if d["kind"] == "delivery_note")
    method = api.get("/api/auftraege/shipping-methods").json()[2]
    for number in ("0034 0434", None):
        body = {"document_id": note["id"], "method_id": method["id"], "tracking_number": number}
        body |= {"shipped_on": "2027-01-04", "note": "intern"}
        r = api.post(f"/api/auftraege/orders/{o['id']}/shipments", json=body)
        assert r.status_code == 201, r.text
    inv, inv_draft = finalized(api, p), draft(api, p)
    fremde = finalized(api, fremd)
    sign_in(api, portal, db_url, p)

    data = portal.get(ACCOUNT).json()
    found = {e["id"]: e for e in data["entries"]}
    assert [e["group"] for e in data["entries"]] == ["Angebote", "Aufträge", "Rechnungen"]
    assert set(found) == {offered["id"], o["id"], inv["id"]}
    assert found[offered["id"]]["todo"] and not found[inv["id"]]["todo"]
    assert found[o["id"]]["status"] == "Teilweise geliefert"
    assert found[inv["id"]]["status"].startswith("Offen, fällig am")

    view = portal.get(f"{ACCOUNT}/auftraege.order/{o['id']}").json()
    assert view["lines"][0]["note"] == "geliefert: 1 von 2" and view["actions"] == []
    # nur der Lieferschein; die Auftragsbestätigung ging noch nicht an den Kunden
    assert len(view["files"]) == 1 and view["files_as_list"]
    # Sendungen mit Verfolgung, ohne Notiz und Porto
    assert [s["text"] for s in view["shipping"]] == ["Verschickt am 04.01.2027 · DHL"] * 2
    urls = [(s["url"] or "").rpartition("=")[2] for s in view["shipping"]]
    assert urls == ["00340434", ""] and "intern" not in str(view)
    assert portal.get(f"{view['base']}/files/{view['files'][0]['id']}").content[:4] == b"%PDF"
    view = portal.get(f"{ACCOUNT}/rechnungen.invoice/{inv['id']}").json()
    assert inv["number"] in view["title"] and "offen" in view["reference"]
    assert portal.get(f"{view['base']}/files/{view['files'][0]['id']}").content[:4] == b"%PDF"

    hidden = {
        "angebote.quote": [entwurf["id"], ungesendet["id"]],
        "rechnungen.invoice": [inv_draft["id"], fremde["id"]],
        # richtige ID, falsche Art
        "auftraege.order": [inv["id"]],
    }
    for kind, ids in hidden.items():
        for target in ids:
            base = f"{ACCOUNT}/{kind}/{target}"
            assert portal.get(base).status_code == 404, kind
            assert portal.get(f"{base}/files/{target}").status_code == 404, kind


def test_annahme_ohne_link_wird_bestaetigt(api, portal, db_url):
    """Die Mail zum Angebot hatte keinen Link: Bestätigung an die angemeldete Adresse."""
    p = party(api, KUNDE)
    q = send_quote(api, quote(api, p))
    sign_in(api, portal, db_url, p)
    base = f"{ACCOUNT}/angebote.quote/{q['id']}"
    r = portal.post(f"{base}/answer", json={"action": "accepted", "name": "Kim Brandt"})
    assert r.status_code == 200, r.text
    assert r.json()["result"]["label"] == "Angenommen"
    rows = sql(db_url, "SELECT to_addrs FROM mail_outbox WHERE subject LIKE 'Bestätigung%'")
    assert [x.to_addrs for x in rows] == [[MAIL]]
    # der Auftrag dazu entsteht weiterhin von Hand
    assert [e["group"] for e in portal.get(ACCOUNT).json()["entries"]] == ["Angebote"]


def test_antwort_auf_rechnung_gibt_es_nicht(api, portal, db_url):
    p = party(api, KUNDE)
    inv = finalized(api, p)
    sign_in(api, portal, db_url, p)
    base = f"{ACCOUNT}/rechnungen.invoice/{inv['id']}"
    r = portal.post(f"{base}/answer", json={"action": "accepted", "name": "Kim Brandt"})
    assert r.status_code == 409
