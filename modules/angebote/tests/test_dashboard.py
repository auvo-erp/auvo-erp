"""Angebote 0.5: Widget „Offene Angebote“ auf dem Dashboard."""

from datetime import timedelta

from auvo_erp.testing import CSRF, add_user, login, make_app
from fastapi.testclient import TestClient
from test_angebote import FIRMA, _candidates, quote
from test_kundenakte import TODAY, decide, released

URL = "/api/angebote/dashboard"


def test_offene_angebote(api):
    p = api.post("/api/parties", json=FIRMA).json()
    other = api.post("/api/parties", json=FIRMA | {"company_name": "Andere GmbH"}).json()
    soon = released(api, p, 100, valid_until=str(TODAY + timedelta(days=3)))
    later = released(api, other, 200, valid_until=str(TODAY + timedelta(days=30)))
    old = TODAY - timedelta(days=60)
    gone = released(api, p, 300, quote_date=str(old), valid_until=str(old + timedelta(days=30)))
    decide(api, released(api, p, 400), "accepted")
    decide(api, released(api, p, 500), "declined")
    quote(api, p)  # Entwurf zählt nicht

    r = api.get(URL)
    assert r.status_code == 200, r.text
    s = r.json()
    assert (s["open_count"], s["open_net"], s["expired_count"]) == (2, "300.00", 1)
    assert (s["accepted_count"], s["accepted_net"], s["declined_count"]) == (1, "400.00", 1)
    assert [(x["id"], x["days_left"]) for x in s["items"]] == [
        (gone["id"], -30),
        (soon["id"], 3),
        (later["id"], 30),
    ]
    assert s["items"][2]["party_name"] == "Andere GmbH" and s["items"][2]["total_net"] == "200.00"

    s = api.get(URL, params={"include_expired": False, "limit": 1}).json()
    assert [x["id"] for x in s["items"]] == [soon["id"]]
    assert s["expired_count"] == 1  # Summen bleiben gleich
    assert api.get(URL, params={"limit": 0}).status_code == 422


def test_nur_mit_leserecht(api, db_url, tenant_id):
    add_user(db_url, tenant_id, "ohne@example.com", password="Ein-sicheres-Passwort-42")
    with TestClient(make_app(db_url, _candidates()), headers=CSRF) as c:
        login(c, "ohne@example.com", "Ein-sicheres-Passwort-42")
        assert c.get(URL).status_code == 403
