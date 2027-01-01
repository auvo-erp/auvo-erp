"""Befehle der Module für die Kommandozeile und unbenutzte Partner entfernen (Kern 0.52)."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from sqlalchemy import func, select

from auvo_erp import cli, core_api
from auvo_erp.db import make_engine, make_sessionmaker
from auvo_erp.modules.base import ModuleContext
from auvo_erp.modules.commands import COMMANDS
from auvo_erp.modules.registry import activate
from auvo_erp.parties.models import Contact, Party

FIRMA = {
    "kind": "company",
    "company_name": "Test GmbH",
    "contacts": [{"first_name": "Eva", "last_name": "Test"}],
    "addresses": [{"kind": "billing", "street": "Weg 1", "postal_code": "12345", "city": "Ort"}],
}
SEEN: list = []


async def _count(session, settings, args) -> None:
    """Beispielbefehl: zählt Kunden, legt beim Probelauf/Lauf einen an, scheitert auf Wunsch."""
    if args.fail:
        raise core_api.CommandError("geht nicht")
    count = await session.scalar(select(func.count()).select_from(Party))
    SEEN.append(count)
    session.add(
        Party(number=f"T{count}", kind="company", company_name="Neu", display_name="Neu", custom={})
    )
    print(f"{count} Kunden")


def _configure(parser) -> None:
    parser.add_argument("--fail", action="store_true")
    parser.add_argument("--dry-run", action="store_true")


def _register(monkeypatch) -> None:
    def fake_activate(settings, *, quiet=False):
        ctx = ModuleContext(app=FastAPI())
        ctx._current = "demo"
        ctx.add_command("zaehlen", "Kunden zählen", _count, configure=_configure)
        ctx._current = None

    monkeypatch.setattr(cli, "_activate_installed_modules", fake_activate)


def test_befehlsname_wird_geprueft():
    ctx = ModuleContext(app=FastAPI())
    ctx._current = "demo"
    for bad in ("", "Gross", "mit leer", "a_b"):
        with pytest.raises(ValueError):
            ctx.add_command(bad, "x", _count)
    ctx.add_command("gut-so", "x", _count)
    assert "demo gut-so" in COMMANDS
    ctx._current = None
    activate([], ModuleContext(app=FastAPI()))
    assert COMMANDS == {}  # neu registriert bei jedem Start


def test_kernbefehle_ohne_module():
    assert {"migrate", "modules", "user", "purge"} <= cli._core_commands()


def test_befehl_eines_moduls_im_mandanten(api, db_url, monkeypatch, capsys):
    """`auvo-erp demo zaehlen`: Mandant, aktiv, Probelauf, Fehler."""
    _register(monkeypatch)
    monkeypatch.setattr(core_api, "module_active", _active)
    SEEN.clear()
    try:
        assert cli.main(["demo", "zaehlen", "--dry-run"]) == 0
        assert cli.main(["demo", "zaehlen"]) == 0
        assert cli.main(["demo", "zaehlen"]) == 0
        assert SEEN == [0, 0, 1]  # Probelauf schreibt nichts fest
        assert "1 Kunden" in capsys.readouterr().out

        assert cli.main(["demo", "zaehlen", "--fail"]) == 1
        assert "Fehler: geht nicht" in capsys.readouterr().err
        assert cli.main(["demo", "zaehlen", "--tenant", "gibtsnicht"]) == 1
        assert "nicht gefunden" in capsys.readouterr().err

        monkeypatch.setattr(core_api, "module_active", _inactive)
        assert cli.main(["demo", "zaehlen"]) == 1
        assert "ist im Mandanten 'standard' aus" in capsys.readouterr().err
    finally:
        COMMANDS.clear()


async def _active(session, module_id) -> bool:
    return True


async def _inactive(session, module_id) -> bool:
    return False


def _in_tenant(db_url, tenant_id, fn):
    async def go():
        engine = make_engine(db_url)
        try:
            async with make_sessionmaker(engine)() as session:
                session.info["tenant_id"] = tenant_id
                result = await fn(session)
                await session.commit()
                return result
        finally:
            await engine.dispose()

    return asyncio.run(go())


def test_unbenutzten_partner_entfernen(api, db_url, tenant_id):
    party = api.post("/api/parties", json=FIRMA).json()
    future = datetime.now(UTC) + timedelta(hours=1)

    async def too_old(session):
        return await core_api.delete_unused_party(session, party["id"], created_since=future)

    assert _in_tenant(db_url, tenant_id, too_old)[0].startswith("bestand schon vorher")

    async def remove(session):
        reasons = await core_api.delete_unused_party(session, party["id"])
        contacts = await session.scalar(select(func.count()).select_from(Contact))
        return reasons, contacts

    assert _in_tenant(db_url, tenant_id, remove) == ([], 0)
    assert api.get(f"/api/parties/{party['id']}").status_code == 404

    async def again(session):
        return await core_api.delete_unused_party(session, party["id"])

    assert _in_tenant(db_url, tenant_id, again) == ["Partner nicht gefunden"]
