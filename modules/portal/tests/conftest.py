"""Tests mit dem Plugin des Kerns. Ein kleines Prüfmodul stellt einen Vorgang ins Portal, so wie
es Aufträge mit der Freigabe tun."""

import uuid
from datetime import UTC, datetime

import pytest
from auvo_erp import core_api
from auvo_erp.modules import AuvoModule, ModuleContext, ModuleManifest
from auvo_erp.portal import create_app
from auvo_erp.testing import CSRF, make_app, settings_for
from fastapi import APIRouter, Request
from fastapi.testclient import TestClient

from auvo_erp_portal import PortalModul, public
from auvo_erp_portal.api import FAILURES

pytest_plugins = ["auvo_erp.testing"]

KIND = "vorgang.test"
PDF = public.PortalFile(uuid.UUID(int=1), "Entwurf ü.pdf", "application/pdf", 8)
HTML = public.PortalFile(uuid.UUID(int=2), "seite.html", "text/html", 8)
ANSWERS: dict[uuid.UUID, public.PortalResult] = {}
GONE: set[uuid.UUID] = set()
OWNERS: dict[uuid.UUID, uuid.UUID] = {}  # Vorgang → Kunde, für die Übersicht

router = APIRouter()


class Handler:
    async def load(self, session, target_id):
        if target_id in GONE:
            return None
        result = ANSWERS.get(target_id)
        return public.PortalItem(
            title="Prüfung",
            reference="Vorgang 1",
            message="Bitte ansehen",
            files=[PDF, HTML],
            actions=()
            if result
            else (
                public.PortalAction("ja", "Ja", primary=True),
                public.PortalAction("nein", "Nein", comment="required"),
            ),
            result=result,
        )

    async def overview(self, session, party_ids, *, target_id=None):
        return [
            public.PortalEntry(id=t, party_id=p, group="Angebote", title="Vorgang")
            for t, p in OWNERS.items()
            if p in party_ids and target_id in (None, t)
        ]

    async def read_file(self, session, settings, target_id, file_id):
        found = next((f for f in (PDF, HTML) if f.id == file_id), None)
        return (found, b"%PDF-1.7") if found else None

    async def answer(self, session, settings, target_id, *, action, name, comment, email=None):
        if name == "Zu spät":
            raise ValueError("Leider schon beantwortet")
        ANSWERS[target_id] = public.PortalResult(
            action, action == "ja", name, datetime.now(UTC), comment
        )


@router.post("/link/{party_id}")
async def make_link(party_id: uuid.UUID, request: Request, session: core_api.Session) -> dict:
    target = uuid.uuid4()
    url = await public.create_link(
        session,
        request.app.state.settings,
        kind=KIND,
        target_id=target,
        party_id=party_id,
        sent_to="kunde@example.com",
    )
    await session.commit()
    return {"url": url, "target": str(target)}


@router.post("/revoke/{target_id}")
async def revoke(target_id: uuid.UUID, session: core_api.Session) -> None:
    await public.revoke_links(session, KIND, target_id)
    await session.commit()


class VorgangModul(AuvoModule):
    manifest = ModuleManifest(id="vorgang", name="Prüfung", version="0.1.0", depends=["portal"])

    def register(self, ctx: ModuleContext) -> None:
        ctx.add_router(router)
        public.register_kind(KIND, Handler())


CANDIDATES = [("portal", lambda: PortalModul), ("vorgang", lambda: VorgangModul)]
URL = "https://kunden.example.com"


@pytest.fixture
def api(db_url, admin_id):
    from auvo_erp.testing import login

    with TestClient(make_app(db_url, CANDIDATES, portal_url=URL), headers=CSRF) as client:
        login(client)
        yield client


@pytest.fixture
def portal(db_url):
    """Der eigene Prozess des Portals, ohne Anmeldung."""
    FAILURES.clear()
    ANSWERS.clear()
    GONE.clear()
    OWNERS.clear()
    app = create_app(settings_for(db_url, portal_url=URL), CANDIDATES)
    with TestClient(app, headers=CSRF) as client:
        yield client
