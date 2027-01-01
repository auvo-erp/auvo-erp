"""Anmeldung, Sitzungen, Einladungen, Benutzerverwaltung und Schutz aller Routen."""

import re

from conftest import (
    ADMIN_EMAIL,
    ADMIN_PASSWORD,
    CSRF,
    add_tenant,
    add_user,
    assign_role,
    login,
    make_app,
)
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from auvo_erp.auth.deps import PUBLIC_ROUTES
from auvo_erp.auth.service import GENERIC_LOGIN_ERROR
from auvo_erp.cli import main as cli

NEW_PASSWORD = "Ein-ganz-neues-Passwort-7"


def sql(db_url: str, statement: str, **params):
    """SQL direkt ausführen (globale Tabellen); liefert Zeilen, falls vorhanden."""
    engine = create_engine(db_url)
    with engine.begin() as conn:
        result = conn.execute(text(statement), params)
        rows = result.all() if result.returns_rows else None
    engine.dispose()
    return rows


# ---------- Schutz ----------


def test_alle_routen_geschuetzt(anon):
    """Jeder Endpunkt aus der OpenAPI-Beschreibung ohne Anmeldung aufrufen: überall 401,
    außer bei den ausdrücklich öffentlichen Routen. Prüft das Verhalten, nicht den Aufbau."""
    unprotected = set()
    for path, operations in anon.app.openapi()["paths"].items():
        url = re.sub(r"\{[^}]+\}", "00000000-0000-0000-0000-000000000000", path)
        for method in operations:
            r = anon.request(method.upper(), url, json={})
            if r.status_code != 401:
                unprotected.add((method.upper(), path))
    assert unprotected == PUBLIC_ROUTES


def test_ohne_anmeldung_401(anon):
    for path in ("/api/parties", "/api/fields", "/api/users", "/api/auth/me", "/api/menu"):
        r = anon.get(path)
        assert r.status_code == 401, path
        assert r.json()["detail"] == "Nicht angemeldet"
    assert anon.get("/api/health").status_code == 200


def test_csrf_kennzeichnung_noetig(db_url, admin_id):
    with TestClient(make_app(db_url)) as c:
        r = c.post("/api/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD})
        assert r.status_code == 403
        assert "CSRF" in r.json()["detail"]


# ---------- Anmeldung ----------


def test_anmelden_me_abmelden(anon, admin_id):
    body = login(anon)
    assert body["status"] == "ok"
    assert body["me"]["user"]["email"] == ADMIN_EMAIL
    assert body["me"]["tenant"]["slug"] == "standard"

    cookie = anon.cookies.get("auvo_session")
    assert cookie and len(cookie) > 30
    assert anon.get("/api/auth/me").status_code == 200
    assert anon.get("/api/parties").status_code == 200

    assert anon.post("/api/auth/logout").status_code == 204
    assert anon.get("/api/auth/me").status_code == 401
    # altes Token ist nach dem Abmelden wertlos
    anon.cookies.set("auvo_session", cookie)
    assert anon.get("/api/auth/me").status_code == 401


def test_falsches_passwort_und_unbekannte_email_gleich(anon, admin_id):
    a = anon.post("/api/auth/login", json={"email": ADMIN_EMAIL, "password": "falsch"})
    b = anon.post("/api/auth/login", json={"email": "gibts@nicht.de", "password": "falsch"})
    assert a.status_code == b.status_code == 401
    assert a.json() == b.json() == {"detail": GENERIC_LOGIN_ERROR}


def test_email_gross_klein_egal(anon, admin_id):
    r = anon.post(
        "/api/auth/login", json={"email": " Admin@Example.COM ", "password": ADMIN_PASSWORD}
    )
    assert r.status_code == 200


def test_sperre_nach_fehlversuchen(anon, admin_id, db_url):
    for _ in range(5):
        anon.post("/api/auth/login", json={"email": ADMIN_EMAIL, "password": "falsch"})
    r = anon.post("/api/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD})
    # gleiche Antwort wie bei falschem Passwort: verrät nicht, dass es das Konto gibt
    assert r.status_code == 401
    assert r.json()["detail"] == GENERIC_LOGIN_ERROR

    assert cli(["user", "unlock", ADMIN_EMAIL]) == 0
    assert (
        anon.post(
            "/api/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD}
        ).status_code
        == 200
    )


def test_sitzung_laeuft_nach_inaktivitaet_ab(anon, admin_id, db_url):
    login(anon)
    sql(db_url, "UPDATE sessions SET last_seen_at = now() - interval '13 hours'")
    r = anon.get("/api/auth/me")
    assert r.status_code == 401
    assert "abgelaufen" in r.json()["detail"]


def test_angemeldet_bleiben(anon, admin_id, db_url):
    r = anon.post(
        "/api/auth/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD, "remember": True},
    )
    assert "Max-Age=1209600" in r.headers["set-cookie"]
    assert "HttpOnly" in r.headers["set-cookie"] and "SameSite=strict" in r.headers["set-cookie"]
    sql(db_url, "UPDATE sessions SET last_seen_at = now() - interval '3 days'")
    assert anon.get("/api/auth/me").status_code == 200
    sql(db_url, "UPDATE sessions SET expires_at = now() - interval '1 minute'")
    assert anon.get("/api/auth/me").status_code == 401


def test_ohne_mandantenzugang_keine_anmeldung(anon, admin_id, db_url):
    sql(db_url, "UPDATE memberships SET is_active = false")
    r = anon.post("/api/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD})
    assert r.status_code == 403


def test_mandant_wechseln(anon, admin_id, db_url):
    b = add_tenant(db_url, "Zweiter", "zweiter")
    sql(
        db_url,
        "INSERT INTO memberships (tenant_id, user_id, accepted_at) VALUES (:t, :u, now())",
        t=b,
        u=admin_id,
    )
    assign_role(db_url, b, admin_id, "admin")

    me = login(anon)["me"]
    assert [t["slug"] for t in me["tenants"]] == ["standard", "zweiter"]
    anon.post("/api/parties", json={"kind": "company", "company_name": "Nur im ersten"})

    r = anon.post("/api/auth/switch-tenant", json={"tenant_id": str(b)})
    assert r.status_code == 200 and r.json()["tenant"]["slug"] == "zweiter"
    assert anon.get("/api/parties").json()["total"] == 0  # Daten des ersten unsichtbar

    # nächste Anmeldung startet im zuletzt benutzten Mandanten
    anon.post("/api/auth/logout")
    assert login(anon)["me"]["tenant"]["slug"] == "zweiter"
    # ausdrücklich gewählter Mandant
    assert login(anon, tenant="standard")["me"]["tenant"]["slug"] == "standard"


def test_mandant_ohne_zugang_verweigert(api, db_url):
    other = sql(
        db_url,
        "INSERT INTO tenants (id, name, slug) VALUES (gen_random_uuid(), 'Fremd', 'fremd') "
        "RETURNING id",
    )[0][0]
    r = api.post("/api/auth/switch-tenant", json={"tenant_id": str(other)})
    assert r.status_code == 403


def test_passwort_aendern_meldet_andere_geraete_ab(db_url, admin_id):
    app = make_app(db_url)
    with TestClient(app, headers=CSRF) as a, TestClient(app, headers=CSRF) as b:
        login(a)
        login(b)
        r = a.post(
            "/api/auth/password",
            json={"current_password": "falsch", "new_password": NEW_PASSWORD},
        )
        assert r.status_code == 422
        r = a.post(
            "/api/auth/password",
            json={"current_password": ADMIN_PASSWORD, "new_password": "kurz"},
        )
        assert r.status_code == 422
        assert r.json()["detail"][0]["loc"] == ["body", "new_password"]
        r = a.post(
            "/api/auth/password",
            json={"current_password": ADMIN_PASSWORD, "new_password": NEW_PASSWORD},
        )
        assert r.status_code == 204
        assert a.get("/api/auth/me").status_code == 200
        assert b.get("/api/auth/me").status_code == 401
        login(b, password=NEW_PASSWORD)


# ---------- Benutzerverwaltung und Einladung ----------


def info(client, token):
    return client.post("/api/auth/activation/info", json={"token": token})


def test_einladen_und_aktivieren(api, db_url):
    r = api.post("/api/users", json={"email": "Neu@Example.com", "display_name": "Neue Person"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["user"]["email"] == "neu@example.com"
    assert body["user"]["activated"] is False
    path = body["link"]["path"]
    assert path.startswith("/aktivieren#") and body["link"]["purpose"] == "activation"
    token = path.split("#", 1)[1]

    with TestClient(make_app(db_url), headers=CSRF) as neu:
        data = info(neu, token).json()
        assert data == {
            "email": "neu@example.com",
            "display_name": "Neue Person",
            "purpose": "activation",
        }
        r = neu.post("/api/auth/activation", json={"token": token, "password": "kurz"})
        assert r.status_code == 422
        r = neu.post("/api/auth/activation", json={"token": token, "password": NEW_PASSWORD})
        assert r.status_code == 200 and r.json()["status"] == "ok"
        assert neu.get("/api/auth/me").json()["user"]["email"] == "neu@example.com"
        # Link nur einmal gültig
        assert info(neu, token).status_code == 404

    users = {u["email"]: u for u in api.get("/api/users").json()}
    assert users["neu@example.com"]["activated"] is True


def test_neuer_link_ersetzt_alten(api, db_url):
    uid = api.post("/api/users", json={"email": "x@example.com", "display_name": "X"}).json()
    old = uid["link"]["path"].split("#", 1)[1]
    new = api.post(f"/api/users/{uid['user']['id']}/link").json()
    assert info(api, old).status_code == 404
    assert info(api, new["path"].split("#", 1)[1]).status_code == 200


def test_passwort_link_fuer_aktivierte_benutzer(api, db_url, tenant_id):
    uid = add_user(db_url, tenant_id, "b@example.com", name="B")
    link = api.post(f"/api/users/{uid}/link").json()
    assert link["purpose"] == "password_reset"


def test_abgelaufener_link(api, db_url):
    r = api.post("/api/users", json={"email": "y@example.com", "display_name": "Y"}).json()
    sql(db_url, "UPDATE user_tokens SET expires_at = now() - interval '1 second'")
    token = r["link"]["path"].split("#", 1)[1]
    assert info(api, token).status_code == 404


def test_vorhandenes_konto_bekommt_nur_zugang(api, db_url):
    other = sql(
        db_url,
        "INSERT INTO tenants (id, name, slug) VALUES (gen_random_uuid(), 'Fremd', 'fremd') "
        "RETURNING id",
    )[0][0]
    add_user(db_url, str(other), "extern@example.com", name="Extern")
    r = api.post("/api/users", json={"email": "extern@example.com", "display_name": "Egal"})
    assert r.status_code == 201
    assert r.json()["link"] is None  # hat schon ein Passwort
    assert r.json()["user"]["display_name"] == "Extern"
    r = api.post("/api/users", json={"email": "extern@example.com", "display_name": "Egal"})
    assert r.status_code == 409


def test_benutzer_anderer_mandanten_unsichtbar(api, db_url):
    other = sql(
        db_url,
        "INSERT INTO tenants (id, name, slug) VALUES (gen_random_uuid(), 'Fremd', 'fremd') "
        "RETURNING id",
    )[0][0]
    fremd = add_user(db_url, str(other), "fremd@example.com")
    assert [u["email"] for u in api.get("/api/users").json()] == [ADMIN_EMAIL]
    assert api.get(f"/api/users/{fremd}").status_code == 404
    assert api.patch(f"/api/users/{fremd}", json={"active": False}).status_code == 404


def test_sperren_beendet_sitzungen(api, db_url, tenant_id):
    uid = add_user(db_url, tenant_id, "c@example.com", name="C")
    with TestClient(make_app(db_url), headers=CSRF) as c:
        login(c, "c@example.com")
        r = api.patch(f"/api/users/{uid}", json={"active": False})
        assert r.status_code == 200 and r.json()["active"] is False
        assert c.get("/api/auth/me").status_code == 401
        r = c.post("/api/auth/login", json={"email": "c@example.com", "password": ADMIN_PASSWORD})
        assert r.status_code == 403


def test_nicht_selbst_sperren(api, admin_id):
    r = api.patch(f"/api/users/{admin_id}", json={"active": False})
    assert r.status_code == 422


def test_email_aendern_eindeutig(api, db_url, tenant_id):
    uid = add_user(db_url, tenant_id, "d@example.com")
    r = api.patch(f"/api/users/{uid}", json={"email": ADMIN_EMAIL})
    assert r.status_code == 409
    r = api.patch(f"/api/users/{uid}", json={"email": "D2@example.com", "display_name": "D"})
    assert r.json()["email"] == "d2@example.com"


def test_sitzungen_eines_benutzers_beenden(api, db_url, tenant_id):
    uid = add_user(db_url, tenant_id, "e@example.com")
    with TestClient(make_app(db_url), headers=CSRF) as e:
        login(e, "e@example.com")
        assert api.post(f"/api/users/{uid}/revoke-sessions").status_code == 204
        assert e.get("/api/auth/me").status_code == 401


# ---------- Kommandozeile ----------


def test_cli_create_admin(db_url, tenant_id, monkeypatch, capsys):
    import io

    monkeypatch.setattr("sys.stdin", io.StringIO("kurz\n"))
    assert cli(["user", "create-admin", "chef@example.com", "Chef", "--password-stdin"]) == 1
    monkeypatch.setattr("sys.stdin", io.StringIO(f"{NEW_PASSWORD}\n"))
    assert cli(["user", "create-admin", "chef@example.com", "Chef", "--password-stdin"]) == 0

    with TestClient(make_app(db_url), headers=CSRF) as c:
        # Administrator: Zwei-Faktor muss bei der ersten Anmeldung eingerichtet werden
        r = c.post("/api/auth/login", json={"email": "chef@example.com", "password": NEW_PASSWORD})
        assert r.json()["status"] == "mfa_setup_required"

    assert cli(["user", "create-admin", "x@example.com", "X", "--tenant", "gibtsnicht"]) == 1
    capsys.readouterr()
    assert cli(["user", "list"]) == 0
    assert "chef@example.com" in capsys.readouterr().out


# ---------- Eigenes Passwort und offene Links ----------


def test_eigenes_passwort_nicht_durchprobierbar(api):
    url = "/api/auth/password"
    for _ in range(5):
        r = api.post(url, json={"current_password": "falsch", "new_password": NEW_PASSWORD})
        assert r.status_code == 422 and "falsch" in r.text
    r = api.post(url, json={"current_password": ADMIN_PASSWORD, "new_password": NEW_PASSWORD})
    assert r.status_code == 422 and "Zu viele" in r.text


def _reset_token(api, user_id) -> str:
    return api.post(f"/api/users/{user_id}/link").json()["path"].split("#")[1]


def test_neues_passwort_macht_links_ungueltig(api, anon, admin_id):
    token = _reset_token(api, admin_id)
    assert anon.post("/api/auth/activation/info", json={"token": token}).status_code == 200
    r = api.post(
        "/api/auth/password",
        json={"current_password": ADMIN_PASSWORD, "new_password": NEW_PASSWORD},
    )
    assert r.status_code == 204
    assert anon.post("/api/auth/activation/info", json={"token": token}).status_code == 404


def test_neue_mailadresse_macht_links_ungueltig(api, anon, db_url, tenant_id):
    uid = add_user(db_url, tenant_id, "alt@example.com", password=NEW_PASSWORD)
    token = _reset_token(api, uid)
    # nur der Name: Link bleibt
    assert api.patch(f"/api/users/{uid}", json={"display_name": "Neu"}).status_code == 200
    assert anon.post("/api/auth/activation/info", json={"token": token}).status_code == 200
    assert api.patch(f"/api/users/{uid}", json={"email": "neu@example.com"}).status_code == 200
    assert anon.post("/api/auth/activation/info", json={"token": token}).status_code == 404
