"""Hintergrundaufgaben der Module (Kern 0.29): nur wo aktiv, Fälligkeit, Stand, Fehler,
Zeitlimit, Sperre gegen doppelte Läufe, Anzeige unter System → Module."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from conftest import add_tenant
from fastapi import FastAPI
from sqlalchemy import create_engine, func, select, text

from auvo_erp import core_api
from auvo_erp.db import make_engine, make_sessionmaker
from auvo_erp.modules.base import ModuleContext
from auvo_erp.modules.jobs import JOBS, run_due_jobs
from auvo_erp.modules.registry import activate
from auvo_erp.parties.models import Party
from auvo_erp.testing import settings_for

T0 = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)
CALLS: list[str] = []


async def _count_parties(session, settings) -> int:
    """Beispiel: zählt im gebundenen Mandanten die Kunden."""
    CALLS.append("zaehlen")
    return await session.scalar(select(func.count()).select_from(Party)) or 0


async def _broken(session, settings) -> int:
    CALLS.append("kaputt")
    raise RuntimeError("Postfach nicht erreichbar")


async def _slow(session, settings) -> None:
    CALLS.append("langsam")
    await asyncio.sleep(5)


def _register(*extra):
    ctx = ModuleContext(app=FastAPI())
    ctx._current = "demo"
    ctx.add_job("zaehlen", "Kunden zählen", _count_parties, every=timedelta(minutes=5))
    for name, fn, kw in extra:
        ctx.add_job(name, name.title(), fn, **kw)
    ctx._current = None


def _sql(db_url: str, tenant: str, query: str, params: dict | None = None) -> list:
    engine = create_engine(db_url)
    try:
        with engine.begin() as conn:
            conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
            result = conn.execute(text(query), params or {})
            return result.all() if result.returns_rows else []
    finally:
        engine.dispose()


def _activate_demo(db_url: str, tenant: str) -> None:
    _sql(db_url, tenant, "INSERT INTO tenant_modules (module_id, active) VALUES ('demo', true)")


def _run(db_url: str, t: datetime, *, hold_lock: str | None = None):
    async def go():
        engine = make_engine(db_url)
        try:
            sm = make_sessionmaker(engine)
            if hold_lock is None:
                return await run_due_jobs(sm, settings_for(db_url), t)
            async with engine.connect() as other:  # ein zweiter Worker hält die Sperre
                await other.execute(
                    text("SELECT pg_advisory_lock(hashtextextended(:k, 0))"), {"k": hold_lock}
                )
                await other.commit()
                return await run_due_jobs(sm, settings_for(db_url), t)
        finally:
            await engine.dispose()

    return asyncio.run(go())


@pytest.fixture(autouse=True)
def _clean():
    CALLS.clear()
    yield
    JOBS.clear()


def test_nur_wo_aktiv_und_erst_wenn_faellig(api, db_url, tenant_id):
    add_tenant(db_url, "Zweite", "zweite")  # Modul dort nicht aktiv
    api.post("/api/parties", json={"kind": "company", "company_name": "Muster GmbH"})
    _activate_demo(db_url, tenant_id)
    _register()

    runs = _run(db_url, T0)
    assert [(r.key, r.tenant, r.result, r.error) for r in runs] == [
        ("demo.zaehlen", "standard", 1, None)
    ]
    rows = _sql(db_url, tenant_id, "SELECT job_key, started_at, result, error FROM module_jobs")
    assert rows == [("demo.zaehlen", T0, 1, None)]

    assert _run(db_url, T0 + timedelta(minutes=4)) == []  # noch nicht fällig
    assert len(_run(db_url, T0 + timedelta(minutes=5))) == 1
    assert CALLS == ["zaehlen", "zaehlen"]


def test_fehler_und_zeitlimit_betreffen_nur_den_lauf(db_url, tenant_id, api):
    _activate_demo(db_url, tenant_id)
    _register(
        ("kaputt", _broken, {"every": timedelta(minutes=1)}),
        ("langsam", _slow, {"every": timedelta(minutes=1), "timeout": timedelta(seconds=0.2)}),
    )
    runs = {r.key: r for r in _run(db_url, T0)}
    assert runs["demo.kaputt"].error == "RuntimeError: Postfach nicht erreichbar"
    assert runs["demo.langsam"].error == "Zeitlimit überschritten (0 s)"
    assert runs["demo.zaehlen"].error is None and runs["demo.zaehlen"].result == 0

    rows = dict(
        (k, (e, ok))
        for k, e, ok in _sql(
            db_url, tenant_id, "SELECT job_key, error, last_success_at FROM module_jobs"
        )
    )
    assert rows["demo.kaputt"][0] == "RuntimeError: Postfach nicht erreichbar"
    assert rows["demo.kaputt"][1] is None
    assert rows["demo.zaehlen"][1] is not None


def test_zweiter_worker_laeuft_nicht_doppelt(db_url, tenant_id, api):
    _activate_demo(db_url, tenant_id)
    _register()
    runs = _run(db_url, T0, hold_lock=f"auvo-job:{tenant_id}:demo.zaehlen")
    assert [(r.key, r.skipped) for r in runs] == [("demo.zaehlen", True)]
    assert CALLS == []
    # die Sperre gilt je Mandant und Aufgabe: ohne fremde Sperre läuft sie
    assert [r.skipped for r in _run(db_url, T0)] == [False]


def test_anzeige_und_stand_fuer_module(api, db_url, tenant_id):
    _activate_demo(db_url, tenant_id)
    _register(("kaputt", _broken, {"every": timedelta(hours=1)}))
    r = api.get("/api/modules/demo/jobs")
    assert r.status_code == 200
    assert [(j["key"], j["every_seconds"], j["started_at"]) for j in r.json()] == [
        ("demo.kaputt", 3600, None),
        ("demo.zaehlen", 300, None),
    ]
    _run(db_url, T0)
    jobs = {j["key"]: j for j in api.get("/api/modules/demo/jobs").json()}
    assert jobs["demo.kaputt"]["error"] == "RuntimeError: Postfach nicht erreichbar"
    assert jobs["demo.zaehlen"]["result"] == 0 and jobs["demo.zaehlen"]["running"] is False
    assert api.get("/api/modules/anderes/jobs").status_code == 404

    async def status():
        engine = make_engine(db_url)
        try:
            async with make_sessionmaker(engine)() as session:
                session.info["tenant_id"] = tenant_id
                return await core_api.job_status(session, "demo.zaehlen")
        finally:
            await engine.dispose()

    s = asyncio.run(status())
    assert s is not None and s.started_at == T0 and s.result == 0 and s.error is None


def test_anmeldung_wird_geprueft_und_beim_neustart_vergessen():
    ctx = ModuleContext(app=FastAPI())
    ctx._current = "demo"
    with pytest.raises(ValueError, match="höchstens einmal je Minute"):
        ctx.add_job("oft", "Zu oft", _count_parties, every=timedelta(seconds=10))
    ctx.add_job("zaehlen", "Kunden zählen", _count_parties, every=timedelta(minutes=5))
    ctx._current = None
    assert set(JOBS) == {"demo.zaehlen"}
    activate([], ModuleContext(app=FastAPI()))
    assert JOBS == {}
