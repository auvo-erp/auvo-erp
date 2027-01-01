"""Mandanten anlegen, Nummern vergeben, Mandant einer Datenbanksitzung festlegen."""

import uuid

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from .models import NumberRange, Tenant

# Startwerte der Nummernkreise eines neuen Mandanten
DEFAULT_RANGES = {"party": 10001}


@event.listens_for(Session, "after_begin")
def _bind_tenant(session: Session, _transaction, connection) -> None:
    """Zu Beginn jeder Transaktion den Mandanten für RLS setzen.

    `set_config(…, true)` gilt nur bis zum Ende der Transaktion; über den Ereignis-Hook
    gilt der Mandant auch nach einem Commit in derselben Anfrage weiter. Ohne Mandant
    wird der Wert geleert: dann sind mandantenbezogene Tabellen leer und nicht beschreibbar.
    """
    tenant_id = session.info.get("tenant_id")
    connection.execute(
        text("SELECT set_config('app.tenant_id', :t, true)"),
        {"t": str(tenant_id) if tenant_id else ""},
    )


def use_tenant(session: AsyncSession, tenant_id: uuid.UUID | None) -> None:
    """Mandanten einer Sitzung festlegen (gilt ab der nächsten Transaktion)."""
    session.info["tenant_id"] = tenant_id


async def set_tenant_now(session: AsyncSession, tenant_id: uuid.UUID) -> None:
    """Mandanten auch für die laufende Transaktion setzen."""
    use_tenant(session, tenant_id)
    await session.execute(
        text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)}
    )


async def create_tenant(session: AsyncSession, name: str, slug: str) -> Tenant:
    """Mandanten mit seinen Nummernkreisen anlegen (ohne Commit).

    Achtung: setzt den Mandanten der laufenden Transaktion auf den neuen Mandanten.
    """
    tenant = Tenant(name=name, slug=slug)
    session.add(tenant)
    await session.flush()
    await set_tenant_now(session, tenant.id)
    for key, start in DEFAULT_RANGES.items():
        session.add(NumberRange(tenant_id=tenant.id, key=key, next_value=start))
    await session.flush()
    from ..access.service import create_system_roles

    await create_system_roles(session)
    return tenant
