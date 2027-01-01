"""Befunde der Sicherheitsprüfung (Dez. 2026): A3, A5, A7."""

from datetime import datetime, timedelta

import psycopg
import pytest
from conftest import ADMIN_EMAIL, add_tenant, add_user
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from auvo_erp.auth import service as auth_service
from auvo_erp.auth.throttle import Throttle

# Tabellen mit `tenant_id` ohne RLS, bewusst: nur über GlobalSession und immer ausdrücklich auf
# den Mandanten eingeschränkt (siehe docs/entwicklung.md, „Architekturregeln“)
GLOBAL_TABLES = {"memberships", "sessions"}


def test_rls_waechter(db_url):
    """Jede Tabelle mit Mandantenbezug hat RLS mit FORCE und die Policy tenant_isolation."""
    engine = create_engine(db_url)
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity, "
                "EXISTS (SELECT 1 FROM pg_policy p WHERE p.polrelid = c.oid "
                "        AND p.polname = 'tenant_isolation') "
                "FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace AND n.nspname = 'public' "
                "JOIN pg_attribute a ON a.attrelid = c.oid AND a.attname = 'tenant_id' "
                "     AND NOT a.attisdropped "
                "WHERE c.relkind IN ('r', 'p')"
            )
        ).all()
    engine.dispose()
    tables = {r[0] for r in rows}
    assert {"parties", "mail_outbox", "files"} <= tables
    missing = [r[0] for r in rows if r[0] not in GLOBAL_TABLES and not (r[1] and r[2] and r[3])]
    assert missing == [], f"Ohne RLS (enable_rls aus auvo_erp.migration_utils): {missing}"


# ---------- A3: Drossel ----------


def test_drossel_begrenzt_speicher():
    t = Throttle(limit=2, window_seconds=60, max_keys=100)
    for i in range(1000):
        t.hit(f"10.0.{i // 256}.{i % 256}")
    assert len(t) == 100
    t.hit("1.2.3.4")
    assert not t.blocked("1.2.3.4")
    t.hit("1.2.3.4")
    assert t.blocked("1.2.3.4")
    assert not t.blocked("9.9.9.9") and len(t) == 100  # Abfragen legen nichts an


def test_drossel_zeitfenster(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr("auvo_erp.auth.throttle.time.monotonic", lambda: clock[0])
    t = Throttle(limit=1, window_seconds=60)
    t.hit("a")
    assert t.blocked("a")
    clock[0] += 61
    assert not t.blocked("a") and len(t) == 0


def test_forwarded_header_wird_ignoriert(anon):
    """Ohne Proxy-Vertrauen zählt die echte Gegenstelle, nicht X-Forwarded-For."""
    for i in range(auth_service.IP_MAX_FAILURES):
        anon.post(
            "/api/auth/login",
            json={"email": "x@example.com", "password": "falsch"},
            headers={"X-Forwarded-For": f"10.9.8.{i}"},
        )
    r = anon.post("/api/auth/login", json={"email": "x@example.com", "password": "falsch"})
    assert r.status_code == 429


# ---------- A5: kurze Passwort-Links, Token nicht im Pfad ----------


def _valid_minutes(link: dict) -> float:
    expires = datetime.fromisoformat(link["expires_at"])
    return (expires - datetime.now(expires.tzinfo)) / timedelta(minutes=1)


def test_passwort_link_60_minuten(api, db_url, tenant_id):
    invite = api.post("/api/users", json={"email": "neu@example.com", "display_name": "Neu"})
    assert 7 * 24 * 60 - 2 < _valid_minutes(invite.json()["link"]) <= 7 * 24 * 60
    uid = add_user(db_url, tenant_id, "b@example.com", name="B")
    link = api.post(f"/api/users/{uid}/link").json()
    assert link["purpose"] == "password_reset"
    assert 58 < _valid_minutes(link) <= 60
    assert link["path"].startswith("/aktivieren#")


def test_token_nicht_im_pfad(api, anon):
    link = api.post("/api/users", json={"email": "neu@example.com", "display_name": "Neu"}).json()
    token = link["link"]["path"].split("#", 1)[1]
    assert anon.get(f"/api/auth/activation/{token}").status_code in (404, 405)
    r = anon.post("/api/auth/activation/info", json={"token": token})
    assert r.status_code == 200 and r.json()["email"] == "neu@example.com"


def test_sicherheitsheader(anon):
    r = anon.get("/api/health")
    assert r.headers["referrer-policy"] == "no-referrer"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"


# ---------- A7 ----------


def test_gesperrtes_konto_wie_unbekannt(anon, admin_id, api):
    for _ in range(5):
        anon.post("/api/auth/login", json={"email": ADMIN_EMAIL, "password": "falsch"})
    locked = anon.post("/api/auth/login", json={"email": ADMIN_EMAIL, "password": "falsch"})
    unknown = anon.post("/api/auth/login", json={"email": "wer@example.com", "password": "x"})
    assert locked.status_code == unknown.status_code == 401
    assert locked.json() == unknown.json()
    # im Protokoll trotzdem als Sperre erkennbar
    log = api.get("/api/audit", params={"action": "login.locked"}).json()["items"]
    assert log


def test_feldlaenge_gedeckelt(api):
    base = {"entity": "party", "key": "notiz", "label": "Notiz", "field_type": "textarea"}
    r = api.post("/api/fields", json={**base, "config": {"max_length": 10_001}})
    assert r.status_code == 422
    r = api.post("/api/fields", json={**base, "config": {"max_length": 10_000}})
    assert r.status_code == 201, r.text


# ---------- A4: Laufzeit-Rolle ohne Eigentümerschaft ----------


def test_app_rolle_rechte(db_url, tenant_id):
    """Als auvo_app (SET ROLE, Rolle aus deploy/setup-db-roles.sh) lassen sich RLS, Trigger
    und Audit-Log nicht verändern; RLS gilt auch ohne FORCE."""
    other = add_tenant(db_url, "Fremd", "fremd")
    engine = create_engine(db_url)
    with engine.connect() as conn:
        allowed = conn.execute(
            text(
                "SELECT CASE WHEN EXISTS (SELECT FROM pg_roles WHERE rolname = 'auvo_app') "
                "THEN pg_has_role('auvo_app', 'SET') ELSE false END"
            )
        ).scalar()
        if not allowed:
            pytest.skip("Rolle auvo_app fehlt oder SET ROLE nicht erlaubt")
        conn.execute(text("SET ROLE auvo_app"))

        def denied(sql: str, **params) -> bool:
            conn.execute(text("SAVEPOINT s"))
            try:
                conn.execute(text(sql), params)
            except DBAPIError as exc:
                conn.execute(text("ROLLBACK TO SAVEPOINT s"))
                return isinstance(exc.orig, psycopg.errors.InsufficientPrivilege)
            conn.execute(text("RELEASE SAVEPOINT s"))
            return False

        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})
        assert conn.execute(text("SELECT count(*) FROM parties")).scalar_one() == 0
        assert not denied(
            "INSERT INTO audit_log (id, tenant_id, category, action, summary) "
            "VALUES (gen_random_uuid(), :t, 'data', 'test', 'Test')",
            t=tenant_id,
        )
        # Audit-Log nur in den gebundenen Mandanten (0013), ohne Bindung frei (Anmeldung)
        insert = (
            "INSERT INTO audit_log (id, tenant_id, category, action, summary) "
            "VALUES (gen_random_uuid(), :t, 'login', 'test', 'Test')"
        )
        assert denied(insert, t=other)
        assert denied(insert, t=None)
        conn.execute(text("SELECT set_config('app.tenant_id', '', true)"))
        assert not denied(insert, t=other)
        assert not denied(insert, t=None)
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})
        assert denied("ALTER TABLE parties DISABLE ROW LEVEL SECURITY")
        assert denied("ALTER TABLE parties NO FORCE ROW LEVEL SECURITY")
        assert denied("DROP TRIGGER audit_log_append_only ON audit_log")
        assert denied("UPDATE audit_log SET summary = 'x'")
        conn.execute(text("SELECT set_config('auvo.audit_purge', 'on', true)"))
        assert denied("DELETE FROM audit_log")
        assert denied("TRUNCATE audit_log")
        assert denied("UPDATE alembic_version SET version_num = 'x'")
        # anderer Mandant sieht den Eintrag nicht, auch nicht mit audit_purge (nur Eigentümerin)
        conn.execute(text("SELECT set_config('app.tenant_id', gen_random_uuid()::text, true)"))
        assert conn.execute(text("SELECT count(*) FROM audit_log")).scalar_one() == 0
        conn.rollback()
    engine.dispose()
