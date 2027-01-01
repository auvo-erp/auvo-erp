"""Audit-Log: Ereignisse, automatische Änderungsprotokolle, Unveränderbarkeit, Fristen."""

from datetime import UTC, datetime, timedelta

import psycopg.errors as pg
import pytest
from conftest import (
    ADMIN_EMAIL,
    CSRF,
    add_tenant,
    add_user,
    assign_role,
    login,
    make_app,
)
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

PW = "Ein-Testpasswort-fuer-das-Protokoll"


def entries(api, **params) -> list[dict]:
    r = api.get("/api/audit", params=params | {"limit": 200})
    assert r.status_code == 200, r.text
    return r.json()["items"]


def actions(api, **params) -> list[str]:
    return [e["action"] for e in entries(api, **params)]


def raw(db_url: str, statement: str, tenant: str | None = None, **params):
    engine = create_engine(db_url)
    try:
        with engine.begin() as conn:
            if tenant:
                conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
            result = conn.execute(text(statement), params)
            return result.all() if result.returns_rows else None
    finally:
        engine.dispose()


# ---------- Anmeldung ----------


def test_anmeldung_wird_protokolliert(api, anon):
    r = anon.post("/api/auth/login", json={"email": ADMIN_EMAIL, "password": "falsch"})
    assert r.status_code == 401
    log = entries(api, category="login")
    assert [e["action"] for e in log][:2] == ["login.failed", "login"]
    failed = log[0]
    assert failed["actor_label"] == ADMIN_EMAIL and failed["summary"] == "Anmeldung fehlgeschlagen"
    assert log[1]["summary"] == "Angemeldet (Code ausstehend)"


def test_unbekannte_email_ohne_mandant(db_url, api, anon):
    anon.post("/api/auth/login", json={"email": "wer@example.com", "password": "x" * 12})
    assert "wer@example.com" not in [e["actor_label"] for e in entries(api)]
    # ohne Mandant für niemanden sichtbar (RLS), aber gespeichert
    engine = create_engine(db_url)
    with engine.begin() as conn:
        assert conn.execute(text("SELECT count(*) FROM audit_log")).scalar_one() == 0
        conn.execute(text("SELECT set_config('auvo.audit_purge', 'on', true)"))
        rows = conn.execute(
            text("SELECT action FROM audit_log WHERE tenant_id IS NULL AND actor_label = :e"),
            {"e": "wer@example.com"},
        ).all()
    engine.dispose()
    assert [r[0] for r in rows] == ["login.failed"]


def test_abmelden_und_zwei_faktor(api):
    api.post("/api/auth/logout")
    login(api)
    assert "logout" in actions(api, category="login")


# ---------- Fachdaten automatisch ----------


def test_kunde_mit_aenderungen(api):
    pid = api.post(
        "/api/parties",
        json={
            "kind": "company",
            "company_name": "Muster GmbH",
            "phone": "0123",
            "contacts": [{"last_name": "Meier"}],
        },
    ).json()["id"]
    api.patch(f"/api/parties/{pid}", json={"phone": "0456", "notes": "Neu"})
    api.patch(f"/api/parties/{pid}", json={"archived": True})

    log = entries(api, entity_type="party", entity_id=pid)
    assert [e["action"] for e in log] == [
        "party.archived",
        "party.updated",
        "party.created",
        "contact.created",
    ] or [e["action"] for e in log] == [
        "party.archived",
        "party.updated",
        "contact.created",
        "party.created",
    ]
    updated = next(e for e in log if e["action"] == "party.updated")
    assert updated["changes"] == {"phone": ["0123", "0456"], "notes": [None, "Neu"]}
    assert updated["summary"] == "Kunde „Muster GmbH“ geändert: Telefon, Notizen"
    assert updated["actor_label"] == ADMIN_EMAIL and updated["category"] == "data"
    created = next(e for e in log if e["action"] == "party.created")
    assert created["changes"]["company_name"] == [None, "Muster GmbH"]


def test_eigene_felder_je_schluessel(api):
    api.post(
        "/api/fields",
        json={"entity": "party", "key": "branche", "label": "Branche", "field_type": "text"},
    )
    assert "field.created" in actions(api, entity_type="field")
    pid = api.post("/api/parties", json={"kind": "company", "company_name": "X"}).json()["id"]
    api.patch(f"/api/parties/{pid}", json={"custom": {"branche": "Druck"}})
    e = entries(api, entity_type="party", entity_id=pid)[0]
    assert e["changes"] == {"custom.branche": [None, "Druck"]}
    assert e["summary"].endswith(": branche")


def test_adresse_im_verlauf_des_kunden(api):
    pid = api.post("/api/parties", json={"kind": "company", "company_name": "Y"}).json()["id"]
    aid = api.post(
        f"/api/parties/{pid}/addresses",
        json={"kind": "billing", "street": "Weg 1", "postal_code": "12345", "city": "Ort"},
    ).json()["id"]
    api.delete(f"/api/parties/{pid}/addresses/{aid}")
    assert actions(api, entity_type="party", entity_id=pid)[:2] == [
        "address.deleted",
        "address.created",
    ]


# ---------- Benutzer und Rechte ----------


def test_rechte_und_benutzer(api):
    role = api.post(
        "/api/access/roles", json={"name": "Lager", "permissions": ["parties.read"]}
    ).json()
    api.patch(
        f"/api/access/roles/{role['id']}", json={"permissions": ["parties.read", "parties.write"]}
    )
    user = api.post("/api/users", json={"email": "neu@example.com", "display_name": "Neu"}).json()[
        "user"
    ]
    api.put(f"/api/access/users/{user['id']}/roles", json={"role_ids": [role["id"]]})
    api.patch(f"/api/users/{user['id']}", json={"active": False})

    log = entries(api, category="access")
    by_action = {e["action"]: e for e in log}
    assert by_action["role.updated"]["changes"] == {
        "Rechte": {"hinzugefügt": ["parties.write"], "entfernt": []}
    }
    assert by_action["user.roles"]["changes"] == {
        "Rollen": {"hinzugefügt": ["Lager"], "entfernt": []}
    }
    assert by_action["user.updated"]["summary"] == "Neu gesperrt"
    assert "user.invited" in by_action and "role.created" in by_action


def test_cli_wird_protokolliert(api):
    from auvo_erp.cli import main as cli

    assert cli(["user", "unlock", ADMIN_EMAIL]) == 0
    e = entries(api, category="access")[0]
    assert e["action"] == "user.unlocked" and e["actor_label"] == "Kommandozeile"


# ---------- Zugriff ----------


def test_nur_mit_recht_und_nur_eigener_mandant(api, db_url, tenant_id):
    uid = add_user(db_url, tenant_id, "leser@example.com", password=PW)
    assign_role(db_url, tenant_id, uid, "readonly")
    with TestClient(make_app(db_url), headers=CSRF) as c:
        login(c, "leser@example.com", PW)
        assert c.get("/api/audit").status_code == 403  # *.read schließt das Protokoll nicht ein

    other = add_tenant(db_url, "Fremd", "fremd")
    raw(
        db_url,
        "INSERT INTO audit_log (id, tenant_id, category, action, summary) "
        "VALUES (gen_random_uuid(), :t, 'data', 'fremd', 'Fremder Eintrag')",
        tenant=other,
        t=other,
    )
    assert "fremd" not in actions(api)


# ---------- Unveränderbar und Fristen ----------


def _one_entry(db_url, tenant_id):
    raw(
        db_url,
        "INSERT INTO audit_log (id, tenant_id, category, action, summary, occurred_at) "
        "VALUES (gen_random_uuid(), :t, 'data', 'test', 'Test', now())",
        tenant=tenant_id,
        t=tenant_id,
    )


def test_nicht_aenderbar(db_url, tenant_id):
    _one_entry(db_url, tenant_id)
    # Row-Level Security: weder UPDATE noch DELETE erreichen eine Zeile
    raw(db_url, "UPDATE audit_log SET summary = 'gefälscht'", tenant=tenant_id)
    raw(db_url, "DELETE FROM audit_log", tenant=tenant_id)
    rows = raw(db_url, "SELECT summary FROM audit_log", tenant=tenant_id)
    assert [r[0] for r in rows] == ["Test"]

    # Zweite Schicht: Trigger, auch wenn RLS abgeschaltet wäre (Transaktion wird zurückgerollt)
    engine = create_engine(db_url)
    for statement in ("UPDATE audit_log SET summary = 'x'", "DELETE FROM audit_log"):
        with pytest.raises(DBAPIError) as exc, engine.begin() as conn:
            conn.execute(text("ALTER TABLE audit_log DISABLE ROW LEVEL SECURITY"))
            conn.execute(text(statement))
        assert isinstance(exc.value.orig, pg.RaiseException)
    engine.dispose()
    assert len(raw(db_url, "SELECT 1 FROM audit_log", tenant=tenant_id)) == 1


def test_fristen(db_url, tenant_id):
    import asyncio

    from auvo_erp.audit.service import purge
    from auvo_erp.db import make_engine, make_sessionmaker

    now = datetime.now(UTC)
    for category, age in (
        ("login", 400),  # älter als 12 Monate → weg
        ("login", 300),
        ("access", 3000),
        ("data", 3700),  # älter als 10 Jahre → weg
    ):
        raw(
            db_url,
            "INSERT INTO audit_log (id, tenant_id, category, action, summary, occurred_at) "
            "VALUES (gen_random_uuid(), :t, :c, 'alt', 'Alt', :o)",
            tenant=tenant_id,
            t=tenant_id,
            c=category,
            o=now - timedelta(days=age),
        )

    async def run() -> int:
        engine = make_engine(db_url)
        async with make_sessionmaker(engine)() as session:
            count = await purge(session, login_months=12, change_years=10)
            await session.commit()
        await engine.dispose()
        return count

    assert asyncio.run(run()) == 2
    left = raw(db_url, "SELECT category FROM audit_log ORDER BY category", tenant=tenant_id)
    assert [r[0] for r in left] == ["access", "login"]
