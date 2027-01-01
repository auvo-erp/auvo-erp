"""Angebote 0.3: Zusammenfassung für die Karte in der Kundenakte."""

import uuid
from datetime import date, timedelta

from auvo_erp.testing import CSRF, add_user, login, make_app
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from test_angebote import FIRMA, _candidates, quote

BASE = "/api/angebote/quotes"
TODAY = date.today()


def released(api, p: dict, net: int, **values) -> dict:
    lines = [{"kind": "free", "name": "Folierung", "unit_price_gross": str(net * 119 / 100)}]
    q = quote(api, p, lines=lines, **values)
    r = api.post(f"{BASE}/{q['id']}/finalize")
    assert r.status_code == 200, r.text
    return r.json()


def decide(api, q: dict, status: str) -> None:
    r = api.post(f"{BASE}/{q['id']}/status", json={"status": status})
    assert r.status_code == 200, r.text


def test_zusammenfassung_fuer_die_kundenakte(api, db_url):
    p = api.post("/api/parties", json=FIRMA).json()
    other = api.post("/api/parties", json=FIRMA | {"company_name": "Andere GmbH"}).json()

    released(api, p, 100)  # offen
    old = TODAY - timedelta(days=60)
    released(
        api, p, 200, quote_date=str(old), valid_until=str(old + timedelta(days=30))
    )  # abgelaufen
    decide(api, released(api, p, 300), "accepted")
    decide(api, released(api, p, 400), "declined")
    # vor über 12 Monaten angenommen: zählt nicht
    long_ago = released(api, p, 500)
    decide(api, long_ago, "accepted")
    engine = create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(
            text("SELECT set_config('app.tenant_id', (SELECT id::text FROM tenants), true)")
        )
        conn.execute(
            text(
                "UPDATE angebote_quotes SET decided_at = now() - interval '400 days' WHERE id = :id"
            ),
            {"id": long_ago["id"]},
        )
    engine.dispose()
    # ersetzte Version zählt nicht, die neue schon
    v1 = released(api, p, 50)
    assert api.post(f"{BASE}/{v1['id']}/new-version").status_code == 201
    v2 = api.get(BASE, params={"status": "draft", "party_id": p["id"]}).json()["items"][0]
    assert api.post(f"{BASE}/{v2['id']}/finalize").status_code == 200
    quote(api, p)  # Entwurf
    released(api, other, 999)

    r = api.get(f"/api/angebote/parties/{p['id']}/summary")
    assert r.status_code == 200, r.text
    assert r.json() == {
        "open_count": 2,
        "open_net": "150.00",
        "expired_count": 1,
        "since": str(TODAY - timedelta(days=365)),
        "accepted_count": 1,
        "accepted_net": "300.00",
        "declined_count": 1,
    }
    assert api.get(f"/api/angebote/parties/{uuid.uuid4()}/summary").status_code == 404


def test_zusammenfassung_nur_mit_leserecht(api, db_url, tenant_id):
    p = api.post("/api/parties", json=FIRMA).json()
    add_user(db_url, tenant_id, "ohne@example.com", password="Ein-sicheres-Passwort-42")
    with TestClient(make_app(db_url, _candidates()), headers=CSRF) as c:
        login(c, "ohne@example.com", "Ein-sicheres-Passwort-42")
        assert c.get(f"/api/angebote/parties/{p['id']}/summary").status_code == 403
