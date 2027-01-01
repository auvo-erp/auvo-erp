"""Zwei-Faktor (TOTP): Pflicht für Admins, Anmeldung mit Code, Wiederherstellung, Sitzungen."""

import pyotp
import pytest
from conftest import (
    ADMIN_EMAIL,
    ADMIN_PASSWORD,
    CSRF,
    TOTP_SECRET,
    add_user,
    assign_role,
    login,
    make_app,
)
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

PW = "Ein-Testpasswort-fuer-Zwei-Faktor"


class Clock:
    """Steuerbare Uhr: jeder Code bekommt einen eigenen Zeitschritt."""

    def __init__(self) -> None:
        self.t = 1_900_000_000.0

    def time(self) -> float:
        return self.t

    def code(self, secret: str = TOTP_SECRET) -> str:
        self.t += 30
        return pyotp.TOTP(secret).at(self.t)


@pytest.fixture
def clock(monkeypatch) -> Clock:
    c = Clock()
    monkeypatch.setattr("auvo_erp.auth.mfa.time", c)
    return c


@pytest.fixture
def client(db_url, tenant_id):
    with TestClient(make_app(db_url), headers=CSRF) as c:
        yield c


def password_login(c: TestClient, email: str = ADMIN_EMAIL, password: str = ADMIN_PASSWORD):
    r = c.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()


# ---------- Anmeldung mit Code ----------


def test_admin_braucht_code(client, admin_id, clock):
    r = password_login(client)
    assert r == {"status": "mfa_required", "me": None}
    # vor dem Code: nur me und die Zwei-Faktor-Routen
    assert client.get("/api/parties").status_code == 401
    assert client.get("/api/parties").json()["detail"] == "Zwei-Faktor-Anmeldung erforderlich"
    me = client.get("/api/auth/me").json()
    assert me["mfa"]["state"] == "pending" and me["permissions"] == []
    assert client.post("/api/auth/mfa/setup").status_code == 401

    r = client.post("/api/auth/mfa/verify", json={"code": "000000"})
    assert r.status_code == 422 and r.json()["detail"][0]["loc"] == ["body", "code"]
    r = client.post("/api/auth/mfa/verify", json={"code": clock.code()})
    assert r.status_code == 200
    assert r.json()["mfa"] == {
        "state": "ok",
        "enabled": True,
        "required": True,
        "recovery_codes_left": 0,
    }
    assert client.get("/api/parties").status_code == 200


def test_code_nur_einmal_gueltig(client, admin_id, clock):
    code = clock.code()
    password_login(client)
    assert client.post("/api/auth/mfa/verify", json={"code": code}).status_code == 200
    client.post("/api/auth/logout")
    password_login(client)
    r = client.post("/api/auth/mfa/verify", json={"code": code})
    assert r.status_code == 422  # Wiederholung abgewiesen


def test_zu_viele_falsche_codes(client, admin_id, clock):
    password_login(client)
    for _ in range(4):
        assert client.post("/api/auth/mfa/verify", json={"code": "123456"}).status_code == 422
    r = client.post("/api/auth/mfa/verify", json={"code": "123456"})
    assert r.status_code == 401 and "neu anmelden" in r.json()["detail"]
    # Sitzung ist beendet, auch ein richtiger Code hilft nicht mehr
    assert client.post("/api/auth/mfa/verify", json={"code": clock.code()}).status_code == 401


def test_ohne_zwei_faktor_direkt_angemeldet(client, db_url, tenant_id):
    uid = add_user(db_url, tenant_id, "buero@example.com", password=PW)
    assign_role(db_url, tenant_id, uid, "office")
    r = password_login(client, "buero@example.com", PW)
    assert r["status"] == "ok"
    assert r["me"]["mfa"] == {
        "state": "ok",
        "enabled": False,
        "required": False,
        "recovery_codes_left": 0,
    }


# ---------- Einrichtung ----------


def test_admin_muss_einrichten(client, db_url, tenant_id, clock):
    uid = add_user(db_url, tenant_id, "neu@example.com", password=PW)
    assign_role(db_url, tenant_id, uid, "admin")
    r = password_login(client, "neu@example.com", PW)
    assert r["status"] == "mfa_setup_required" and r["me"]["mfa"]["state"] == "setup"
    assert client.get("/api/users").status_code == 401

    setup = client.post("/api/auth/mfa/setup").json()
    assert setup["uri"].startswith("otpauth://totp/AuVo%20ERP:neu%40example.com?secret=")
    assert setup["qr_svg"].lstrip().startswith("<?xml") or "<svg" in setup["qr_svg"]
    # Geheimnis liegt nur verschlüsselt in der Datenbank
    engine = create_engine(db_url)
    with engine.begin() as conn:
        stored = conn.execute(
            text("SELECT secret_encrypted FROM user_mfa WHERE user_id = :u"), {"u": uid}
        ).scalar_one()
    engine.dispose()
    assert setup["secret"] not in stored

    assert client.post("/api/auth/mfa/confirm", json={"code": "000000"}).status_code == 422
    r = client.post("/api/auth/mfa/confirm", json={"code": clock.code(setup["secret"])})
    assert r.status_code == 200
    codes = r.json()["codes"]
    assert len(codes) == 10 and len(set(codes)) == 10
    assert client.get("/api/users").status_code == 200
    me = client.get("/api/auth/me").json()["mfa"]
    assert me["state"] == "ok" and me["recovery_codes_left"] == 10
    # zweite Einrichtung nicht möglich
    assert client.post("/api/auth/mfa/setup").status_code == 409


def test_einrichtung_meldet_andere_geraete_ab(db_url, tenant_id, clock):
    add_user(db_url, tenant_id, "user@example.com", password=PW)
    with (
        TestClient(make_app(db_url), headers=CSRF) as a,
        TestClient(make_app(db_url), headers=CSRF) as b,
    ):
        password_login(a, "user@example.com", PW)
        password_login(b, "user@example.com", PW)
        secret = a.post("/api/auth/mfa/setup").json()["secret"]
        a.post("/api/auth/mfa/confirm", json={"code": clock.code(secret)})
        assert a.get("/api/auth/me").status_code == 200
        assert b.get("/api/auth/me").status_code == 401


def test_ohne_schluessel_nicht_verfuegbar(db_url, tenant_id):
    add_user(db_url, tenant_id, "user@example.com", password=PW)
    with TestClient(make_app(db_url, secret_key=None), headers=CSRF) as c:
        password_login(c, "user@example.com", PW)
        r = c.post("/api/auth/mfa/setup")
        assert r.status_code == 503 and "AUVO_SECRET_KEY" in r.json()["detail"]


# ---------- Wiederherstellungscodes ----------


def _setup_user(c: TestClient, clock: Clock, email: str) -> tuple[str, list[str]]:
    password_login(c, email, PW)
    secret = c.post("/api/auth/mfa/setup").json()["secret"]
    codes = c.post("/api/auth/mfa/confirm", json={"code": clock.code(secret)}).json()["codes"]
    c.post("/api/auth/logout")
    return secret, codes


def test_wiederherstellungscode_einmal(client, db_url, tenant_id, clock):
    add_user(db_url, tenant_id, "user@example.com", password=PW)
    _, codes = _setup_user(client, clock, "user@example.com")

    assert password_login(client, "user@example.com", PW)["status"] == "mfa_required"
    # Groß-/Kleinschreibung und Bindestrich egal
    r = client.post("/api/auth/mfa/verify", json={"code": codes[0].upper().replace("-", " ")})
    assert r.status_code == 200 and r.json()["mfa"]["recovery_codes_left"] == 9
    client.post("/api/auth/logout")
    password_login(client, "user@example.com", PW)
    assert client.post("/api/auth/mfa/verify", json={"code": codes[0]}).status_code == 422


def test_neue_wiederherstellungscodes(client, db_url, tenant_id, clock):
    add_user(db_url, tenant_id, "user@example.com", password=PW)
    secret, old = _setup_user(client, clock, "user@example.com")
    password_login(client, "user@example.com", PW)
    client.post("/api/auth/mfa/verify", json={"code": clock.code(secret)})

    assert client.post("/api/auth/mfa/recovery-codes", json={"code": "000000"}).status_code == 422
    r = client.post("/api/auth/mfa/recovery-codes", json={"code": clock.code(secret)})
    new = r.json()["codes"]
    assert r.status_code == 200 and not set(new) & set(old)
    client.post("/api/auth/logout")
    password_login(client, "user@example.com", PW)
    assert client.post("/api/auth/mfa/verify", json={"code": old[1]}).status_code == 422
    assert client.post("/api/auth/mfa/verify", json={"code": new[1]}).status_code == 200


# ---------- Ausschalten und Zurücksetzen ----------


def test_ausschalten_nur_ohne_pflicht(client, db_url, tenant_id, clock, admin_id):
    add_user(db_url, tenant_id, "user@example.com", password=PW)
    secret, _ = _setup_user(client, clock, "user@example.com")
    password_login(client, "user@example.com", PW)
    client.post("/api/auth/mfa/verify", json={"code": clock.code(secret)})
    r = client.post("/api/auth/mfa/disable", json={"password": "falsch"})
    assert r.status_code == 422
    assert client.post("/api/auth/mfa/disable", json={"password": PW}).status_code == 204
    assert client.get("/api/auth/me").json()["mfa"]["enabled"] is False
    client.post("/api/auth/logout")

    login(client)  # Admin
    r = client.post("/api/auth/mfa/disable", json={"password": ADMIN_PASSWORD})
    assert r.status_code == 422 and "Pflicht" in r.json()["detail"]


def test_admin_setzt_zwei_faktor_zurueck(api, db_url, tenant_id, admin_id, clock):
    uid = add_user(db_url, tenant_id, "user@example.com", password=PW)
    with TestClient(make_app(db_url), headers=CSRF) as user:
        _setup_user(user, clock, "user@example.com")
        password_login(user, "user@example.com", PW)
        listed = {u["email"]: u for u in api.get("/api/users").json()}
        assert listed["user@example.com"]["mfa_enabled"] is True

        assert api.post(f"/api/users/{uid}/reset-mfa").status_code == 204
        assert user.get("/api/auth/me").status_code == 401  # Sitzung beendet
        assert password_login(user, "user@example.com", PW)["status"] == "ok"
    assert api.post(f"/api/users/{admin_id}/reset-mfa").status_code == 422


def test_cli_reset_mfa(db_url, admin_id):
    from auvo_erp.cli import main as cli

    assert cli(["user", "reset-mfa", ADMIN_EMAIL]) == 0
    with TestClient(make_app(db_url), headers=CSRF) as c:
        assert password_login(c)["status"] == "mfa_setup_required"


# ---------- Sitzungen ----------


def test_eigene_sitzungen(db_url, api):
    with TestClient(make_app(db_url), headers=CSRF) as other:
        login(other)
        sessions = api.get("/api/auth/sessions").json()
        assert len(sessions) == 2
        current = next(s for s in sessions if s["current"])
        foreign = next(s for s in sessions if not s["current"])
        r = api.delete(f"/api/auth/sessions/{current['id']}")
        assert r.status_code == 422
        assert api.delete(f"/api/auth/sessions/{foreign['id']}").status_code == 204
        assert other.get("/api/auth/me").status_code == 401
        assert len(api.get("/api/auth/sessions").json()) == 1


def test_fremde_sitzung_nicht_beendbar(db_url, tenant_id, api):
    add_user(db_url, tenant_id, "user@example.com", password=PW)
    with TestClient(make_app(db_url), headers=CSRF) as user:
        password_login(user, "user@example.com", PW)
        sid = user.get("/api/auth/sessions")
        assert sid.status_code == 200
        r = api.delete(f"/api/auth/sessions/{sid.json()[0]['id']}")
        assert r.status_code == 404


# ---------- Durchprobieren ----------


def _wrong(c: TestClient, n: int) -> list[int]:
    return [c.post("/api/auth/mfa/verify", json={"code": "123456"}).status_code for _ in range(n)]


def _expire_lock(db_url: str) -> None:
    engine = create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(text("UPDATE user_mfa SET locked_until = now() - interval '1 second'"))
    engine.dispose()


def _lock_seconds(db_url: str) -> float:
    engine = create_engine(db_url)
    with engine.begin() as conn:
        value = conn.execute(
            text("SELECT extract(epoch FROM max(locked_until) - now()) FROM user_mfa")
        ).scalar_one()
    engine.dispose()
    return float(value)


def test_sperre_gilt_ueber_anmeldungen_hinweg(client, db_url, admin_id, clock):
    """Neue Anmeldungen mit bekanntem Passwort geben keine neuen Versuche."""
    password_login(client)
    assert _wrong(client, 3) == [422] * 3
    password_login(client)
    assert _wrong(client, 2) == [422, 401]
    password_login(client)
    r = client.post("/api/auth/mfa/verify", json={"code": clock.code()})
    assert r.status_code == 422 and "1 Minute " in r.text  # auch der richtige Code nicht
    assert client.get("/api/parties").status_code == 401

    # nach der Sperre sperrt jeder weitere falsche Code sofort und länger
    _expire_lock(db_url)
    assert _wrong(client, 1) == [401]
    assert 60 < _lock_seconds(db_url) <= 120
    for _ in range(8):
        _expire_lock(db_url)
        password_login(client)
        assert _wrong(client, 1) == [401]
    assert 3500 < _lock_seconds(db_url) <= 3600

    _expire_lock(db_url)
    password_login(client)
    assert client.post("/api/auth/mfa/verify", json={"code": clock.code()}).status_code == 200
    client.post("/api/auth/logout")
    password_login(client)
    assert _wrong(client, 4) == [422] * 4  # wieder von vorn gezählt


def test_falsche_codes_zaehlen_je_ip(client, db_url, admin_id, clock):
    for _ in range(4):
        password_login(client)
        _wrong(client, 5)
        _expire_lock(db_url)
    for _ in range(20):
        if (
            client.post(
                "/api/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD}
            ).status_code
            == 429
        ):
            break
        _wrong(client, 1)
        _expire_lock(db_url)
    else:
        pytest.fail("IP wurde nie gesperrt")


def test_neue_wiederherstellungscodes_nicht_durchprobierbar(api, clock):
    for _ in range(5):
        r = api.post("/api/auth/mfa/recovery-codes", json={"code": "123456"})
        assert r.status_code == 422 and "falsch" in r.text
    r = api.post("/api/auth/mfa/recovery-codes", json={"code": clock.code()})
    assert r.status_code == 422 and "Zu viele" in r.text
