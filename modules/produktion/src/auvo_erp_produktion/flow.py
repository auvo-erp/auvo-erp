"""Produktionsaufträge im Belegfluss (seit 0.75)."""

from auvo_erp import core_api
from sqlalchemy import select

from .models import ProductionOrder
from .search import STATUS

KIND = "produktion.order"
ORDER = "auftraege.order"
TONE = {"running": "info", "done": "good", "cancelled": "cancelled"}


async def load(session, ids) -> list[core_api.FlowDoc]:
    rows = await session.scalars(select(ProductionOrder).where(ProductionOrder.id.in_(ids)))
    return [
        core_api.FlowDoc(
            kind=KIND,
            id=x.id,
            label="Produktionsauftrag",
            path=f"/produktion/{x.id}",
            number=x.number,
            subtitle=x.product_name,
            day=x.start_date or x.due_date,
            status=STATUS[x.status],
            tone=TONE.get(x.status, "neutral"),
            state=x.status,
            void=x.status == "cancelled",
        )
        for x in rows
    ]


async def up(session, refs) -> set:
    rows = await session.scalars(
        select(ProductionOrder.external_order_id).where(
            ProductionOrder.id.in_(refs.get(KIND, ())),
            ProductionOrder.external_order_id.is_not(None),
        )
    )
    return {(ORDER, i) for i in rows}


async def down(session, refs) -> set:
    rows = await session.scalars(
        select(ProductionOrder.id).where(ProductionOrder.external_order_id.in_(refs.get(ORDER, ())))
    )
    return {(KIND, i) for i in rows}
