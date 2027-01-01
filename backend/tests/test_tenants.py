"""Mandanten: Trennung per Row-Level Security, Nummernkreise, Kommandozeile."""

import pytest
from psycopg import errors as pg
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from auvo_erp.cli import main as cli


@pytest.fixture
def db(db_url):
    engine = create_engine(db_url)
    yield engine
    engine.dispose()


def other_tenant(db) -> str:
    """Zweiten Mandanten mit Nummernkreis anlegen."""
    with db.begin() as conn:
        tid = conn.execute(
            text(
                "INSERT INTO tenants (id, name, slug) "
                "VALUES (gen_random_uuid(), 'B', 'b') RETURNING id"
            )
        ).scalar_one()
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tid)})
        conn.execute(text("INSERT INTO number_ranges (key, next_value) VALUES ('party', 10001)"))
    return str(tid)


def as_tenant(conn, tenant_id: str | None) -> None:
    conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id or ""})


def insert_party(conn, name: str, number: str = "1") -> None:
    conn.execute(
        text(
            "INSERT INTO parties (id, number, kind, company_name, display_name) "
            "VALUES (gen_random_uuid(), :n, 'company', :c, :c)"
        ),
        {"n": number, "c": name},
    )


def test_daten_anderer_mandanten_unsichtbar(api, db, tenant_id):
    api.post("/api/parties", json={"kind": "company", "company_name": "Firma A"})
    b = other_tenant(db)
    with db.begin() as conn:
        as_tenant(conn, b)
        insert_party(conn, "Firma B")

    with db.begin() as conn:
        as_tenant(conn, tenant_id)
        # bewusst ohne WHERE: die Datenbank selbst filtert
        assert conn.execute(text("SELECT company_name FROM parties")).scalars().all() == ["Firma A"]
        as_tenant(conn, b)
        assert conn.execute(text("SELECT company_name FROM parties")).scalars().all() == ["Firma B"]
        as_tenant(conn, None)
        assert conn.execute(text("SELECT count(*) FROM parties")).scalar() == 0


def test_schreiben_in_fremden_mandanten_verboten(db, tenant_id):
    b = other_tenant(db)
    with pytest.raises(DBAPIError) as exc, db.begin() as conn:
        as_tenant(conn, tenant_id)
        conn.execute(
            text(
                "INSERT INTO parties (id, tenant_id, number, kind, company_name, display_name) "
                "VALUES (gen_random_uuid(), :b, '9', 'company', 'X', 'X')"
            ),
            {"b": b},
        )
    assert isinstance(exc.value.orig, pg.InsufficientPrivilege)  # Policy verletzt
    # ohne Mandant lässt sich nichts anlegen
    with pytest.raises(DBAPIError) as exc, db.begin() as conn:
        as_tenant(conn, None)
        insert_party(conn, "Ohne Mandant")
    assert isinstance(exc.value.orig, pg.InsufficientPrivilege | pg.NotNullViolation)


def test_aendern_und_loeschen_nur_im_eigenen_mandanten(db, tenant_id):
    b = other_tenant(db)
    with db.begin() as conn:
        as_tenant(conn, b)
        insert_party(conn, "Firma B")
    with db.begin() as conn:
        as_tenant(conn, tenant_id)
        assert conn.execute(text("UPDATE parties SET notes = 'x'")).rowcount == 0
        assert conn.execute(text("DELETE FROM parties")).rowcount == 0
        assert conn.execute(text("UPDATE number_ranges SET next_value = 1")).rowcount == 1


def test_nummern_und_schluessel_je_mandant(api, db, tenant_id):
    p = api.post("/api/parties", json={"kind": "company", "company_name": "A"}).json()
    assert p["number"] == "10001"
    b = other_tenant(db)
    with db.begin() as conn:
        as_tenant(conn, b)
        # gleiche Kundennummer und gleicher Feldschlüssel im anderen Mandanten erlaubt
        insert_party(conn, "B", number="10001")
        conn.execute(
            text(
                "INSERT INTO field_definitions (id, entity, key, label, field_type) "
                "VALUES (gen_random_uuid(), 'party', 'kennzeichen', 'K', 'text')"
            )
        )
        n = conn.execute(
            text("UPDATE number_ranges SET next_value = next_value + 1 RETURNING next_value - 1")
        ).scalar()
        assert n == 10001


def test_cli_mandanten(db_url, tenant_id, capsys):
    assert cli(["tenant", "create", "mein-betrieb", "Mein Betrieb GmbH"]) == 0
    assert cli(["tenant", "create", "mein-betrieb", "Doppelt"]) == 1
    assert cli(["tenant", "create", "Ungültig!", "X"]) == 1
    assert cli(["tenant", "rename", "standard", "Umbenannt"]) == 0
    assert cli(["tenant", "rename", "gibtsnicht", "X"]) == 1
    capsys.readouterr()
    assert cli(["tenant", "list"]) == 0
    out = capsys.readouterr().out
    assert "mein-betrieb" in out and "Umbenannt" in out

    # neuer Mandant hat seinen eigenen Nummernkreis
    engine = create_engine(db_url)
    with engine.begin() as conn:
        tid = conn.execute(text("SELECT id FROM tenants WHERE slug = 'mein-betrieb'")).scalar()
        as_tenant(conn, str(tid))
        assert conn.execute(text("SELECT next_value FROM number_ranges")).scalar() == 10001
    engine.dispose()
