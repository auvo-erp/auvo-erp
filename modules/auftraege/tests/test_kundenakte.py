"""Aufträge 0.2: Zusammenfassung für die Karte in der Kundenakte, Filter „nicht abgerechnet“."""

import uuid
from datetime import date, timedelta

from auvo_erp.testing import CSRF, add_user, login, make_app
from fastapi.testclient import TestClient
from test_auftraege import FIRMA, _candidates, confirmed, order, party, sql

BASE = "/api/auftraege"
TODAY = date.today()


def status(api, o: dict, value: str) -> None:
    r = api.post(f"{BASE}/orders/{o['id']}/status", json={"status": value})
    assert r.status_code == 200, r.text


def test_zusammenfassung_und_filter_nicht_abgerechnet(api, db_url):
    p = party(api)
    other = party(api, FIRMA | {"company_name": "Andere GmbH"})

    confirmed(api, p, delivery_date=str(TODAY + timedelta(days=5)))  # aktiv, 100 netto
    late = confirmed(api, p, delivery_date=str(TODAY - timedelta(days=2)))  # verspätet
    status(api, late, "in_progress")
    open_done = confirmed(api, p)
    status(api, open_done, "done")  # erledigt, nicht abgerechnet
    billed = confirmed(api, p)
    status(api, billed, "done")
    sql(
        db_url,
        f"UPDATE auftraege_orders SET invoiced_at = now() WHERE id = '{billed['id']}' RETURNING id",
    )
    cancelled = confirmed(api, p)
    status(api, cancelled, "cancelled")
    order(api, p)  # Entwurf
    done_other = confirmed(api, other)
    status(api, done_other, "done")

    r = api.get(f"{BASE}/parties/{p['id']}/summary")
    assert r.status_code == 200, r.text
    assert r.json() == {
        "active_count": 2,
        "active_net": "200.00",
        "late_count": 1,
        "uninvoiced_count": 1,
        "uninvoiced_net": "100.00",
    }
    assert api.get(f"{BASE}/parties/{uuid.uuid4()}/summary").status_code == 404

    ids = [
        x["id"] for x in api.get(f"{BASE}/orders", params={"status": "uninvoiced"}).json()["items"]
    ]
    assert sorted(ids) == sorted([open_done["id"], done_other["id"]])
    r = api.get(f"{BASE}/orders", params={"status": "uninvoiced", "party_id": p["id"]})
    assert [x["id"] for x in r.json()["items"]] == [open_done["id"]]


def test_zusammenfassung_nur_mit_leserecht(api, db_url, tenant_id):
    p = party(api)
    add_user(db_url, tenant_id, "ohne@example.com", password="Ein-sicheres-Passwort-42")
    with TestClient(make_app(db_url, _candidates()), headers=CSRF) as c:
        login(c, "ohne@example.com", "Ein-sicheres-Passwort-42")
        assert c.get(f"{BASE}/parties/{p['id']}/summary").status_code == 403
