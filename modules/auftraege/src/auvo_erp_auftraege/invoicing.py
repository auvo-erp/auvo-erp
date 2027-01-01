"""Abrechnung in Teilen (seit 0.100): Was ist von einem Auftrag berechnet, was noch offen?

Die Mengen je Position (`OrderLine.invoiced`) setzt nur das Modul Rechnungen über
`public.set_invoiced_quantities`. Sind sie überall 0, gibt es keine Teilrechnung und alles gilt
wie bei einer Rechnung über den ganzen Auftrag."""

import uuid
from collections.abc import Iterable
from decimal import Decimal
from types import SimpleNamespace

from auvo_erp import core_api
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from . import service
from .deliveries import DeliveryState, load_states
from .models import Order, OrderLine

ZERO = Decimal(0)


def started(order: Order) -> bool:
    """Es gibt mindestens eine festgeschriebene Teilrechnung."""
    return any(ln.invoiced for ln in order.lines)


def target(order: Order, line: OrderLine, state: DeliveryState) -> Decimal:
    """Menge, die am Ende berechnet sein soll: die bestellte; entfällt der Rest, die gelieferte."""
    if line.kind not in service.PRICED:
        return ZERO
    dropped = order.rest == "dropped" and state.numbered
    return state.delivered(line) if dropped else Decimal(line.quantity)


def left(order: Order, line: OrderLine, state: DeliveryState) -> Decimal:
    """Noch zu berechnen; negativ bei Positionen mit negativer Menge (Rücknahme)."""
    goal = target(order, line, state)
    rest = goal - (line.invoiced or ZERO)
    return rest if rest * goal > 0 else ZERO


def settle(order: Order, state: DeliveryState) -> None:
    """`invoiced_at` an die berechneten Mengen anpassen (nur mit Teilrechnungen)."""
    if not started(order):
        return
    complete = not any(left(order, ln, state) for ln in order.lines)
    if complete and order.invoiced_at is None:
        order.invoiced_at = service.now()
    elif not complete:
        order.invoiced_at = None


def open_net(order: Order, state: DeliveryState) -> Decimal:
    """Netto, das noch nicht berechnet ist."""
    lines = [
        SimpleNamespace(
            kind=ln.kind,
            quantity=left(order, ln, state),
            unit_price_gross=ln.unit_price_gross,
            discount_percent=ln.discount_percent,
            tax_rate=ln.tax_rate,
            is_service=ln.is_service,
        )
        for ln in order.lines
    ]
    return core_api.compute_totals(
        lines,
        order.discount_percent,
        small_business=order.small_business,
        tax_case=order.tax_case,
    ).total_net


async def partly(session: AsyncSession, ids: Iterable[uuid.UUID]) -> set[uuid.UUID]:
    """Aufträge mit Teilrechnungen, die noch nicht ganz abgerechnet sind."""
    return set(
        await session.scalars(
            select(OrderLine.order_id)
            .join(Order, Order.id == OrderLine.order_id)
            .where(
                OrderLine.order_id.in_(list(ids)),
                OrderLine.invoiced != 0,
                Order.invoiced_at.is_(None),
            )
            .distinct()
        )
    )


async def open_nets(session: AsyncSession, *conditions) -> dict[uuid.UUID, tuple[Decimal, Decimal]]:
    """Je teilweise abgerechnetem Auftrag: Netto des Auftrags und davon noch offen."""
    orders = list(
        await session.scalars(
            select(Order)
            .where(
                *conditions,
                Order.invoiced_at.is_(None),
                Order.id.in_(select(OrderLine.order_id).where(OrderLine.invoiced != 0)),
            )
            .options(selectinload(Order.lines))
        )
    )
    states = await load_states(session, [o.id for o in orders])
    return {o.id: (o.total_net, open_net(o, states[o.id])) for o in orders}
