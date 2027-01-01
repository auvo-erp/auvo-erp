"""Fachlogik Märkte: Zugang, Verkäufe übernehmen, Zuordnung zu Artikeln."""

import uuid
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from auvo_erp import core_api
from auvo_erp_artikel import public as artikel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from . import pos
from .models import SECRET_PURPOSE, Market, PosAccount, PosGroupVariant, PosProduct, Sale, SaleLine

TZ = ZoneInfo("Europe/Berlin")
# So lange nach dem letzten Tag gehören Erstattungen noch zum Markt
REFUND_DAYS = 90
ONE_DAY = timedelta(days=1)


class MarketError(Exception):
    """Fachlicher Fehler mit deutscher Meldung für die Oberfläche."""


def now() -> datetime:
    return datetime.now(UTC)


def midnight(day: date) -> datetime:
    return datetime.combine(day, time.min, TZ)


def day_of(moment: datetime) -> date:
    return moment.astimezone(TZ).date()


async def account(session: AsyncSession) -> PosAccount | None:
    return await session.scalar(select(PosAccount))


async def access(session: AsyncSession, settings) -> str:
    """Kurzlebiger Zugang zu PayPal POS."""
    row = await account(session)
    if row is None:
        raise MarketError("PayPal POS ist noch nicht verbunden")
    key = core_api.decrypt_text(settings, SECRET_PURPOSE, row.key_encrypted)
    return await pos.token(row.client_id, key)


async def match_item(
    session: AsyncSession, line: pos.PosLine, products: dict[str, uuid.UUID]
) -> uuid.UUID | None:
    """Artikel über das vom ERP angelegte Produkt der App (`products`: Variante → Artikel),
    sonst über die Artikelnummer (SKU) oder die EAN. Ein Grundartikel mit Varianten
    zählt nicht: Welche Größe verkauft wurde, ist dann offen."""
    known = products.get(line.variant_uuid or "")
    if known is not None and await artikel.get_item(session, known) is not None:
        return known
    item = await artikel.item_by_number(session, line.sku) or await artikel.match_ean(
        session, line.barcode
    )
    if item is None:
        return None
    if item.parent_id is None and await artikel.variants_of(session, item.id):
        return None
    return item.id


async def fetch(session: AsyncSession, settings, market: Market) -> tuple[int, str | None]:
    """Neue Verkäufe der Markttage holen, dazu spätere Erstattungen dieser Verkäufe. Schon
    übernommene bleiben unberührt, auch ihre Zuordnung. Rückgabe: Zahl der neuen und ein
    Hinweis, wenn die Gebühren fehlen."""
    start = midnight(market.date_from)
    end = midnight(market.date_to + timedelta(days=1))
    if start > now():
        raise MarketError("Der Markt hat noch nicht begonnen")
    token = await access(session, settings)
    until = end + timedelta(days=REFUND_DAYS)
    found = await pos.sales(token, start, until)
    known = {
        external: market_id
        for external, market_id in await session.execute(select(Sale.external_id, Sale.market_id))
    }
    own = {e for e, m in known.items() if m == market.id}
    products = {
        variant: item_id
        for variant, item_id in await session.execute(
            select(PosProduct.variant_uuid, PosProduct.item_id).where(
                PosProduct.item_id.is_not(None)
            )
        )
    } | {
        variant: item_id
        for variant, item_id in await session.execute(
            select(PosGroupVariant.variant_uuid, PosGroupVariant.item_id)
        )
    }
    await _backfill(session, market, found)
    added = 0
    for s in sorted(found, key=lambda s: s.sold_at):
        if s.external_id in known:
            continue
        if s.refunds_id in known and s.refunds_id not in own:
            continue  # Erstattung zu einem anderen Markt
        if s.sold_at >= end and s.refunds_id not in own:
            continue
        lines = []
        for i, line in enumerate(s.lines):
            item_id = await match_item(session, line, products)
            lines.append(
                SaleLine(
                    position=i,
                    name=line.name,
                    comment=line.comment,
                    sku=line.sku,
                    barcode=line.barcode,
                    variant_uuid=line.variant_uuid,
                    quantity=line.quantity,
                    amount=line.amount,
                    assignment="item" if item_id else "open",
                    item_id=item_id,
                    tax_rate=line.tax_rate,
                )
            )
        session.add(
            Sale(
                market_id=market.id,
                external_id=s.external_id,
                number=s.number,
                sold_at=s.sold_at,
                amount=s.amount,
                cash=s.cash,
                card=s.card,
                other=s.other,
                refund=s.refund,
                payment_ids=s.payment_ids,
                lines=lines,
            )
        )
        own.add(s.external_id)
        added += 1
    market.fetched_at = now()
    await session.flush()
    try:
        await _fees(session, market, await pos.fees(token, start, min(until, now())))
    except pos.PosError as exc:
        return added, f"Die Gebühren fehlen noch: {exc}"
    return added, None


async def _backfill(session: AsyncSession, market: Market, found: list[pos.PosSale]) -> None:
    """Steuersatz und Zahlungen bei Verkäufen nachtragen, die vor 0.81 übernommen wurden."""
    by_id = {s.external_id: s for s in found}
    for sale in await session.scalars(
        select(Sale)
        .where(Sale.market_id == market.id, Sale.payment_ids.is_(None))
        .options(selectinload(Sale.lines))
    ):
        if (new := by_id.get(sale.external_id)) is None:
            continue
        sale.payment_ids = new.payment_ids
        for line, fresh in zip(sale.lines, new.lines, strict=False):
            line.tax_rate = fresh.tax_rate


async def _fees(session: AsyncSession, market: Market, fees: dict[str, Decimal]) -> None:
    for sale in await session.scalars(
        select(Sale).where(Sale.market_id == market.id, Sale.card != 0)
    ):
        known = [fees[p] for p in sale.payment_ids or () if p in fees]
        if known:
            sale.fee = sum(known)
    await session.flush()
