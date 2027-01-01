"""Tests mit dem Plugin des Kerns: echte Testdatenbank, Mandant, angemeldeter Admin.
Geladen werden Artikel und Angebote (Abhängigkeiten) und Aufträge, dazu ein kleines
Prüfmodul, das `auvo_erp_auftraege.public` über Routen erreichbar macht (wie Rechnungen)."""

import uuid
from typing import Annotated

import pytest
from auvo_erp import core_api
from auvo_erp.modules import AuvoModule, ModuleContext, ModuleManifest
from auvo_erp_angebote import AngeboteModul
from auvo_erp_artikel import ArtikelModul
from fastapi import APIRouter, HTTPException, Query

from auvo_erp_auftraege import AuftraegeModul, public

pytest_plugins = ["auvo_erp.testing"]

router = APIRouter(dependencies=[core_api.require("auftraege.read")])


@router.post("/invoiced/{order_id}")
async def invoiced(order_id: uuid.UUID, session: core_api.Session, value: bool = True) -> dict:
    try:
        await public.set_invoiced(session, order_id, value)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    await session.commit()
    info = await public.get_order(session, order_id)
    assert info is not None
    return {"invoiced": info.invoiced_at is not None, "lines": len(info.lines)}


@router.get("/party/{party_id}")
async def for_party(party_id: uuid.UUID, session: core_api.Session) -> list[str | None]:
    return [o.number for o in await public.orders_for_party(session, party_id)]


@router.get("/open-items")
async def open_items(
    session: core_api.Session, item_id: Annotated[list[uuid.UUID] | None, Query()] = None
) -> list[dict]:
    return [
        {
            "number": o.number,
            "notes": o.delivery_notes,
            "items": {str(k): str(v) for k, v in o.items.items()},
        }
        for o in await public.open_order_items(session, item_id)
    ]


class PruefModul(AuvoModule):
    manifest = ModuleManifest(id="pruef", name="Prüfung", version="0.1.0", depends=["auftraege"])

    def register(self, ctx: ModuleContext) -> None:
        ctx.add_router(router)


@pytest.fixture
def module_candidates():
    return [
        ("artikel", lambda: ArtikelModul),
        ("angebote", lambda: AngeboteModul),
        ("auftraege", lambda: AuftraegeModul),
        ("pruef", lambda: PruefModul),
    ]
