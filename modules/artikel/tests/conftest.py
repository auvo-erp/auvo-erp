"""Tests mit dem Plugin des Kerns: echte Testdatenbank, Mandant, angemeldeter Admin.

Zusätzlich lädt `api` ein kleines Prüfmodul, das die Schnittstelle `auvo_erp_artikel.public`
über Routen erreichbar macht (so wie Angebote oder Rechnungen sie nutzen würden).
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest
from auvo_erp import core_api
from auvo_erp.modules import AuvoModule, ModuleContext, ModuleManifest
from fastapi import APIRouter

from auvo_erp_artikel import ArtikelModul, public

pytest_plugins = ["auvo_erp.testing"]

router = APIRouter(dependencies=[core_api.require("artikel.read")])


@router.get("/search")
async def search(session: core_api.Session, q: str = "") -> list[dict]:
    return [
        {"number": i.number, "name": i.display_name, "unit": i.unit_label}
        for i in await public.search_items(session, q)
    ]


@router.get("/item/{item_id}")
async def item(item_id: uuid.UUID, session: core_api.Session) -> dict | None:
    info = await public.get_item(session, item_id)
    return None if info is None else {"number": info.number, "name": info.display_name}


@router.post("/prices")
async def prices(lines: list[tuple[uuid.UUID, Decimal]], session: core_api.Session) -> list:
    return [str(p) for p in await public.line_prices(session, lines)]


@router.get("/match")
async def match(
    session: core_api.Session, party_id: uuid.UUID, number: str = "", ean: str = ""
) -> dict:
    by_number = await public.match_supplier_item(session, party_id, number)
    by_ean = await public.match_ean(session, ean)
    return {
        "number": by_number.number if by_number else None,
        "ean": by_ean.number if by_ean else None,
    }


@router.post("/learn")
async def learn(
    session: core_api.Session,
    item_id: uuid.UUID,
    party_id: uuid.UUID,
    number: str | None = None,
    price: Decimal | None = None,
    day: date | None = None,
) -> None:
    await public.learn_supplier_item(
        session,
        item_id=item_id,
        party_id=party_id,
        supplier_number=number,
        price_net=price,
        price_date=day,
    )
    await session.commit()


@router.get("/products")
async def products(
    session: core_api.Session,
    q: str = "",
    category_id: uuid.UUID | None = None,
    parent_id: uuid.UUID | None = None,
) -> dict:
    items, total = await public.list_products(
        session, q=q, category_id=category_id, parent_id=parent_id
    )
    return {
        "total": total,
        "items": [
            {
                "number": i.number,
                "name": i.display_name,
                "category_id": str(i.category_id) if i.category_id else None,
                "purchase_price_net": str(i.purchase_price_net)
                if i.purchase_price_net is not None
                else None,
            }
            for i in items
        ],
        "categories": [c.name for c in await public.categories(session)],
    }


@router.get("/suppliers")
async def suppliers_of(session: core_api.Session, item_id: uuid.UUID) -> list[dict]:
    found = await public.suppliers_for(session, [item_id])
    return [
        {"number": x.supplier_number, "price": str(x.last_price_net), "item_id": str(x.item_id)}
        for x in found[item_id]
    ]


class PruefModul(AuvoModule):
    manifest = ModuleManifest(id="pruef", name="Prüfung", version="0.1.0", depends=["artikel"])

    def register(self, ctx: ModuleContext) -> None:
        ctx.add_router(router)


@pytest.fixture
def module_candidates():
    """Diese Module laden `api` und `anon` (zusätzlich zum Kern)."""
    return [("artikel", lambda: ArtikelModul), ("pruef", lambda: PruefModul)]
