"""Rollen, Gruppen, Rechte: Prüfung an jeder Route, Systemrollen, Schutz vor Rechteausweitung."""

import re

import pytest
from conftest import CSRF, add_tenant, add_user, assign_role, enable_mfa, login, make_app
from fastapi.testclient import TestClient

from auvo_erp.access.deps import AUTH_ONLY_ROUTES
from auvo_erp.access.registry import has_permission, valid_grant
from auvo_erp.auth.deps import PUBLIC_ROUTES

PW = "Ein-Testpasswort-fuer-Rollen"


@pytest.fixture
def as_user(db_url, tenant_id, admin_id):
    """Fabrik: Benutzer mit den angegebenen Systemrollen anlegen und angemeldeten Client liefern."""
    clients = []

    def make(email: str, *roles: str) -> TestClient:
        uid = add_user(db_url, tenant_id, email, password=PW, name=email.split("@")[0])
        for role in roles:
            assign_role(db_url, tenant_id, uid, role)
        if "admin" in roles:
            enable_mfa(db_url, uid)
        client = TestClient(make_app(db_url), headers=CSRF)
        client.__enter__()
        clients.append(client)
        login(client, email, PW)
        client.user_id = uid  # type: ignore[attr-defined]
        return client

    yield make
    for c in clients:
        c.__exit__(None, None, None)


def role_id(api, key: str) -> str:
    return next(r["id"] for r in api.get("/api/access/roles").json() if r["key"] == key)


# ---------- Musterprüfung ----------


def test_muster():
    assert has_permission({"*"}, "parties.write")
    assert has_permission({"parties.*"}, "parties.archive")
    assert not has_permission({"parties.*"}, "fields.manage")
    assert has_permission({"*.read"}, "rechnungen.read")
    assert not has_permission({"*.read"}, "parties.write")
    assert not has_permission({"parties.read"}, "parties.write")
    known = ["parties.read", "parties.write"]
    assert valid_grant("parties.*", known) and valid_grant("*.read", known)
    assert not valid_grant("gibtsnicht.*", known) and not valid_grant("parties.loeschen", known)


# ---------- Jede Route verlangt ein Recht ----------


def test_ohne_rolle_nur_eigene_routen(as_user):
    """Angemeldet ohne Rolle: überall 403, außer den Routen für alle Angemeldeten."""
    client = as_user("ohne@example.com")
    allowed = set()
    for path, operations in client.app.openapi()["paths"].items():
        url = re.sub(r"\{[^}]+\}", "00000000-0000-0000-0000-000000000000", path)
        for method in operations:
            if (method.upper(), path) in PUBLIC_ROUTES:
                continue  # z. B. Abmelden
            r = client.request(method.upper(), url, json={})
            if r.status_code != 403:
                allowed.add((method.upper(), path))
    assert allowed == AUTH_ONLY_ROUTES


def test_me_liefert_rechte(api, as_user):
    assert api.get("/api/auth/me").json()["permissions"] == ["*"]
    leser = as_user("leser@example.com", "readonly")
    assert leser.get("/api/auth/me").json()["permissions"] == ["*.read"]


# ---------- Systemrollen ----------


def test_systemrollen_vorhanden(api):
    roles = {r["key"]: r for r in api.get("/api/access/roles").json()}
    assert set(roles) == {"admin", "office", "production", "accounting", "readonly"}
    assert roles["admin"]["permissions"] == ["*"] and roles["admin"]["user_count"] == 1
    assert all(r["is_system"] for r in roles.values())


def test_nur_lesen(as_user):
    c = as_user("leser@example.com", "readonly")
    assert c.get("/api/parties").status_code == 200
    r = c.post("/api/parties", json={"kind": "company", "company_name": "X"})
    assert r.status_code == 403 and r.json()["detail"] == "Dafür fehlt dir die Berechtigung"
    assert c.get("/api/users").status_code == 403


def test_buero_und_produktion(as_user):
    buero = as_user("buero@example.com", "office")
    r = buero.post("/api/parties", json={"kind": "company", "company_name": "Kunde"})
    assert r.status_code == 201
    pid = r.json()["id"]
    assert buero.post("/api/fields", json={}).status_code == 403

    prod = as_user("prod@example.com", "production")
    assert prod.get(f"/api/parties/{pid}").status_code == 200
    assert prod.patch(f"/api/parties/{pid}", json={"archived": True}).status_code == 403
    assert prod.patch(f"/api/parties/{pid}", json={"notes": "x"}).status_code == 403
    assert buero.patch(f"/api/parties/{pid}", json={"archived": True}).status_code == 200


def test_neuer_mandant_bekommt_systemrollen(db_url, tenant_id):
    from auvo_erp.cli import main as cli

    assert cli(["tenant", "create", "neu", "Neuer Mandant"]) == 0
    from sqlalchemy import create_engine, text

    engine = create_engine(db_url)
    with engine.begin() as conn:
        tid = conn.execute(text("SELECT id FROM tenants WHERE slug = 'neu'")).scalar_one()
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tid)})
        keys = conn.execute(text("SELECT key FROM roles ORDER BY key")).scalars().all()
    engine.dispose()
    assert keys == ["accounting", "admin", "office", "production", "readonly"]


def test_rollen_anderer_mandanten_unsichtbar(api, db_url):
    add_tenant(db_url, "Fremd", "fremd")
    assert len(api.get("/api/access/roles").json()) == 5


# ---------- Eigene Rollen ----------


def test_eigene_rolle_anlegen_aendern_loeschen(api, as_user):
    r = api.post(
        "/api/access/roles",
        json={"name": "Werkstatt", "permissions": ["parties.read", "parties.write"]},
    )
    assert r.status_code == 201
    role = r.json()
    assert role["key"] == "werkstatt" and not role["is_system"]
    assert api.post("/api/access/roles", json={"name": "Werkstatt"}).json()["key"] == "werkstatt-2"

    r = api.post("/api/access/roles", json={"name": "X", "permissions": ["gibtsnicht.tun"]})
    assert r.status_code == 422

    c = as_user("werk@example.com")
    assert c.get("/api/parties").status_code == 403
    api.put(f"/api/access/users/{c.user_id}/roles", json={"role_ids": [role["id"]]})
    assert c.get("/api/parties").status_code == 200  # wirkt sofort

    r = api.patch(f"/api/access/roles/{role['id']}", json={"permissions": []})
    assert r.status_code == 200 and r.json()["permissions"] == []
    assert c.get("/api/parties").status_code == 403

    assert api.delete(f"/api/access/roles/{role['id']}").status_code == 204
    assert api.get(f"/api/access/users/{c.user_id}").json()["role_ids"] == []


def test_systemrollen_geschuetzt(api):
    admin = role_id(api, "admin")
    r = api.patch(f"/api/access/roles/{admin}", json={"permissions": ["parties.read"]})
    assert r.status_code == 422
    assert api.delete(f"/api/access/roles/{role_id(api, 'readonly')}").status_code == 422
    # Systemrollen anpassen (außer Administrator) ist erlaubt
    r = api.patch(
        f"/api/access/roles/{role_id(api, 'production')}",
        json={"name": "Werkstatt", "permissions": ["parties.read", "parties.write"]},
    )
    assert r.status_code == 200 and r.json()["name"] == "Werkstatt"


def test_keine_rechteausweitung(api, as_user, db_url):
    """Wer Rollen verwalten darf, kann trotzdem nur eigene Rechte weitergeben."""
    verwalter = api.post(
        "/api/access/roles",
        json={"name": "Verwalter", "permissions": ["roles.manage", "users.manage", "parties.read"]},
    ).json()
    c = as_user("verwalter@example.com")
    api.put(f"/api/access/users/{c.user_id}/roles", json={"role_ids": [verwalter["id"]]})
    enable_mfa(db_url, c.user_id)  # Verwaltungsrechte verlangen Zwei-Faktor

    r = c.post("/api/access/roles", json={"name": "Mehr", "permissions": ["parties.write"]})
    assert r.status_code == 403
    r = c.post("/api/access/roles", json={"name": "Alles lesen", "permissions": ["*.read"]})
    assert r.status_code == 403
    r = c.patch(f"/api/access/roles/{verwalter['id']}", json={"permissions": ["*"]})
    assert r.status_code == 403
    # Administrator-Rolle an sich selbst vergeben
    r = c.put(
        f"/api/access/users/{c.user_id}/roles",
        json={"role_ids": [verwalter["id"], role_id(api, "admin")]},
    )
    assert r.status_code == 403
    # über eine Gruppe ebenso nicht
    r = c.post(
        "/api/access/groups",
        json={"name": "Trick", "member_ids": [c.user_id], "role_ids": [role_id(api, "admin")]},
    )
    assert r.status_code == 403
    # erlaubt: Rolle mit eigenen Rechten
    r = c.post("/api/access/roles", json={"name": "Leser", "permissions": ["parties.read"]})
    assert r.status_code == 201


# ---------- Gruppen ----------


def test_gruppe_vererbt_rollen(api, as_user):
    c = as_user("team@example.com")
    r = api.post(
        "/api/access/groups",
        json={"name": "Büro", "member_ids": [c.user_id], "role_ids": [role_id(api, "office")]},
    )
    assert r.status_code == 201
    group = r.json()
    assert c.post("/api/parties", json={"kind": "company", "company_name": "Y"}).status_code == 201
    access = api.get(f"/api/access/users/{c.user_id}").json()
    assert access["group_ids"] == [group["id"]] and access["permissions"] == ["parties.*"]

    assert api.post("/api/access/groups", json={"name": "Büro"}).status_code == 409
    api.patch(f"/api/access/groups/{group['id']}", json={"member_ids": []})
    assert c.get("/api/parties").status_code == 403


def test_gruppe_nur_mit_benutzern_des_mandanten(api, db_url):
    other = add_tenant(db_url, "Fremd", "fremd")
    fremd = add_user(db_url, other, "fremd@example.com")
    r = api.post("/api/access/groups", json={"name": "X", "member_ids": [fremd]})
    assert r.status_code == 422


# ---------- Letzter Administrator ----------


def test_letzter_admin_bleibt(api, admin_id, as_user, db_url, tenant_id):
    r = api.put(f"/api/access/users/{admin_id}/roles", json={"role_ids": []})
    assert r.status_code == 422
    assert r.json()["detail"] == "Mindestens ein aktiver Administrator muss bleiben"
    assert api.get("/api/auth/me").json()["permissions"] == ["*"]

    # über eine Gruppe ist auch Administrator; dann geht es
    g = api.post(
        "/api/access/groups",
        json={"name": "Admins", "member_ids": [admin_id], "role_ids": [role_id(api, "admin")]},
    ).json()
    assert api.put(f"/api/access/users/{admin_id}/roles", json={"role_ids": []}).status_code == 200
    assert api.delete(f"/api/access/groups/{g['id']}").status_code == 422
    assert api.patch(f"/api/access/groups/{g['id']}", json={"member_ids": []}).status_code == 422

    # zweiten Admin sperren geht, den letzten aktiven nicht
    zweiter = add_user(db_url, tenant_id, "zweiter@example.com", name="Zweiter", admin=True)
    assert api.patch(f"/api/users/{zweiter}", json={"active": False}).status_code == 200
    c = as_user("chef@example.com", "admin")
    assert c.patch(f"/api/users/{zweiter}", json={"active": True}).status_code == 200
