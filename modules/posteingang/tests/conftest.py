"""Tests mit dem Plugin des Kerns: echte Testdatenbank, Mandant, angemeldeter Admin.

Das Prüfmodul `pruef` ruft den Löschlauf direkt auf (kein eigener Endpunkt im Modul) und nutzt
`auvo_erp_posteingang.public` wie ein anderes Modul.
"""

import uuid

import pytest
from auvo_erp import core_api
from auvo_erp.modules import AuvoModule, ModuleContext, ModuleManifest
from fastapi import APIRouter, Request

from auvo_erp_posteingang import PosteingangModul, public, service

pytest_plugins = ["auvo_erp.testing"]

router = APIRouter(tags=["Prüfung"])


@router.post("/purge")
async def run_purge(request: Request, session: core_api.Session) -> dict:
    result = await service.purge(session, request.app.state.settings)
    await session.commit()
    return {"result": result}


@router.get("/message/{message_id}")
async def message(message_id: uuid.UUID, session: core_api.Session, auth: core_api.Auth) -> dict:
    info = await public.get_message(session, auth.user_id, message_id)
    return {"subject": info.subject if info else None}


DOC_ID = "00000000-0000-4000-8000-000000000001"


async def documents(session, party_id) -> list[core_api.PartyDocument]:
    return [core_api.PartyDocument("pruef.order", uuid.UUID(DOC_ID), "Auftrag", number="AB-1")]


async def load(session, ids) -> list[core_api.FlowDoc]:
    doc = core_api.FlowDoc("pruef.order", uuid.UUID(DOC_ID), "Auftrag", "/pruef/1", number="AB-1")
    return [doc] if doc.id in ids else []


class PruefModul(AuvoModule):
    manifest = ModuleManifest(id="pruef", name="Prüfung", version="0.1.0", depends=["posteingang"])

    def register(self, ctx: ModuleContext) -> None:
        ctx.add_router(router)
        ctx.add_flow_kind("order", load, permission="posteingang.read", group="sales")
        ctx.add_party_documents("orders", documents, permission="posteingang.read")


@pytest.fixture
def module_candidates():
    return [
        ("posteingang", lambda: PosteingangModul),
        ("pruef", lambda: PruefModul),
    ]
