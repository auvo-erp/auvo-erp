"""Schnittstelle für andere Module (seit 0.81): Einnahmen und Gebühren der Märkte für die EÜR."""

import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from . import deposits, service
from .models import Market, Sale

__all__ = ["MarketCash", "MarketFee", "cash_payments", "card_fees", "open_points"]


@dataclass(frozen=True)
class MarketCash:
    """Einnahmen eines Tages zu einem Steuersatz (None: von der App nicht angegeben), brutto."""

    market_id: uuid.UUID
    market_name: str
    day: date
    tax_rate: Decimal | None
    amount: Decimal


@dataclass(frozen=True)
class MarketFee:
    """Gebühren für Kartenzahlungen eines Tages; PayPal behält sie bei der Auszahlung ein."""

    market_id: uuid.UUID
    market_name: str
    day: date
    amount: Decimal


async def _sales(session: AsyncSession, date_from: date, date_to: date) -> list[tuple[Sale, str]]:
    rows = await session.execute(
        select(Sale, Market.name)
        .join(Market, Market.id == Sale.market_id)
        .where(
            Sale.sold_at >= service.midnight(date_from),
            Sale.sold_at < service.midnight(date_to + service.ONE_DAY),
        )
        .options(selectinload(Sale.lines))
    )
    return [(s, name) for s, name in rows]


async def cash_payments(session: AsyncSession, date_from: date, date_to: date) -> list[MarketCash]:
    """Einnahmen am Tag des Verkaufs, Erstattungen negativ. Anzahlungen, die als Zahlung einer
    Rechnung eingetragen sind, zählen dort und fehlen hier."""
    rows = await _sales(session, date_from, date_to)
    live = await deposits.payments(session, (x for s, _ in rows for x in s.lines))
    sums: dict[tuple, Decimal] = defaultdict(Decimal)
    for sale, name in rows:
        for x in sale.lines:
            if x.payment_id not in live:
                sums[service.day_of(sale.sold_at), sale.market_id, name, x.tax_rate] += x.amount
    return [
        MarketCash(market_id, name, day, rate, amount)
        for (day, market_id, name, rate), amount in sorted(
            sums.items(), key=lambda r: (r[0][0], r[0][2], r[0][3] or 0)
        )
        if amount
    ]


async def card_fees(session: AsyncSession, date_from: date, date_to: date) -> list[MarketFee]:
    sums: dict[tuple, Decimal] = defaultdict(Decimal)
    for sale, name in await _sales(session, date_from, date_to):
        if sale.fee:
            sums[service.day_of(sale.sold_at), sale.market_id, name] += sale.fee
    return [
        MarketFee(market_id, name, day, amount)
        for (day, market_id, name), amount in sorted(sums.items(), key=lambda r: (r[0][0], r[0][2]))
        if amount
    ]


async def open_points(session: AsyncSession, date_from: date, date_to: date) -> list[str]:
    """Was den Zahlen des Zeitraums noch fehlt: nicht geholte Verkäufe, fehlende Gebühren."""
    out = []
    today = service.day_of(service.now())
    for m in await session.scalars(
        select(Market)
        .where(Market.date_from <= date_to, Market.date_to >= date_from, Market.date_to < today)
        .order_by(Market.date_from)
    ):
        if m.fetched_at is None or service.day_of(m.fetched_at) <= m.date_to:
            out.append(f"{m.name}: Verkäufe seit dem Ende des Markts nicht geholt")
    missing: dict[str, int] = defaultdict(int)
    for sale, name in await _sales(session, date_from, date_to):
        if sale.card and sale.fee is None:
            missing[name] += 1
    return out + [
        f"{name}: Gebühr zu {n} Kartenzahlung(en) noch nicht bekannt" for name, n in missing.items()
    ]
