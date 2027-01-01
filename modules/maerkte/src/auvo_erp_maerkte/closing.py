"""Abschluss: Kassenabgleich je Tag, Abbuchung vom Lager, Ergebnis des Markts."""

import uuid
from collections import defaultdict
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from auvo_erp import core_api
from auvo_erp_artikel import public as artikel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from . import assortment, deposits, service
from .models import Closing, Market, Sale, SaleLine
from .schemas import ClosingDay, ClosingOut, MarketResult, StockState

ZERO = Decimal("0.00")
CENT = Decimal("0.01")
STOCK_SOURCE = "maerkte.market"


async def sales_of(session: AsyncSession, market_id: uuid.UUID) -> list[Sale]:
    return list(
        await session.scalars(
            select(Sale)
            .where(Sale.market_id == market_id)
            .options(selectinload(Sale.lines))
            .order_by(Sale.sold_at)
        )
    )


def cash_by_day(sales: list[Sale]) -> dict[date, Decimal]:
    out: dict[date, Decimal] = defaultdict(lambda: ZERO)
    for s in sales:
        out[service.day_of(s.sold_at)] += s.cash
    return out


def expected(row: Closing) -> Decimal:
    return row.opening + row.cash_sales + row.paid_in - row.paid_out


async def find(session: AsyncSession, market_id: uuid.UUID, day: date) -> Closing | None:
    return await session.scalar(
        select(Closing).where(Closing.market_id == market_id, Closing.day == day)
    )


async def days(session: AsyncSession, market: Market, sales: list[Sale]) -> list[ClosingDay]:
    """Markttage und weitere Tage mit Barbewegung (Erstattung nach dem Markt)."""
    cash = cash_by_day(sales)
    saved = {
        c.day: c
        for c in await session.scalars(select(Closing).where(Closing.market_id == market.id))
    }
    span = (market.date_to - market.date_from).days + 1
    all_days = {market.date_from + timedelta(days=i) for i in range(span)}
    all_days |= {d for d, amount in cash.items() if amount} | set(saved)
    out = []
    for day in sorted(all_days):
        c = saved.get(day)
        out.append(
            ClosingDay(
                day=day,
                cash_sales=cash[day],
                saved=ClosingOut(
                    opening=c.opening,
                    cash_sales=c.cash_sales,
                    paid_in=c.paid_in,
                    paid_out=c.paid_out,
                    counted=c.counted,
                    note=c.note,
                    expected=expected(c),
                    difference=c.counted - expected(c),
                )
                if c
                else None,
            )
        )
    return out


# ---------- Lager ----------


async def _stock_lines(
    session: AsyncSession, api, sales: list[Sale]
) -> list[tuple[Sale, SaleLine]]:
    """Zeilen mit einem Artikel, dessen Bestand das Lager führt."""
    rows = [(s, x) for s in sales for x in s.lines if x.item_id is not None]
    items = {i: await artikel.get_item(session, i) for i in {x.item_id for _, x in rows}}
    ids = [i for i, info in items.items() if info is not None and info.kind == "product"]
    stock = await api.stock(session, ids) if ids else {}
    return [(s, x) for s, x in rows if x.item_id in stock and stock[x.item_id].tracked]


async def stock_state(session: AsyncSession, sales: list[Sale]) -> StockState:
    booked = sum(x.stock_booked for s in sales for x in s.lines)
    api = await assortment.stock_api(session)
    if api is None:
        return StockState(active=False, pending=0, booked=booked)
    rows = await _stock_lines(session, api, sales)
    return StockState(active=True, pending=sum(not x.stock_booked for _, x in rows), booked=booked)


async def _move(session, api, market: Market, rows, sign: int, reason: str, user_id) -> None:
    """Eine Bewegung je Artikel und Verkaufstag."""
    sums: dict[tuple[uuid.UUID, date], Decimal] = defaultdict(Decimal)
    for sale, line in rows:
        sums[line.item_id, service.day_of(sale.sold_at)] += line.quantity
    for (item_id, day), quantity in sorted(sums.items(), key=lambda r: (r[0][1], str(r[0][0]))):
        if quantity:
            await api.book_movement(
                session,
                item_id=item_id,
                quantity=sign * quantity,
                kind="issue",
                movement_date=day,
                reason=reason,
                source=STOCK_SOURCE,
                source_id=market.id,
                source_label=market.name,
                user_id=user_id,
            )


async def book_stock(session: AsyncSession, market: Market, user_id: uuid.UUID) -> None:
    """Noch nicht gebuchte Verkäufe abbuchen (Erstattungen kommen zurück)."""
    api = await assortment.stock_api(session)
    if api is None:
        raise service.MarketError("Das Modul Lager ist nicht aktiv")
    found = await _stock_lines(session, api, await sales_of(session, market.id))
    rows = [(s, x) for s, x in found if not x.stock_booked]
    if not rows:
        raise service.MarketError("Es gibt nichts abzubuchen")
    try:
        await _move(session, api, market, rows, -1, "Verkauf am Markt", user_id)
    except (ValueError, LookupError) as exc:
        raise service.MarketError(f"Abbuchen nicht möglich: {exc}") from exc
    for _, line in rows:
        line.stock_booked = True


async def undo_stock(session: AsyncSession, market: Market, user_id: uuid.UUID) -> None:
    api = await assortment.stock_api(session)
    if api is None:
        raise service.MarketError("Das Modul Lager ist nicht aktiv")
    sales = await sales_of(session, market.id)
    rows = [(s, x) for s in sales for x in s.lines if x.stock_booked]
    try:
        await _move(session, api, market, rows, 1, "Verkauf am Markt zurückgenommen", user_id)
    except (ValueError, LookupError) as exc:
        raise service.MarketError(f"Zurücknehmen nicht möglich: {exc}") from exc
    for _, line in rows:
        line.stock_booked = False


# ---------- Ergebnis ----------


async def result(session: AsyncSession, market: Market, sales: list[Sale]) -> MarketResult:
    """Was der Markt gebracht hat: Umsatz abzüglich Wareneinsatz, Gebühren und Standgebühr.
    Kleinunternehmer rechnen brutto, sonst alles ohne Umsatzsteuer."""
    company = await core_api.company(session)
    small = bool(company and company.small_business)
    lines = [x for s in sales for x in s.lines]
    live = await deposits.payments(session, lines)
    revenue = deposit = goods = ZERO
    unpriced: set[uuid.UUID] = set()
    items: dict[uuid.UUID, artikel.ItemInfo | None] = {}
    for x in lines:
        if x.payment_id in live:
            deposit += x.amount
            continue
        rate = Decimal(0) if small else (x.tax_rate or Decimal(0))
        revenue += x.amount * 100 / (100 + rate)
        if x.item_id is None:
            continue
        if x.item_id not in items:
            items[x.item_id] = await artikel.get_item(session, x.item_id)
        item = items[x.item_id]
        if item is None or item.purchase_price_net is None:
            unpriced.add(x.item_id)
            continue
        factor = 1 + item.tax_rate / 100 if small else Decimal(1)
        goods += x.quantity * item.purchase_price_net * factor
    fees = sum((s.fee for s in sales if s.fee is not None), ZERO)
    booth = market.booth_fee or ZERO
    revenue, goods = (v.quantize(CENT, ROUND_HALF_UP) for v in (revenue, goods))
    return MarketResult(
        small_business=small,
        revenue=revenue,
        deposits=deposit,
        goods=goods,
        fees=fees,
        booth_fee=booth,
        profit=revenue - goods - fees - booth,
        fees_missing=sum(bool(s.card) and s.fee is None for s in sales),
        without_item=sum(x.item_id is None and x.payment_id not in live for x in lines),
        without_price=len(unpriced),
    )
