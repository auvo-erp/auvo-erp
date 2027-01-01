"""Tests mit dem Plugin des Kerns: echte Testdatenbank, Mandant, angemeldeter Admin.
Geladen werden die Module Artikel (Abhängigkeit) und Angebote, dazu ein kleines Prüfmodul,
das die Schnittstelle `auvo_erp_angebote.public` über Routen erreichbar macht (so wie
Aufträge sie nutzen)."""

import uuid

import pytest
from auvo_erp import core_api
from auvo_erp.modules import AuvoModule, ModuleContext, ModuleManifest
from auvo_erp_artikel import ArtikelModul
from fastapi import APIRouter, HTTPException

from auvo_erp_angebote import AngeboteModul, public

pytest_plugins = ["auvo_erp.testing"]

router = APIRouter(dependencies=[core_api.require("angebote.read")])


@router.post("/accept/{quote_id}")
async def accept(quote_id: uuid.UUID, session: core_api.Session) -> dict:
    try:
        info = await public.accept_quote(session, quote_id)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    await session.commit()
    return {"status": info.status, "lines": len(info.lines)}


@router.get("/party/{party_id}")
async def for_party(party_id: uuid.UUID, session: core_api.Session) -> list[str | None]:
    return [q.number for q in await public.quotes_for_party(session, party_id)]


class PruefModul(AuvoModule):
    manifest = ModuleManifest(id="pruef", name="Prüfung", version="0.1.0", depends=["angebote"])

    def register(self, ctx: ModuleContext) -> None:
        ctx.add_router(router)


@pytest.fixture
def module_candidates():
    return [
        ("artikel", lambda: ArtikelModul),
        ("angebote", lambda: AngeboteModul),
        ("pruef", lambda: PruefModul),
    ]
