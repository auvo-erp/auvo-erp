"""Öffentliche Schnittstelle für andere Module (seit 0.74). Nur lesend."""

import uuid
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from . import costs, sales

__all__ = ["MaterialInfo", "material_of"]


@dataclass(frozen=True)
class MaterialInfo:
    gross: bool  # Kleinunternehmer: brutto, sonst netto
    total: Decimal  # Material mit anteiligem Versand
    estimated: bool  # noch nicht alles laut Rechnung
    missing_prices: int  # Positionen ohne bekannten Preis, zählen nicht mit


async def material_of(session: AsyncSession, sales_order_id: uuid.UUID) -> MaterialInfo | None:
    """Material eines Kundenauftrags wie im Tab „Einkauf“; None ohne Auftrag."""
    orders = await sales.api(session)
    info = await orders.get_order(session, sales_order_id) if orders else None
    if info is None:
        return None
    found = await costs.of_sales_order(session, info)
    return MaterialInfo(
        gross=found.gross,
        total=found.total,
        estimated=any(r.source != "invoice" for r in found.rows),
        missing_prices=sum(r.amount is None for r in found.rows),
    )
