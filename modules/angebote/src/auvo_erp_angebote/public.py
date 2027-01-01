"""Öffentliche Schnittstelle für andere Module (z. B. Aufträge aus angenommenen Angeboten).

Stabil innerhalb einer Hauptversion. Beträge brutto, Steuer herausgerechnet.
"""

import uuid
from collections.abc import Collection
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from .hooks import QuoteHook, notify, register_quote_hook, unregister_quote_hook
from .models import Quote

__all__ = [
    "accepted_quotes",
    "QuoteHook",
    "QuoteInfo",
    "QuoteLineInfo",
    "accept_quote",
    "get_quote",
    "quotes_for_party",
    "register_quote_hook",
    "unregister_quote_hook",
]


@dataclass(frozen=True)
class QuoteLineInfo:
    position: int
    kind: str  # item | free | text | heading | subtotal
    item_id: uuid.UUID | None
    item_number: str | None
    name: str | None
    description: str | None
    quantity: Decimal
    unit: str | None
    unit_price_gross: Decimal
    discount_percent: Decimal
    tax_rate: Decimal
    total_gross: Decimal | None
    is_service: bool = False  # seit 0.96


@dataclass(frozen=True)
class QuoteInfo:
    id: uuid.UUID
    number: str | None  # None bei Entwürfen
    status: str  # draft | open | accepted | declined | replaced
    version: int
    party_id: uuid.UUID
    contact_id: uuid.UUID | None
    quote_date: date
    valid_until: date
    subject: str | None
    discount_percent: Decimal
    total_gross: Decimal
    total_net: Decimal
    total_vat: Decimal
    small_business: bool
    pdf_file_id: uuid.UUID | None
    lines: tuple[QuoteLineInfo, ...] = ()
    intro: str | None = None
    closing: str | None = None
    # ohne Umsatzsteuer (seit 0.96): eu | export | reverse | exempt (mit Grund); die
    # Einzelpreise bleiben brutto mit ihrem Satz, die Summen sind netto
    tax_case: str | None = None
    tax_reason: str | None = None


def _info(q: Quote, with_lines: bool) -> QuoteInfo:
    lines = tuple(
        QuoteLineInfo(
            position=ln.position,
            kind=ln.kind,
            item_id=ln.item_id,
            item_number=ln.item_number,
            name=ln.name,
            description=ln.description,
            quantity=ln.quantity,
            unit=ln.unit,
            unit_price_gross=ln.unit_price_gross,
            discount_percent=ln.discount_percent,
            tax_rate=ln.tax_rate,
            total_gross=ln.total_gross,
            is_service=ln.is_service,
        )
        for ln in (q.lines if with_lines else ())
    )
    return QuoteInfo(
        id=q.id,
        number=q.number,
        status=q.status,
        version=q.version,
        party_id=q.party_id,
        contact_id=q.contact_id,
        quote_date=q.quote_date,
        valid_until=q.valid_until,
        subject=q.subject,
        discount_percent=q.discount_percent,
        total_gross=q.total_gross,
        total_net=q.total_net,
        total_vat=q.total_vat,
        small_business=q.small_business,
        tax_case=q.tax_case,
        tax_reason=q.tax_reason,
        pdf_file_id=q.pdf_file_id,
        lines=lines,
        intro=q.intro,
        closing=q.closing,
    )


async def get_quote(session: AsyncSession, quote_id: uuid.UUID) -> QuoteInfo | None:
    """Angebot mit Positionen."""
    q = await session.scalar(
        select(Quote).where(Quote.id == quote_id).options(selectinload(Quote.lines))
    )
    return _info(q, with_lines=True) if q else None


async def quotes_for_party(
    session: AsyncSession, party_id: uuid.UUID, *, include_replaced: bool = False
) -> list[QuoteInfo]:
    """Angebote eines Kunden, neueste zuerst (ohne Positionen)."""
    stmt = select(Quote).where(Quote.party_id == party_id)
    if not include_replaced:
        stmt = stmt.where(Quote.status != "replaced")
    stmt = stmt.order_by(Quote.quote_date.desc(), Quote.created_at.desc())
    return [_info(q, with_lines=False) for q in await session.scalars(stmt)]


async def accept_quote(session: AsyncSession, quote_id: uuid.UUID) -> QuoteInfo:
    """Angebot als angenommen markieren, z. B. wenn daraus ein Auftrag entsteht. Erlaubt bei
    freigegebenen (auch abgelaufenen) und schon angenommenen Angeboten; sonst ValueError.
    Speichert nicht selbst (Transaktion des Aufrufers)."""
    q = await session.scalar(
        select(Quote).where(Quote.id == quote_id).options(selectinload(Quote.lines))
    )
    if q is None:
        raise LookupError(f"Angebot {quote_id} nicht gefunden")
    if q.status == "open":
        q.status = "accepted"
        q.decided_at = datetime.now(UTC)
        await notify(session, None, q, "accepted")
    elif q.status != "accepted":
        raise ValueError("Nur freigegebene Angebote können angenommen werden")
    return _info(q, with_lines=True)


async def accepted_quotes(
    session: AsyncSession,
    *,
    since: date | None = None,
    ids: Collection[uuid.UUID] | None = None,
) -> list[QuoteInfo]:
    """Angenommene Angebote, älteste zuerst (ohne Positionen; seit 0.75), z. B. für offene Enden."""
    stmt = select(Quote).where(Quote.status == "accepted")
    if since is not None:
        stmt = stmt.where(Quote.quote_date >= since)
    if ids is not None:
        stmt = stmt.where(Quote.id.in_(ids))
    stmt = stmt.order_by(Quote.quote_date, Quote.id)
    return [_info(q, with_lines=False) for q in await session.scalars(stmt)]
