"""Öffentliche Schnittstelle für andere Module (seit 0.73). Nur lesend."""

import uuid
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import Completion, CompletionLine, ProductionOrder, ProductionOrderLine

__all__ = ["ProductionInfo", "production_for"]


@dataclass(frozen=True)
class ProductionInfo:
    id: uuid.UUID
    number: str
    status: str  # planned | running | done
    product_item_id: uuid.UUID
    quantity: Decimal  # geplant, bei erledigten: gefertigt
    # Material je Artikel: verbraucht laut Fertigmeldungen, für den Rest laut Stückliste
    materials: dict[uuid.UUID, Decimal]


async def production_for(
    session: AsyncSession, external_order_id: uuid.UUID
) -> list[ProductionInfo]:
    """Nicht stornierte Produktionsaufträge zu einem Kundenauftrag mit ihrem Material."""
    orders = (
        await session.scalars(
            select(ProductionOrder)
            .where(
                ProductionOrder.external_order_id == external_order_id,
                ProductionOrder.status != "cancelled",
            )
            .order_by(ProductionOrder.created_at)
        )
    ).all()
    result = []
    for o in orders:
        materials: dict[uuid.UUID, Decimal] = defaultdict(Decimal)
        used = await session.execute(
            select(CompletionLine.item_id, func.sum(CompletionLine.actual_quantity))
            .join(Completion, Completion.id == CompletionLine.completion_id)
            .where(
                Completion.order_id == o.id,
                Completion.cancelled_at.is_(None),
                CompletionLine.kind == "material",
                CompletionLine.item_id.is_not(None),
            )
            .group_by(CompletionLine.item_id)
        )
        for item_id, quantity in used.all():
            materials[item_id] += quantity
        rest = max(o.quantity - o.completed_quantity, Decimal(0)) if o.status != "done" else 0
        if rest and o.quantity:
            planned = await session.scalars(
                select(ProductionOrderLine).where(
                    ProductionOrderLine.order_id == o.id,
                    ProductionOrderLine.kind == "material",
                    ProductionOrderLine.item_id.is_not(None),
                )
            )
            for line in planned.all():
                materials[line.item_id] += line.required_quantity * rest / o.quantity
        quantity = o.completed_quantity if o.status == "done" else o.quantity
        result.append(
            ProductionInfo(o.id, o.number, o.status, o.product_item_id, quantity, dict(materials))
        )
    return result
