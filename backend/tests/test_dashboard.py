"""Dashboard je Benutzer, Vorlagen je Rolle (Kern 0.32)."""

from conftest import CSRF, add_user, assign_role, login, make_app
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text


def item(i: str, widget: str = "core.system", x=0, y=0, w=4, h=2, **config) -> dict:
    return {"id": i, "widget": widget, "x": x, "y": y, "w": w, "h": h, "config": config}


def role_id(db_url: str, tenant_id: str, key: str) -> str:
    engine = create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})
        rid = conn.execute(text("SELECT id::text FROM roles WHERE key = :k"), {"k": key}).scalar()
    engine.dispose()
    return rid


def client_for(db_url: str, tenant_id: str, email: str, *roles: str) -> TestClient:
    uid = add_user(db_url, tenant_id, email)
    for r in roles:
        assign_role(db_url, tenant_id, uid, r)
    c = TestClient(make_app(db_url), headers=CSRF)
    c.__enter__()
    login(c, email)
    return c


def test_eigenes_dashboard(api):
    assert api.get("/api/dashboard").json() == {"items": [], "source": "default", "role_name": None}
    layout = [item("a", x=0, w=6, days=30, mode="offen"), item("b", "rechnungen.offen", x=6, w=6)]
    r = api.put("/api/dashboard", json={"items": layout})
    assert r.status_code == 200 and r.json()["source"] == "user"
    got = api.get("/api/dashboard").json()
    assert got["source"] == "user"
    assert got["items"] == layout


def test_layout_wird_geprueft(api):
    bad = [
        [item("a", x=10, w=4)],  # ragt über 12 Spalten
        [item("a"), item("a", y=2)],  # doppelte ID
        [item(f"i{n}", y=n) for n in range(41)],  # zu viele
        [item("a", widget="ohnepunkt")],
        [item("a", w=0)],
        [{**item("a"), "config": {"Gross": 1}}],
        [{**item("a"), "config": {"liste": [1, 2]}}],
    ]
    for items in bad:
        assert api.put("/api/dashboard", json={"items": items}).status_code == 422, items
    assert api.get("/api/dashboard").json()["source"] == "default"


def test_vorlage_je_rolle(api, db_url, tenant_id):
    office, readonly = role_id(db_url, tenant_id, "office"), role_id(db_url, tenant_id, "readonly")
    tpl = [item("v", "core.quick", w=12)]
    assert (
        api.put(f"/api/dashboard/templates/{readonly}", json={"items": [item("r")]}).status_code
        == 200
    )
    assert api.put(f"/api/dashboard/templates/{office}", json={"items": tpl}).status_code == 200

    infos = {t["role_name"]: t["has_template"] for t in api.get("/api/dashboard/templates").json()}
    assert infos["Büro/Vertrieb"] and infos["Nur lesen"] and not infos["Administrator"]
    names = [t["role_name"] for t in api.get("/api/dashboard/templates").json()]
    assert names[:2] == ["Administrator", "Büro/Vertrieb"]

    # mehrere Rollen: Büro/Vertrieb kommt vor Nur lesen
    c = client_for(db_url, tenant_id, "buero@example.com", "readonly", "office")
    try:
        got = c.get("/api/dashboard").json()
        assert (got["source"], got["role_name"], got["items"]) == ("role", "Büro/Vertrieb", tpl)
        c.put("/api/dashboard", json={"items": [item("eigen")]})
        assert c.get("/api/dashboard").json()["source"] == "user"
        reset = c.delete("/api/dashboard").json()
        assert reset["source"] == "role" and reset["items"] == tpl
        # Vorlagen bearbeiten nur mit settings.manage
        assert c.get("/api/dashboard/templates").status_code == 403
        assert c.put(f"/api/dashboard/templates/{office}", json={"items": []}).status_code == 403
    finally:
        c.__exit__(None, None, None)

    assert api.delete(f"/api/dashboard/templates/{office}").status_code == 204
    assert api.get(f"/api/dashboard/templates/{office}").json()["source"] == "default"
    actions = [e["action"] for e in api.get("/api/audit").json()["items"]]
    assert "dashboard.template.save" in actions and "dashboard.template.delete" in actions


def test_ohne_rolle_standardauswahl_und_unbekannte_rolle(api, db_url, tenant_id):
    c = client_for(db_url, tenant_id, "ohne@example.com")
    try:
        assert c.get("/api/dashboard").json()["source"] == "default"
        assert c.put("/api/dashboard", json={"items": [item("x")]}).status_code == 200
    finally:
        c.__exit__(None, None, None)
    unknown = "00000000-0000-0000-0000-000000000001"
    assert api.get(f"/api/dashboard/templates/{unknown}").status_code == 404
    assert api.put(f"/api/dashboard/templates/{unknown}", json={"items": []}).status_code == 404


def test_dashboards_je_bereich(api, db_url, tenant_id):
    """Seit 0.40: Haupt-Dashboard und je Bereich eins, eigene und Vorlagen getrennt."""
    main = [item("m", "core.quick", w=12)]
    sales = [item("s", "rechnungen.offen", w=6)]
    assert api.put("/api/dashboard", json={"items": main}).status_code == 200
    r = api.put("/api/dashboard", params={"area": "verkauf"}, json={"items": sales})
    assert r.status_code == 200, r.text
    assert api.get("/api/dashboard").json()["items"] == main
    assert api.get("/api/dashboard", params={"area": "main"}).json()["items"] == main
    assert api.get("/api/dashboard", params={"area": "verkauf"}).json()["items"] == sales
    assert api.get("/api/dashboard", params={"area": "finanzen"}).json()["source"] == "default"
    assert api.get("/api/dashboard", params={"area": "gibtsnicht"}).status_code == 422

    # Zurücksetzen nur im Bereich
    assert api.delete("/api/dashboard", params={"area": "verkauf"}).json()["source"] == "default"
    assert api.get("/api/dashboard").json()["source"] == "user"

    # Vorlagen je Bereich
    office = role_id(db_url, tenant_id, "office")
    url = f"/api/dashboard/templates/{office}"
    assert api.put(url, params={"area": "finanzen"}, json={"items": sales}).status_code == 200
    assert api.get(url).json()["source"] == "default"
    assert api.get(url, params={"area": "finanzen"}).json()["items"] == sales
    infos = {t["role_name"]: t for t in api.get("/api/dashboard/templates").json()}
    assert infos["Büro/Vertrieb"]["areas"] == ["finanzen"]
    assert infos["Büro/Vertrieb"]["has_template"] is True

    c = client_for(db_url, tenant_id, "fin@example.com", "office")
    try:
        assert c.get("/api/dashboard", params={"area": "finanzen"}).json()["source"] == "role"
        assert c.get("/api/dashboard").json()["source"] == "default"
    finally:
        c.__exit__(None, None, None)

    log = api.get("/api/audit", params={"q": "dashboard.template.save"}).json()["items"]
    assert "(Finanzen)" in log[0]["summary"]
    assert api.delete(url, params={"area": "finanzen"}).status_code == 204
    assert api.get(url, params={"area": "finanzen"}).json()["source"] == "default"
