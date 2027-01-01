"""Persönliche Einstellungen (Favoriten der Navigation) je Benutzer und Mandant."""

from conftest import ADMIN_EMAIL, CSRF, add_tenant, add_user, assign_role, login, make_app
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

URL = "/api/me/preferences/nav.favorites"


def test_favoriten_speichern_und_lesen(api):
    assert api.get(URL).json() == {"key": "nav.favorites", "value": []}
    r = api.put(URL, json={"value": ["/rechnungen", "/kunden"]})
    assert r.status_code == 200
    assert api.get(URL).json()["value"] == ["/rechnungen", "/kunden"]
    api.put(URL, json={"value": ["/kunden"]})  # überschreibt
    assert api.get(URL).json()["value"] == ["/kunden"]


def test_nur_bekannte_schluessel_und_gepruefte_werte(api):
    assert api.get("/api/me/preferences/irgendwas").status_code == 404
    assert api.put("/api/me/preferences/irgendwas", json={"value": 1}).status_code == 404
    for bad in ["/kunden", ["kunden"], ["/a b"], [f"/{i}" for i in range(21)], [{"x": 1}]]:
        r = api.put(URL, json={"value": bad})
        assert r.status_code == 422, bad
        assert r.json()["detail"][0]["msg"] == "Ungültiger Wert für diese Einstellung"


def test_ansicht(api):
    """Hell, dunkel oder wie das Gerät (Standard)."""
    url = "/api/me/preferences/ui.theme"
    assert api.get(url).json() == {"key": "ui.theme", "value": "system"}
    assert api.put(url, json={"value": "light"}).status_code == 200
    assert api.get(url).json()["value"] == "light"
    for bad in ["blau", None, ["light"]]:
        assert api.put(url, json={"value": bad}).status_code == 422, bad


def test_je_benutzer_und_mandant(api, db_url, tenant_id, admin_id):
    """Ohne besonderes Recht nutzbar; andere Benutzer und Mandanten sehen nichts davon."""
    api.put(URL, json={"value": ["/rechnungen"]})

    add_user(db_url, tenant_id, "ohne.rolle@example.com")
    with TestClient(make_app(db_url), headers=CSRF) as other:
        login(other, "ohne.rolle@example.com")
        assert other.get(URL).json()["value"] == []
        assert other.put(URL, json={"value": ["/kunden"]}).status_code == 200
    assert api.get(URL).json()["value"] == ["/rechnungen"]

    b = add_tenant(db_url, "Zweiter", "zweiter")
    engine = create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO memberships (tenant_id, user_id, accepted_at) VALUES (:t, :u, now())"
            ),
            {"t": b, "u": admin_id},
        )
    engine.dispose()
    assign_role(db_url, b, admin_id, "admin")
    assert api.post("/api/auth/switch-tenant", json={"tenant_id": str(b)}).status_code == 200
    assert api.get(URL).json()["value"] == []
    assert login(api, ADMIN_EMAIL, tenant="standard")["me"]["tenant"]["slug"] == "standard"
    assert api.get(URL).json()["value"] == ["/rechnungen"]
