"""Aufträge 0.4: Widget „Aufträge“ auf dem Dashboard."""

from datetime import timedelta

from auvo_erp.testing import CSRF, add_user, login, make_app
from fastapi.testclient import TestClient
from test_auftraege import FIRMA, _candidates, confirmed, order, party, sql
from test_kundenakte import TODAY, status

URL = "/api/auftraege/dashboard"


def test_auftraege(api, db_url):
    p = party(api)
    other = party(api, FIRMA | {"company_name": "Andere GmbH"})
    soon = confirmed(api, p, delivery_date=str(TODAY + timedelta(days=5)))
    late = confirmed(api, other, delivery_date=str(TODAY - timedelta(days=2)))
    status(api, late, "in_progress")
    undated = confirmed(api, p)
    first_done = confirmed(api, p)
    status(api, first_done, "done")
    second_done = confirmed(api, other)
    status(api, second_done, "done")
    # früher erledigt: steht zuerst
    sql(
        db_url,
        "UPDATE auftraege_orders SET done_at = now() - interval '10 days' "
        f"WHERE id = '{second_done['id']}' RETURNING id",
    )
    billed = confirmed(api, p)
    status(api, billed, "done")
    sql(
        db_url,
        f"UPDATE auftraege_orders SET invoiced_at = now() WHERE id = '{billed['id']}' RETURNING id",
    )
    order(api, p)  # Entwurf

    r = api.get(URL)
    assert r.status_code == 200, r.text
    s = r.json()
    assert (s["active_count"], s["active_net"], s["late_count"]) == (3, "300.00", 1)
    assert (s["uninvoiced_count"], s["uninvoiced_net"]) == (2, "200.00")
    assert s["list"] == "uninvoiced"
    assert [x["id"] for x in s["items"]] == [second_done["id"], first_done["id"]]
    assert s["items"][0]["party_name"] == "Andere GmbH"
    assert s["items"][0]["done_on"] == str(TODAY - timedelta(days=10))

    s = api.get(URL, params={"list": "delivery"}).json()
    assert [(x["id"], x["days_to_delivery"]) for x in s["items"]] == [
        (late["id"], -2),
        (soon["id"], 5),
        (undated["id"], None),
    ]
    assert s["items"][0]["status"] == "in_progress"
    assert len(api.get(URL, params={"list": "delivery", "limit": 1}).json()["items"]) == 1
    assert api.get(URL, params={"list": "alle"}).status_code == 422


def test_nur_mit_leserecht(api, db_url, tenant_id):
    add_user(db_url, tenant_id, "ohne@example.com", password="Ein-sicheres-Passwort-42")
    with TestClient(make_app(db_url, _candidates()), headers=CSRF) as c:
        login(c, "ohne@example.com", "Ein-sicheres-Passwort-42")
        assert c.get(URL).status_code == 403
