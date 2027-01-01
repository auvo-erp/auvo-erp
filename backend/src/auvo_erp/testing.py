"""pytest-Plugin für Kern und Module: echte Testdatenbank, Mandant, Benutzer, angemeldete Clients.

Einbinden in `tests/conftest.py` eines Modul-Repositorys:

    pytest_plugins = ["auvo_erp.testing"]

    @pytest.fixture
    def module_candidates():
        return [("rechnungen", lambda: RechnungenModul)]  # Module, die `api` und `anon` laden

Datenbanktests laufen gegen eine echte PostgreSQL-Datenbank, die dafür geleert wird:
AUVO_TEST_DATABASE_URL aus der Umgebung oder aus ~/.auvo-test-db.env (Rolle auvo_test, legt
deploy/setup-db-roles.sh an). Ohne beides werden diese Tests übersprungen. NIE die
Entwicklungsdatenbank angeben. Migriert werden Kern und alle installierten Module.

Fixtures: `db_url`, `tenant_id`, `admin_id`, `api` (Administrator angemeldet), `anon`,
`module_candidates`. Hilfen: `add_tenant`, `add_user`, `assign_role`, `enable_mfa`, `login`,
`make_app`, `settings_for`.
"""

import functools
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, make_url, text

from .auth.service import reset_ip_failures
from .config import Settings, get_settings
from .main import create_app
from .migrations import upgrade

__all__ = [
    "ADMIN_EMAIL",
    "ADMIN_PASSWORD",
    "CSRF",
    "SECRET_KEY",
    "TEST_DB",
    "TOTP_SECRET",
    "MaskedUrl",
    "activate_modules",
    "add_tenant",
    "add_user",
    "assign_role",
    "enable_mfa",
    "login",
    "make_app",
    "reset_tenants",
    "settings_for",
]


class MaskedUrl(str):
    """Datenbank-URL, die in Fehlerausgaben von pytest das Passwort verbirgt."""

    def __repr__(self) -> str:
        return repr(make_url(str(self)).render_as_string(hide_password=True))


def _test_db_url() -> str | None:
    if url := os.environ.get("AUVO_TEST_DATABASE_URL"):
        return url
    env = Path.home() / ".auvo-test-db.env"
    if env.is_file():
        for line in env.read_text().splitlines():
            if line.startswith("AUVO_TEST_DATABASE_URL="):
                return line.split("=", 1)[1].strip()
    return None


_test_db = _test_db_url()
TEST_DB = MaskedUrl(_test_db) if _test_db else None
if TEST_DB:
    # Beide Verbindungen auf die Testdatenbank, sonst kämen Eigentümer-Zugriffe (Migrationen,
    # Aufräumen) aus ~/.auvo-db.env und träfen die Entwicklungsdatenbank.
    os.environ["AUVO_DATABASE_URL"] = TEST_DB
    os.environ["AUVO_MIGRATION_DATABASE_URL"] = TEST_DB


@pytest.fixture(scope="session")
def db_url():
    if not TEST_DB:
        pytest.skip("AUVO_TEST_DATABASE_URL nicht gesetzt – Datenbanktests übersprungen")
    engine = create_engine(TEST_DB)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    engine.dispose()

    # Migrationen genau so ausführen wie im Betrieb
    get_settings.cache_clear()
    if get_settings().owner_database_url != TEST_DB:
        pytest.exit("Migrationen zeigen nicht auf die Testdatenbank – Abbruch", returncode=3)
    upgrade()  # Kern und installierte Module, wie `auvo-erp migrate`
    yield TEST_DB
    get_settings.cache_clear()


ADMIN_EMAIL = "admin@example.com"
ADMIN_PASSWORD = "Sehr-geheimes-Testpasswort-1"
CSRF = {"X-Requested-With": "AuvoERP"}
SECRET_KEY = "nur-fuer-tests-" + "x" * 40
# Fester TOTP-Schlüssel der Test-Admins (Base32)
TOTP_SECRET = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"


def settings_for(db_url: str, **overrides) -> Settings:
    values = {
        "database_url": db_url,
        "migration_database_url": db_url,
        "cookie_secure": False,
        "secret_key": SECRET_KEY,
    }
    return Settings(**(values | overrides))


def reset_tenants(db_url: str) -> str:
    """Alle Mandanten samt Daten und Benutzern leeren, Test-Mandanten anlegen. Liefert dessen ID."""
    engine = create_engine(db_url)
    with engine.begin() as conn:
        # TRUNCATE unterliegt keiner Row-Level Security; CASCADE leert alle abhängigen Tabellen
        conn.execute(text("TRUNCATE tenants, users CASCADE"))
    engine.dispose()
    reset_ip_failures()
    _TEST_MODULES.clear()
    return add_tenant(db_url, "Test-Mandant", "standard")


# Module der zuletzt erzeugten Test-App: in allen Test-Mandanten aktiv (auch in später mit
# `add_tenant` angelegten), damit Modultests ihre Routen ohne weiteres aufrufen können
_TEST_MODULES: set[str] = set()


def activate_modules(db_url: str, module_ids, tenant_id: str | None = None) -> None:
    """Module in einem Mandanten (Standard: allen) aktivieren, wie System → Module."""
    engine = create_engine(db_url)
    with engine.begin() as conn:
        tenants = (
            [tenant_id] if tenant_id else conn.execute(text("SELECT id FROM tenants")).scalars()
        )
        for t in list(tenants):
            conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(t)})
            for module_id in module_ids:
                conn.execute(
                    text(
                        "INSERT INTO tenant_modules (module_id, active) VALUES (:m, true) "
                        "ON CONFLICT (tenant_id, module_id) DO UPDATE SET active = true"
                    ),
                    {"m": module_id},
                )
    engine.dispose()


def add_tenant(db_url: str, name: str, slug: str) -> str:
    """Mandanten wie `create_tenant` anlegen: Nummernkreis und Systemrollen."""
    engine = create_engine(db_url)
    with engine.begin() as conn:
        tenant_id = conn.execute(
            text(
                "INSERT INTO tenants (id, name, slug) "
                "VALUES (gen_random_uuid(), :n, :s) RETURNING id"
            ),
            {"n": name, "s": slug},
        ).scalar_one()
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)})
        conn.execute(text("INSERT INTO number_ranges (key, next_value) VALUES ('party', 10001)"))
        _system_roles(conn)
    engine.dispose()
    if _TEST_MODULES:
        activate_modules(db_url, _TEST_MODULES, str(tenant_id))
    return str(tenant_id)


def _system_roles(conn) -> None:
    """Systemrollen im gerade gesetzten Mandanten anlegen (wie create_system_roles)."""
    from .access.service import SYSTEM_ROLES

    for key, (name, description, permissions) in SYSTEM_ROLES.items():
        role_id = conn.execute(
            text(
                "INSERT INTO roles (id, key, name, description, is_system) "
                "VALUES (gen_random_uuid(), :k, :n, :d, true) RETURNING id"
            ),
            {"k": key, "n": name, "d": description},
        ).scalar_one()
        for p in permissions:
            conn.execute(
                text("INSERT INTO role_permissions (role_id, permission) VALUES (:r, :p)"),
                {"r": role_id, "p": p},
            )


def assign_role(db_url: str, tenant_id: str, user_id: str, role_key: str) -> None:
    """Systemrolle (Schlüssel) direkt in der Datenbank zuweisen."""
    engine = create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})
        conn.execute(
            text(
                "INSERT INTO role_assignments (id, role_id, user_id) "
                "SELECT gen_random_uuid(), id, :u FROM roles WHERE key = :k"
            ),
            {"u": user_id, "k": role_key},
        )
    engine.dispose()


@functools.cache
def _hash(password: str) -> str:
    """Argon2 ist absichtlich langsam: je Passwort nur einmal hashen."""
    from .auth.passwords import hash_password

    return hash_password(password)


def add_user(
    db_url: str,
    tenant_id: str,
    email: str,
    password: str | None = ADMIN_PASSWORD,
    name: str = "Test",
    admin: bool = False,
) -> str:
    """Benutzer mit Zugang zum Mandanten anlegen (direkt in der Datenbank)."""
    engine = create_engine(db_url)
    with engine.begin() as conn:
        user_id = conn.execute(
            text(
                "INSERT INTO users (id, email, display_name, password_hash) "
                "VALUES (gen_random_uuid(), :e, :n, :h) RETURNING id"
            ),
            {"e": email, "n": name, "h": _hash(password) if password else None},
        ).scalar_one()
        conn.execute(
            text(
                "INSERT INTO memberships (tenant_id, user_id, accepted_at) VALUES (:t, :u, now())"
            ),
            {"t": tenant_id, "u": user_id},
        )
    engine.dispose()
    if admin:
        assign_role(db_url, tenant_id, str(user_id), "admin")
        enable_mfa(db_url, str(user_id))
    return str(user_id)


def enable_mfa(db_url: str, user_id: str, secret: str = TOTP_SECRET) -> None:
    """Zwei-Faktor als eingerichtet eintragen (Pflicht für Administratoren)."""
    from .auth.mfa import encrypt_secret

    encrypted = encrypt_secret(settings_for(db_url), secret)
    engine = create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO user_mfa (user_id, secret_encrypted, confirmed_at) "
                "VALUES (:u, :s, now())"
            ),
            {"u": user_id, "s": encrypted},
        )
    engine.dispose()


def make_app(db_url: str, candidates=(), **overrides):
    """App mit Test-Einstellungen; candidates: Module wie aus `discover()` (Standard: keine).

    Die geladenen Module werden in allen Test-Mandanten aktiviert (`activate_modules`)."""
    app = create_app(settings=settings_for(db_url, **overrides), candidates=list(candidates))
    ids = {m.key for m in app.state.modules if m.status == "active"}
    _TEST_MODULES.clear()
    _TEST_MODULES.update(ids)
    if ids:
        activate_modules(db_url, ids)
    return app


def login(
    client: TestClient,
    email: str = ADMIN_EMAIL,
    password: str = ADMIN_PASSWORD,
    tenant: str | None = None,
):
    """Anmelden; ein verlangter zweiter Faktor wird direkt in der Datenbank als erledigt
    markiert (TOTP-Codes gelten nur einmal je 30 s, Tests melden sich öfter an).
    Verlangt die Rolle Zwei-Faktor, ist es aber nicht eingerichtet, wird es eingetragen.
    Den echten Ablauf prüft test_mfa.py."""
    body = {"email": email, "password": password} | ({"tenant": tenant} if tenant else {})
    r = client.post("/api/auth/login", json=body)
    assert r.status_code == 200, r.text
    if r.json()["status"] in ("mfa_required", "mfa_setup_required"):
        db_url = client.app.state.settings.database_url
        if r.json()["status"] == "mfa_setup_required":
            engine = create_engine(db_url)
            with engine.begin() as conn:
                uid = conn.execute(
                    text("SELECT id::text FROM users WHERE email = :e"), {"e": email.lower()}
                ).scalar_one()
            engine.dispose()
            enable_mfa(db_url, uid)
        engine = create_engine(db_url)
        with engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE sessions SET mfa_passed = true WHERE revoked_at IS NULL "
                    "AND user_id = (SELECT id FROM users WHERE email = :e)"
                ),
                {"e": email.lower()},
            )
        engine.dispose()
        return {"status": "ok", "me": client.get("/api/auth/me").json()}
    return r.json()


@pytest.fixture
def tenant_id(db_url) -> str:
    return reset_tenants(db_url)


@pytest.fixture
def admin_id(db_url, tenant_id) -> str:
    return add_user(db_url, tenant_id, ADMIN_EMAIL, name="Admin", admin=True)


@pytest.fixture
def module_candidates() -> list:
    """Module, die `api` und `anon` laden. Modul-Repositories überschreiben das."""
    return []


@pytest.fixture
def anon(db_url, tenant_id, module_candidates):
    """Nicht angemeldeter Client (mit CSRF-Kennzeichnung)."""
    with TestClient(make_app(db_url, module_candidates), headers=CSRF) as client:
        yield client


@pytest.fixture
def api(db_url, admin_id, module_candidates):
    """Als Administrator angemeldeter Client."""
    with TestClient(make_app(db_url, module_candidates), headers=CSRF) as client:
        login(client)
        yield client
