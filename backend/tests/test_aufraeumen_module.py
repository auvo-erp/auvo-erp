"""Aufräumen nach Fristen für Module (Kern 0.24): Anmeldung, je Mandant, Probelauf, Fehler,
Audit-Log."""

import asyncio
from datetime import date

import pytest
from conftest import add_tenant
from fastapi import FastAPI
from sqlalchemy import create_engine, delete, func, select, text

from auvo_erp import core_api
from auvo_erp.db import make_engine, make_sessionmaker
from auvo_erp.modules.base import ModuleContext
from auvo_erp.modules.purge import PURGES, run_purges
from auvo_erp.modules.registry import activate
from auvo_erp.parties.models import Party
from auvo_erp.testing import settings_for

FIRMA = {"kind": "company", "company_name": "Alt GmbH"}


def test_stichtag_ab_jahresende():
    assert core_api.retention_cutoff(8, date(2026, 12, 7)) == date(2018, 1, 1)
    assert core_api.retention_cutoff(6, date(2026, 1, 1)) == date(2020, 1, 1)
    with pytest.raises(ValueError):
        core_api.retention_cutoff(0)


async def _old_parties(session, settings) -> int:
    """Beispiel eines Moduls: löscht im gebundenen Mandanten Kunden namens „Alt …“."""
    count = await session.scalar(
        select(func.count()).select_from(Party).where(Party.company_name.like("Alt%"))
    )
    await session.execute(delete(Party).where(Party.company_name.like("Alt%")))
    return count or 0


async def _broken(session, settings) -> int:
    raise RuntimeError("kaputt")


def _register():
    ctx = ModuleContext(app=FastAPI())
    ctx._current = "demo"
    ctx.add_purge("kunden", "alte Kunden", _old_parties)
    ctx.add_purge("kaputt", "Kaputtes", _broken)
    ctx._current = None


def _run(db_url: str, dry_run: bool):
    async def go():
        engine = make_engine(db_url)
        try:
            return await run_purges(
                make_sessionmaker(engine), settings_for(db_url), dry_run=dry_run
            )
        finally:
            await engine.dispose()

    return asyncio.run(go())


def test_aufraeumen_je_mandant_mit_probelauf(api, db_url, tenant_id):
    add_tenant(db_url, "Zweite", "zweite")
    for name in ("Alt GmbH", "Alt KG", "Neu GmbH"):
        r = api.post("/api/parties", json=FIRMA | {"company_name": name})
        assert r.status_code == 201, r.text
    _register()
    try:
        assert set(PURGES) == {"demo.kunden", "demo.kaputt"}
        dry = {(r.key, r.tenant): (r.count, r.error) for r in _run(db_url, True)}
        assert dry[("demo.kunden", "standard")] == (2, None)
        assert dry[("demo.kunden", "zweite")] == (0, None)
        assert dry[("demo.kaputt", "standard")] == (0, "RuntimeError: kaputt")
        assert len(api.get("/api/parties").json()["items"]) == 3  # Probelauf löscht nichts

        done = {(r.key, r.tenant): r.count for r in _run(db_url, False)}
        assert done[("demo.kunden", "standard")] == 2
        names = [p["display_name"] for p in api.get("/api/parties").json()["items"]]
        assert names == ["Neu GmbH"]
    finally:
        PURGES.clear()

    engine = create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})
        rows = conn.execute(
            text("SELECT category, summary, entity_type FROM audit_log WHERE action = 'purge'")
        ).all()
    engine.dispose()
    assert rows == [
        ("data", "Aufbewahrungsfrist abgelaufen: 2 alte Kunden gelöscht", "demo.kunden")
    ]


def test_anmeldungen_verschwinden_beim_neuen_start():
    _register()
    activate([], ModuleContext(app=FastAPI()))
    assert PURGES == {}
