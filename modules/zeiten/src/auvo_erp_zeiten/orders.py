"""Anbindung an die Module Aufträge und Bestellungen (optional): Bezug, Ergebnis je Auftrag."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from auvo_erp import core_api
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .models import OrderPlan, TimeEntry

try:
    from auvo_erp_auftraege import public as _orders
except ImportError:  # Modul Aufträge nicht installiert
    _orders = None

try:
    from auvo_erp_bestellungen import public as _purchases
except ImportError:  # Modul Bestellungen nicht installiert
    _purchases = None

CENT = Decimal("0.01")


def installed() -> bool:
    return _orders is not None


async def api(session: AsyncSession, auth):
    """Schnittstelle der Aufträge, wenn aktiv und der Benutzer sie ansehen darf."""
    if (
        _orders is None
        or not core_api.has_permission(auth, "auftraege.read")
        or not await core_api.module_active(session, "auftraege")
    ):
        return None
    return _orders


async def by_id(session: AsyncSession, auth, ids: list[uuid.UUID]) -> dict:
    """Aufträge (`OrderInfo` ohne Positionen) zu diesen IDs; ohne Recht oder Modul leer."""
    orders = await api(session, auth) if ids else None
    if orders is None:
        return {}
    return {o.id: o for o in await orders.list_orders(session, ids=ids, limit=None)}


def _cent(value: Decimal) -> Decimal:
    return value.quantize(CENT, ROUND_HALF_UP)


@dataclass
class Result:
    """Was ein Auftrag gebracht hat. Kleinunternehmer brutto, sonst netto."""

    gross: bool
    value: Decimal
    minutes: int
    planned: int | None
    # None: Modul Bestellungen nicht aktiv oder kein Recht
    material: Decimal | None
    material_estimated: bool
    missing_prices: int
    # None: kein Stundensatz eingestellt
    labor: Decimal | None

    @property
    def rest(self) -> Decimal:
        """Nach Material, vor Arbeitszeit."""
        return self.value - (self.material or 0)

    @property
    def profit(self) -> Decimal | None:
        return self.rest - self.labor if self.labor is not None and self.minutes else None

    @property
    def per_hour(self) -> Decimal | None:
        return _cent(self.rest * 60 / self.minutes) if self.minutes else None


async def results(
    session: AsyncSession, auth, orders: Sequence, rate: Decimal | None
) -> dict[uuid.UUID, Result]:
    """Ergebnis je Auftrag; `orders`: `OrderInfo`, `rate`: aktueller Stundensatz."""
    ids = [o.id for o in orders]
    cost = func.sum(TimeEntry.minutes * func.coalesce(TimeEntry.hourly_rate, rate)) / 60
    # ohne aktuellen Satz fehlt der Betrag, sobald eine Zeit keinen eigenen hat
    unknown = func.count().filter(func.coalesce(TimeEntry.hourly_rate, rate).is_(None))
    rows = await session.execute(
        select(TimeEntry.order_id, func.sum(TimeEntry.minutes), cost, unknown)
        .where(TimeEntry.order_id.in_(ids), TimeEntry.minutes.is_not(None))
        .group_by(TimeEntry.order_id)
    )
    worked = {i: (minutes, None if n else _cent(amount)) for i, minutes, amount, n in rows.all()}
    plans = dict(
        (
            await session.execute(
                select(OrderPlan.order_id, OrderPlan.minutes).where(OrderPlan.order_id.in_(ids))
            )
        ).all()
    )
    purchases = None
    if (
        _purchases is not None
        and core_api.has_permission(auth, "bestellungen.read")
        and await core_api.module_active(session, "bestellungen")
    ):
        purchases = _purchases
    found = {}
    for o in orders:
        minutes, labor = worked.get(o.id, (0, Decimal(0) if rate is not None else None))
        material = await purchases.material_of(session, o.id) if purchases else None
        found[o.id] = Result(
            gross=o.small_business,
            value=o.total_gross if o.small_business else o.total_net,
            minutes=minutes,
            planned=plans.get(o.id),
            material=material.total if material else None,
            material_estimated=material.estimated if material else False,
            missing_prices=material.missing_prices if material else 0,
            labor=labor,
        )
    return found


class OrderHook:
    """Haken der Aufträge: Kunde nachziehen, beim Abschluss an die laufende Uhr erinnern."""

    async def order_changed(
        self, session: AsyncSession, order, *, event: str, new_delivery_note: bool
    ) -> Sequence[str]:
        entries = TimeEntry.order_id == order.id
        if event == "deleted":
            await session.execute(update(TimeEntry).where(entries).values(order_id=None))
            await session.execute(delete(OrderPlan).where(OrderPlan.order_id == order.id))
        elif event == "updated":
            await session.execute(
                update(TimeEntry)
                .where(entries, TimeEntry.party_id.is_distinct_from(order.party_id))
                .values(party_id=order.party_id)
            )
        elif event == "status" and order.status in ("done", "cancelled"):
            if await session.scalar(
                select(TimeEntry.id).where(entries, TimeEntry.minutes.is_(None)).limit(1)
            ):
                return ["Für diesen Auftrag läuft noch die Stoppuhr"]
        return []
