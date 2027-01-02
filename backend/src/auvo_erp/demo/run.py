"""Beispieldaten anlegen: `auvo-erp demo-data`."""

from datetime import date

import httpx2
from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from ..access.service import grant_admin
from ..audit.models import AuditEntry
from ..audit.service import CLI_ACTOR, record
from ..auth.deps import CSRF_HEADER, CSRF_VALUE
from ..auth.models import Membership, User
from ..auth.service import set_password
from ..config import Settings
from ..main import create_app
from ..modules.tenant import set_module_active
from ..parties.models import Party
from ..tenants import Tenant
from ..tenants.service import set_tenant_now
from . import DONE, EMAIL, NAME, PASSWORD
from .story import MODULES, StoryError, tell


class DemoError(RuntimeError):
    pass


async def fill(
    sessionmaker: async_sessionmaker,
    settings: Settings,
    *,
    today: date | None = None,
    candidates=None,
) -> bool:
    """Leere Datenbank füllen. False, wenn die Beispieldaten schon da sind."""
    if not settings.demo:
        raise DemoError("Beispieldaten gibt es nur mit AUVO_DEMO=1 und eigener Datenbank")
    app = create_app(settings, candidates)
    async with sessionmaker() as session:
        session.info["audit_actor"] = CLI_ACTOR
        tenant_id = await session.scalar(select(Tenant.id).where(Tenant.slug == "standard"))
        if tenant_id is None:
            raise DemoError("Mandant „standard“ fehlt, zuerst auvo-erp migrate")
        await set_tenant_now(session, tenant_id)
        if await session.scalar(select(exists().where(AuditEntry.action == DONE))):
            return False
        if await session.scalar(select(exists().where(Party.id.is_not(None)))):
            raise DemoError(
                "Die Datenbank ist nicht leer. Brach ein früherer Lauf ab, die Datenbank löschen "
                "und neu beginnen"
            )
        for module in sorted(MODULES):
            await set_module_active(session, app.state.modules, module, True, confirm=True)
        user = await session.scalar(select(User).where(User.email == EMAIL))
        if user is None:
            user = User(email=EMAIL, display_name=NAME)
            session.add(user)
            await session.flush()
            session.add(Membership(tenant_id=tenant_id, user_id=user.id, accepted_at=func.now()))
        set_password(user, PASSWORD)
        await session.flush()
        await grant_admin(session, tenant_id, user.id)
        await session.commit()

    transport = httpx2.ASGITransport(app=app, client=("127.0.0.1", 0))
    async with (
        app.router.lifespan_context(app),
        httpx2.AsyncClient(
            transport=transport,
            base_url="https://localhost",
            headers={CSRF_HEADER: CSRF_VALUE},
            timeout=None,
        ) as client,
    ):
        r = await client.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD})
        if r.status_code != 200:
            raise DemoError(f"Anmeldung: {r.text}")
        try:
            await tell(client, today or date.today(), lambda text: print(f"… {text}", flush=True))
        except StoryError as exc:
            raise DemoError(str(exc)) from exc

    async with sessionmaker() as session:
        await set_tenant_now(session, tenant_id)
        record(
            session,
            tenant_id=tenant_id,
            category="data",
            action=DONE,
            summary="Beispieldaten angelegt",
            actor=CLI_ACTOR,
        )
        await session.commit()
    return True
