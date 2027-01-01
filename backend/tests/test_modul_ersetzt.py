"""Modul ersetzt Modul (seit 0.36): Umzug beim Migrieren, Laden, Abhängigkeiten, Manifest."""

import json
import logging

import pytest
from beispielmodul import candidate as beispiel
from ersatzmodul import candidate as ersatz
from pydantic import ValidationError
from sqlalchemy import create_engine, text

from auvo_erp.modules import AuvoModule, ModuleManifest
from auvo_erp.modules.registry import load_modules
from auvo_erp.modules.tenant import requirements


@pytest.fixture
def schema(db_url):
    """Eigenes Schema, damit die Prüfung die übrige Testdatenbank nicht berührt."""
    engine = create_engine(db_url)
    with engine.connect() as conn:
        conn.execute(text("DROP SCHEMA IF EXISTS replacetest CASCADE"))
        conn.execute(text("CREATE SCHEMA replacetest"))
        conn.execute(text("SET search_path TO replacetest"))
        conn.commit()
        try:
            yield conn
        finally:
            conn.rollback()
            conn.execute(text("SET search_path TO public"))
            conn.execute(text("DROP SCHEMA replacetest CASCADE"))
            conn.commit()
    engine.dispose()


def _tenant(conn, slug: str) -> str:
    tid = conn.execute(
        text(
            "INSERT INTO tenants (id, name, slug) VALUES (gen_random_uuid(), :s, :s) RETURNING id"
        ),
        {"s": slug},
    ).scalar_one()
    conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tid)})
    return str(tid)


def _bind(conn, tid: str) -> None:
    conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tid})


def _fill_tenant_a(conn) -> str:
    """Mandant A: Beispiel aktiv, mit allem, was der Kern über ein Modul weiß."""
    tid = _tenant(conn, "a")
    party = conn.execute(
        text(
            "INSERT INTO parties (id, number, kind, display_name, company_name) "
            "VALUES (gen_random_uuid(), '10001', 'company', 'Firma', 'Firma') RETURNING id"
        )
    ).scalar_one()
    conn.execute(
        text("INSERT INTO beispiel_notes (id, party_id, text) VALUES (gen_random_uuid(), :p, 'x')"),
        {"p": party},
    )
    conn.execute(text("INSERT INTO tenant_modules (module_id, active) VALUES ('beispiel', true)"))
    conn.execute(
        text(
            'INSERT INTO module_settings (module_id, "values") VALUES '
            "('beispiel', CAST(:v AS jsonb)), ('ersatz', CAST(:n AS jsonb))"
        ),
        {
            "v": json.dumps({"gruss": "Moin", "passwort": "enc:geheim", "limit": 5}),
            "n": json.dumps({"limit": 10}),
        },
    )
    role = conn.execute(
        text(
            "INSERT INTO roles (id, key, name) VALUES (gen_random_uuid(), 'buero', 'Büro') "
            "RETURNING id"
        )
    ).scalar_one()
    for perm in ("beispiel.read", "beispiel.*", "parties.read"):
        conn.execute(
            text("INSERT INTO role_permissions (role_id, permission) VALUES (:r, :p)"),
            {"r": role, "p": perm},
        )
    conn.execute(
        text(
            "INSERT INTO number_ranges (key, next_value, format) VALUES "
            "('beispiel.notiz', 42, 'N{nr:04}'), ('beispiel.anderes', 7, '{nr}')"
        )
    )
    conn.execute(
        text(
            "INSERT INTO module_jobs (job_key, started_at, last_success_at) "
            "VALUES ('beispiel.abholen', now(), now())"
        )
    )
    items = [{"i": "1", "widget": "beispiel.liste", "x": 0, "y": 0, "w": 4, "h": 2, "config": {}}]
    conn.execute(
        text("INSERT INTO dashboards (id, role_id, items) VALUES (gen_random_uuid(), :r, :i)"),
        {"r": role, "i": json.dumps(items)},
    )
    user = conn.execute(
        text(
            "INSERT INTO users (id, email, display_name) "
            "VALUES (gen_random_uuid(), 'a@example.com', 'A') RETURNING id"
        )
    ).scalar_one()
    conn.execute(
        text(
            "INSERT INTO user_preferences (user_id, key, value) "
            "VALUES (:u, 'nav.favorites', CAST(:v AS jsonb))"
        ),
        {"u": user, "v": json.dumps(["/beispiel/liste", "/kunden", "/ersatz/notizen/liste"])},
    )
    return tid


def test_umzug_beim_migrieren(schema, caplog):
    from auvo_erp.migrations import upgrade

    caplog.set_level(logging.INFO, logger="auvo_erp")

    upgrade([beispiel()], connection=schema)
    a = _fill_tenant_a(schema)
    b = _tenant(schema, "b")
    schema.execute(
        text("INSERT INTO tenant_modules (module_id, active) VALUES ('beispiel', false)")
    )
    schema.execute(text("SELECT set_config('app.tenant_id', '', true)"))

    # Ersatz installiert, das alte Paket ist noch da
    upgrade([beispiel(), ersatz()], connection=schema)
    # ersetzt, nicht „nicht mehr installiert“ (Daten ziehen ja um)
    assert "Modul beispiel ist durch ersatz ersetzt" in caplog.text
    assert "nicht mehr installiert" not in caplog.text

    # Tabelle samt Constraints umbenannt, Daten bleiben
    assert schema.execute(text("SELECT to_regclass('beispiel_notes')")).scalar() is None
    names = set(
        schema.execute(
            text("SELECT conname FROM pg_constraint WHERE conrelid = 'ersatz_notes'::regclass")
        ).scalars()
    )
    assert "ersatz_notes_pkey" in names
    assert not [n for n in names if "beispiel" in n]
    heads = set(schema.execute(text("SELECT version_num FROM alembic_version")).scalars())
    assert "e001_notizen" in heads and "b001_notizen" not in heads
    replaced = schema.execute(
        text(
            "SELECT replaced_by, removed_at IS NOT NULL FROM module_installs "
            "WHERE module_id = 'beispiel'"
        )
    ).one()
    assert tuple(replaced) == ("ersatz", True)

    _bind(schema, a)
    assert schema.execute(text("SELECT count(*) FROM ersatz_notes")).scalar_one() == 1
    assert schema.execute(text("SELECT module_id, active FROM tenant_modules")).all() == [
        ("ersatz", True)
    ]
    settings = schema.execute(text('SELECT module_id, "values" FROM module_settings')).all()
    assert settings == [
        ("ersatz", {"notiz_gruss": "Moin", "passwort": "enc:geheim", "limit": 10})
    ]  # neues Modul gewinnt bei gleichem Schlüssel
    perms = set(schema.execute(text("SELECT permission FROM role_permissions")).scalars())
    assert perms == {"ersatz.notizen.read", "ersatz.notizen.*", "parties.read"}
    ranges = dict(schema.execute(text("SELECT key, next_value FROM number_ranges")).all())
    assert ranges == {"ersatz.notizen": 42, "ersatz.anderes": 7}
    assert schema.execute(text("SELECT job_key FROM module_jobs")).scalars().all() == [
        "ersatz.abholen"
    ]
    [items] = schema.execute(text("SELECT items FROM dashboards")).scalars().all()
    assert items[0]["widget"] == "ersatz.liste"
    favorites = schema.execute(text("SELECT value FROM user_preferences")).scalar_one()
    assert favorites == ["/ersatz/notizen/liste", "/kunden"]  # doppelte zusammengefasst
    audit = schema.execute(
        text("SELECT action, entity_id, changes FROM audit_log WHERE action = 'module.replace'")
    ).one()
    assert audit.entity_id == "ersatz"
    assert audit.changes["settings_dropped"] == ["limit"]
    assert "enc:geheim" not in json.dumps(audit.changes)  # keine Werte im Protokoll

    _bind(schema, b)
    assert schema.execute(text("SELECT module_id, active FROM tenant_modules")).all() == [
        ("ersatz", False)
    ]

    # zweiter Lauf, ohne altes Paket: nichts mehr umzuziehen
    schema.execute(text("SELECT set_config('app.tenant_id', '', true)"))
    upgrade([ersatz()], connection=schema)
    for tid in (a, b):  # je Mandant genau ein Eintrag
        _bind(schema, tid)
        sql = "SELECT count(*) FROM audit_log WHERE action = 'module.replace'"
        assert schema.execute(text(sql)).scalar_one() == 1


def test_vergebener_schluessel_bricht_ab(schema):
    from auvo_erp.migrations import upgrade
    from auvo_erp.modules.replace import ReplaceError

    upgrade([beispiel()], connection=schema)
    _tenant(schema, "a")
    schema.execute(
        text(
            "INSERT INTO number_ranges (key, next_value) "
            "VALUES ('beispiel.notiz', 1), ('ersatz.notizen', 5)"
        )
    )
    schema.execute(text("SELECT set_config('app.tenant_id', '', true)"))
    with pytest.raises(ReplaceError, match="Nummernkreis ersatz.notizen gibt es schon"):
        upgrade([ersatz()], connection=schema)


def test_neuinstallation_ohne_altes_modul(schema):
    from auvo_erp.migrations import upgrade

    upgrade([ersatz()], connection=schema)
    assert schema.execute(text("SELECT to_regclass('ersatz_notes')")).scalar() is not None
    assert (
        schema.execute(
            text("SELECT count(*) FROM module_installs WHERE module_id = 'beispiel'")
        ).scalar_one()
        == 0
    )


# ---------- Laden und Abhängigkeiten ----------


class Braucht(AuvoModule):
    manifest = ModuleManifest(id="braucht", name="Braucht", version="0.1.0", depends=["beispiel"])


def test_ersetztes_modul_wird_nicht_geladen():
    mods = {
        m.key: m
        for m in load_modules(
            [beispiel(), ersatz(), ("braucht", lambda: Braucht)], core_version="99.0.0"
        )
    }
    assert mods["beispiel"].status == "disabled"
    assert mods["beispiel"].reason.startswith("Ersetzt durch ersatz")
    assert mods["ersatz"].status == "active"
    # Abhängigkeit vom ersetzten Modul erfüllt das ersetzende
    assert mods["braucht"].status == "active"
    assert requirements(mods.values(), "braucht") == ["ersatz"]


class Doppelt(AuvoModule):
    manifest = ModuleManifest(id="doppelt", name="Doppelt", version="0.1.0", replaces=["beispiel"])


def test_zwei_module_ersetzen_dasselbe():
    mods = {
        m.key: m
        for m in load_modules([ersatz(), ("doppelt", lambda: Doppelt)], core_version="99.0.0")
    }
    assert mods["doppelt"].status == "error"
    assert "schon von ersatz" in mods["doppelt"].reason


@pytest.mark.parametrize(
    ("extra", "fehler"),
    [
        ({"replaces": ["neu"]}, "nicht selbst ersetzen"),
        ({"replaces": ["alt"], "depends": ["alt"]}, "zugleich ersetzt und vorausgesetzt"),
        ({"replaces": ["alt"], "replace_permissions": {"alt": "fremd.x"}}, "Präfix muss mit 'neu'"),
        ({"replaces": ["alt"], "replace_keys": {"anders.x": "neu.x"}}, "gehört keinem"),
        ({"replaces": ["alt"], "replace_keys": {"alt.x": "fremd.x"}}, "muss mit 'neu.' beginnen"),
    ],
)
def test_manifest_prueft_ersetzen(extra, fehler):
    with pytest.raises(ValidationError, match=fehler):
        ModuleManifest(id="neu", name="Neu", version="0.1.0", **extra)
