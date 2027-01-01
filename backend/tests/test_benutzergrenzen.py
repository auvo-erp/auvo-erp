"""Grenzen der Benutzerverwaltung (Sicherheitsprüfung A1 und A2).

A1: Ein Mandant darf fremde Konten nicht übernehmen (Einladung bestehender Konten muss
    angenommen werden; Passwort, E-Mail und Zwei-Faktor nur, wenn man überall Admin ist).
A2: „Benutzer verwalten“ darf nichts an Benutzern ändern, die mehr Rechte haben.
"""

import pytest
from conftest import (
    ADMIN_EMAIL,
    CSRF,
    add_tenant,
    add_user,
    assign_role,
    enable_mfa,
    login,
    make_app,
)
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

PW = "Ein-sicheres-Testpasswort-42"


@pytest.fixture
def fremd(db_url, tenant_id):
    """Zweiter Mandant mit eigenem Admin und einem normalen Konto."""
    other = add_tenant(db_url, "Fremd GmbH", "fremd")
    add_user(db_url, other, "chef@example.com", password=PW, name="Chef Fremd", admin=True)
    uid = add_user(db_url, other, "konto@example.com", password=PW, name="Konto Fremd")
    assign_role(db_url, other, uid, "office")
    return {"tenant": other, "user": uid}


def client(db_url, email, password=PW, tenant=None) -> TestClient:
    c = TestClient(make_app(db_url), headers=CSRF)
    c.__enter__()
    login(c, email, password, tenant=tenant)
    return c


def login_status(db_url, email, tenant=None) -> int:
    with TestClient(make_app(db_url), headers=CSRF) as c:
        body = {"email": email, "password": PW} | ({"tenant": tenant} if tenant else {})
        return c.post("/api/auth/login", json=body).status_code


# ---------- A1: fremde Konten ----------


def test_a1_kontouebernahme_ueber_mandanten_verhindert(api, db_url, fremd):
    """Der Angriff aus dem Prüfbericht: einladen, Passwort-Link holen, anmelden."""
    r = api.post("/api/users", json={"email": "konto@example.com", "display_name": "Opfer"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["pending"] is True and body["link"] is None
    assert body["user"]["pending"] is True
    uid = body["user"]["id"]

    # Kein Link, kein Zwei-Faktor-Reset, keine E-Mail-Änderung
    r = api.post(f"/api/users/{uid}/link")
    assert r.status_code == 409
    assert api.post(f"/api/users/{uid}/reset-mfa").status_code == 403
    r = api.patch(f"/api/users/{uid}", json={"email": "angreifer@example.com"})
    assert r.status_code == 403
    r = api.patch(f"/api/users/{uid}", json={"display_name": "Umbenannt"})
    assert r.status_code == 403

    # Vor dem Annehmen kein Zugang zum einladenden Mandanten
    assert login_status(db_url, "konto@example.com", tenant="standard") == 403
    c = client(db_url, "konto@example.com")
    assert [t["slug"] for t in c.get("/api/auth/me").json()["tenants"]] == ["fremd"]
    c.__exit__(None, None, None)


def test_a1_auch_nach_annahme_kein_zugriff_auf_das_konto(api, db_url, fremd):
    uid = api.post(
        "/api/users", json={"email": "konto@example.com", "display_name": "Konto"}
    ).json()["user"]["id"]
    c = client(db_url, "konto@example.com")
    inv = c.get("/api/auth/invitations").json()
    assert len(inv) == 1 and inv[0]["tenant_name"] == "Test-Mandant"
    assert c.post(f"/api/auth/invitations/{inv[0]['tenant_id']}/accept").status_code == 204
    assert c.get("/api/auth/invitations").json() == []
    c.__exit__(None, None, None)
    assert login_status(db_url, "konto@example.com", tenant="standard") == 200

    detail = api.get(f"/api/users/{uid}").json()
    assert detail["pending"] is False and detail["may_manage_account"] is False
    assert api.post(f"/api/users/{uid}/link").status_code == 403
    assert api.post(f"/api/users/{uid}/reset-mfa").status_code == 403
    # Zugang im eigenen Mandanten sperren und Sitzungen hier beenden geht
    assert api.post(f"/api/users/{uid}/revoke-sessions").status_code == 204
    r = api.patch(f"/api/users/{uid}", json={"active": False})
    assert r.status_code == 200 and r.json()["active"] is False
    assert login_status(db_url, "konto@example.com", tenant="fremd") == 200


def test_a1_admin_in_allen_mandanten_darf(api, db_url, fremd):
    """Wer in jedem Mandanten des Kontos Admin ist, darf das Konto verwalten."""
    engine = create_engine(db_url)
    with engine.begin() as conn:
        admin_id = conn.execute(
            text("SELECT id::text FROM users WHERE email = :e"), {"e": ADMIN_EMAIL}
        ).scalar_one()
        conn.execute(
            text(
                "INSERT INTO memberships (tenant_id, user_id, accepted_at) VALUES (:t, :u, now())"
            ),
            {"t": fremd["tenant"], "u": admin_id},
        )
    engine.dispose()
    assign_role(db_url, fremd["tenant"], admin_id, "admin")
    api.post("/api/users", json={"email": "konto@example.com", "display_name": "Konto"})
    c = client(db_url, "konto@example.com")
    tid = c.get("/api/auth/invitations").json()[0]["tenant_id"]
    c.post(f"/api/auth/invitations/{tid}/accept")
    c.__exit__(None, None, None)

    uid = fremd["user"]
    assert api.get(f"/api/users/{uid}").json()["may_manage_account"] is True
    assert api.post(f"/api/users/{uid}/link").status_code == 200


def test_a1_einladung_ablehnen_und_zurueckziehen(api, db_url, fremd):
    uid = api.post(
        "/api/users", json={"email": "konto@example.com", "display_name": "Konto"}
    ).json()["user"]["id"]
    # doppelt einladen geht nicht, solange die Einladung läuft
    r = api.post("/api/users", json={"email": "konto@example.com", "display_name": "Konto"})
    assert r.status_code == 409

    c = client(db_url, "konto@example.com")
    tid = c.get("/api/auth/invitations").json()[0]["tenant_id"]
    assert c.post(f"/api/auth/invitations/{tid}/decline").status_code == 204
    assert c.post(f"/api/auth/invitations/{tid}/accept").status_code == 404
    c.__exit__(None, None, None)
    assert uid not in [u["id"] for u in api.get("/api/users").json()]

    # erneut einladen und als Verwaltung zurückziehen
    api.post("/api/users", json={"email": "konto@example.com", "display_name": "Konto"})
    assert api.delete(f"/api/users/{uid}/invitation").status_code == 204
    assert uid not in [u["id"] for u in api.get("/api/users").json()]
    actions = [e["action"] for e in api.get("/api/audit").json()["items"]]
    assert "user.invitation_declined" in actions and "user.invitation_withdrawn" in actions


def test_a1_einladung_verfaellt_nach_14_tagen(api, db_url, tenant_id, fremd):
    r = api.post("/api/users", json={"email": "konto@example.com", "display_name": "Konto"})
    expires = r.json()["user"]["invite_expires_at"]
    assert expires is not None
    engine = create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE memberships SET invite_expires_at = now() - interval '1 minute' "
                "WHERE tenant_id = :t AND accepted_at IS NULL"
            ),
            {"t": tenant_id},
        )
    engine.dispose()
    c = client(db_url, "konto@example.com")
    assert c.get("/api/auth/invitations").json() == []
    c.__exit__(None, None, None)
    # abgelaufene Einladung lässt sich erneuern
    r = api.post("/api/users", json={"email": "konto@example.com", "display_name": "Konto"})
    assert r.status_code == 201 and r.json()["pending"] is True


def test_a1_offene_einladung_schuetzt_auch_fremden_mandanten(api, db_url, tenant_id, fremd):
    """Lädt B ein Konto ein, das A gehört, darf A es danach nicht mehr übernehmen,
    sonst könnte A über die Einladung an Daten von B kommen."""
    uid = add_user(db_url, tenant_id, "neu@example.com", password=PW, name="Neu")
    chef = client(db_url, "chef@example.com")
    assert chef.post("/api/users", json={"email": "neu@example.com", "display_name": "Neu"}).json()[
        "pending"
    ]
    chef.__exit__(None, None, None)
    assert api.post(f"/api/users/{uid}/link").status_code == 403


def test_a1_einladung_per_mail(api, db_url, fremd):
    api.post(
        "/api/mail/accounts",
        json={
            "purpose": "system",
            "host": "127.0.0.1",
            "port": 1,
            "from_name": "Test",
            "from_address": "noreply@example.com",
        },
    )
    r = api.post("/api/users", json={"email": "konto@example.com", "display_name": "Konto"})
    assert r.json()["mail_queued"] is True
    mails = api.get("/api/mail/outbox").json()["items"]
    assert mails[0]["template_key"] == "tenant_invite"


# ---------- A2: keine Rechteausweitung über die Benutzerverwaltung ----------


@pytest.fixture
def verwalter(api, db_url, tenant_id):
    """Benutzer mit einer Rolle, die nur Benutzer verwalten darf."""
    role = api.post(
        "/api/access/roles", json={"name": "Benutzerpflege", "permissions": ["users.manage"]}
    ).json()
    uid = add_user(db_url, tenant_id, "pflege@example.com", password=PW, name="Pflege")
    api.put(f"/api/access/users/{uid}/roles", json={"role_ids": [role["id"]]})
    enable_mfa(db_url, uid)
    c = client(db_url, "pflege@example.com")
    yield c
    c.__exit__(None, None, None)


def test_a2_keine_aenderung_an_maechtigeren(api, admin_id, verwalter):
    detail = verwalter.get(f"/api/users/{admin_id}").json()
    assert detail["foreign_permissions"] == ["*"]
    assert verwalter.post(f"/api/users/{admin_id}/link").status_code == 403
    assert verwalter.post(f"/api/users/{admin_id}/reset-mfa").status_code == 403
    assert verwalter.post(f"/api/users/{admin_id}/revoke-sessions").status_code == 403
    r = verwalter.patch(f"/api/users/{admin_id}", json={"active": False})
    assert r.status_code == 403
    r = verwalter.patch(f"/api/users/{admin_id}", json={"email": "x@example.com"})
    assert r.status_code == 403
    # der Admin ist unverändert angemeldet und aktiv
    assert api.get("/api/auth/me").status_code == 200


def test_a2_gleichrangige_und_schwaechere_erlaubt(api, db_url, tenant_id, verwalter):
    uid = add_user(db_url, tenant_id, "werkstatt@example.com", password=PW, name="Werkstatt")
    assign_role(db_url, tenant_id, uid, "production")
    # production hat parties.read, das die Benutzerpflege nicht hat
    assert verwalter.post(f"/api/users/{uid}/link").status_code == 403

    plain = add_user(db_url, tenant_id, "ohne@example.com", password=PW, name="Ohne Rolle")
    assert verwalter.get(f"/api/users/{plain}").json()["foreign_permissions"] == []
    r = verwalter.post(f"/api/users/{plain}/link")
    assert r.status_code == 200 and r.json()["purpose"] == "password_reset"
    assert verwalter.patch(f"/api/users/{plain}", json={"active": False}).status_code == 200


# ---------- Zwei-Faktor für Verwaltungsrechte ----------


@pytest.mark.parametrize(
    "permission", ["users.manage", "roles.manage", "mail.manage", "audit.view", "fields.manage"]
)
def test_zwei_faktor_fuer_verwaltungsrechte(api, db_url, tenant_id, permission):
    role = api.post(
        "/api/access/roles", json={"name": f"Rolle {permission}", "permissions": [permission]}
    ).json()
    uid = add_user(db_url, tenant_id, "v@example.com", password=PW, name="V")
    api.put(f"/api/access/users/{uid}/roles", json={"role_ids": [role["id"]]})
    with TestClient(make_app(db_url), headers=CSRF) as c:
        r = c.post("/api/auth/login", json={"email": "v@example.com", "password": PW})
        assert r.json()["status"] == "mfa_setup_required"


def test_zwei_faktor_nicht_fuer_fachrechte(api, db_url, tenant_id):
    uid = add_user(db_url, tenant_id, "b@example.com", password=PW, name="B")
    assign_role(db_url, tenant_id, uid, "office")
    with TestClient(make_app(db_url), headers=CSRF) as c:
        r = c.post("/api/auth/login", json={"email": "b@example.com", "password": PW})
        assert r.json()["status"] == "ok"
