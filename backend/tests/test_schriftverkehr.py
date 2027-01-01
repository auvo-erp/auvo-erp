"""Schriftverkehr im Kern: Rechte, gesperrte Kunden, Belege eines Kunden."""

import uuid
from datetime import date

from sqlalchemy import create_engine, text


def customer(api) -> dict:
    r = api.post("/api/parties", json={"kind": "company", "company_name": "Muster GmbH"})
    assert r.status_code == 201, r.text
    return r.json()


def test_leer_und_unbekannter_kunde(api):
    p = customer(api)
    assert api.get(f"/api/parties/{p['id']}/correspondence").json() == {"items": [], "more": False}
    assert api.get(f"/api/parties/{p['id']}/documents").json() == []
    assert api.get(f"/api/parties/{uuid.uuid4()}/documents").status_code == 404


def test_briefe_mit_suche(api):
    p = customer(api)
    for subject in ("Zusage", "Absage"):
        r = api.post(
            f"/api/parties/{p['id']}/letters",
            json={"letter_date": str(date.today()), "subject": subject, "body": "Guten Tag"},
        )
        assert r.status_code == 201, r.text
    url = f"/api/parties/{p['id']}/correspondence"
    assert [i["title"] for i in api.get(url).json()["items"]] == ["Absage", "Zusage"]
    [found] = api.get(url, params={"q": "zusa"}).json()["items"]
    assert found["kind"] == "letter" and found["direction"] == "out"
    assert [d["subtitle"] for d in api.get(f"/api/parties/{p['id']}/documents").json()] != []


def test_gesperrter_kunde_liefert_keine_belege(api, db_url, tenant_id):
    p = customer(api)
    api.post(
        f"/api/parties/{p['id']}/letters",
        json={"letter_date": str(date.today()), "subject": "Zusage", "body": "Guten Tag"},
    )
    engine = create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)})
        conn.execute(text("UPDATE parties SET locked_at = now(), locked_until = now()"))
    engine.dispose()
    assert api.get(f"/api/parties/{p['id']}/documents").json() == []
