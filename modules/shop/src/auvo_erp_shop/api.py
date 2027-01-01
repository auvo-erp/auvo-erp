"""REST-API Shop: /api/shop/… – Verbindungen, Artikel-Zuordnungen, Bestellungen, Abgleich."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from auvo_erp import core_api
from auvo_erp_artikel import public as artikel
from auvo_erp_auftraege import public as auftraege
from fastapi import APIRouter, HTTPException, Query, Request, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, or_, select

from . import service
from .clients import ShopError
from .models import (
    SECRET_PURPOSE,
    ShopCategory,
    ShopConnection,
    ShopOrder,
    ShopProduct,
    ShopProductCategory,
)

READ = [core_api.require("shop.read")]
WRITE = [core_api.require("shop.write")]

router = APIRouter(tags=["Shop"])


def _unprocessable(message: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, message)


def _not_found(what: str) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, f"{what} nicht gefunden")


# ---------- Verbindungen ----------


class ConnectionIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    system: Literal["shopware", "prestashop", "shopify"]
    base_url: str = Field(min_length=3, max_length=500)
    client_id: str | None = Field(None, max_length=254)
    secret: str | None = Field(None, max_length=2000)  # leer: unverändert
    enabled: bool = True
    sales_channel_id: str | None = Field(None, max_length=64)
    orders_since: date | None = None

    @field_validator("base_url")
    @classmethod
    def _https(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        if not value.lower().startswith("https://"):
            raise ValueError("Die Adresse des Shops muss mit https:// beginnen")
        return value


class ConnectionOut(BaseModel):
    id: uuid.UUID
    name: str
    system: str
    base_url: str
    client_id: str | None
    has_secret: bool
    enabled: bool
    sales_channel_id: str | None
    orders_since: date | None
    last_sync_at: datetime | None
    last_error: str | None
    last_result: dict[str, int] | None
    products_linked: int = 0
    products_pending: int = 0
    products_unmatched: int = 0
    products_failed: int = 0
    orders_review: int = 0
    catalog: bool  # legt Artikel an (bisher nur Shopware)


async def _out(session, conn: ShopConnection) -> ConnectionOut:
    p = ShopProduct
    linked, pending, unmatched, failed = (
        await session.execute(
            select(
                func.count().filter(p.item_id.is_not(None), p.external_id.is_not(None)),
                func.count().filter(p.item_id.is_not(None), p.external_id.is_(None)),
                func.count().filter(p.item_id.is_(None)),
                func.count().filter(p.last_error.is_not(None)),
            ).where(p.connection_id == conn.id)
        )
    ).one()
    review = await session.scalar(
        select(func.count()).where(ShopOrder.connection_id == conn.id, ShopOrder.state == "review")
    )
    return ConnectionOut(
        id=conn.id,
        name=conn.name,
        system=conn.system,
        base_url=conn.base_url,
        client_id=conn.client_id,
        has_secret=bool(conn.secret_encrypted),
        enabled=conn.enabled,
        sales_channel_id=conn.sales_channel_id,
        orders_since=conn.orders_since,
        last_sync_at=conn.last_sync_at,
        last_error=conn.last_error,
        last_result=conn.last_result,
        products_linked=linked,
        products_pending=pending,
        products_unmatched=unmatched,
        products_failed=failed,
        orders_review=review or 0,
        catalog=conn.system == "shopware",
    )


async def _connection(session, conn_id: uuid.UUID) -> ShopConnection:
    conn = await session.get(ShopConnection, conn_id)
    if conn is None:
        raise _not_found("Verbindung")
    return conn


@router.get("/connections", response_model=list[ConnectionOut], dependencies=READ)
async def list_connections(session: core_api.Session) -> list[ConnectionOut]:
    conns = (await session.scalars(select(ShopConnection).order_by(ShopConnection.name))).all()
    return [await _out(session, c) for c in conns]


def _apply(conn: ShopConnection, data: ConnectionIn, settings) -> None:
    conn.name = data.name.strip()
    conn.system = data.system
    conn.base_url = data.base_url
    conn.client_id = (data.client_id or "").strip() or None
    conn.enabled = data.enabled
    conn.sales_channel_id = data.sales_channel_id or None
    conn.orders_since = data.orders_since
    if data.secret:
        conn.secret_encrypted = core_api.encrypt_text(settings, SECRET_PURPOSE, data.secret)


@router.post(
    "/connections",
    response_model=ConnectionOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=WRITE,
)
async def create_connection(
    data: ConnectionIn, request: Request, session: core_api.Session
) -> ConnectionOut:
    if not data.secret:
        raise _unprocessable("Bitte den Schlüssel bzw. das Token des Shops eingeben")
    conn = ShopConnection(name="", system=data.system, base_url="")
    _apply(conn, data, request.app.state.settings)
    # ohne Stichtag holt der erste Abgleich nicht die ganze Geschichte des Shops
    conn.orders_since = data.orders_since or date.today()
    session.add(conn)
    await session.flush()
    await session.commit()
    return await _out(session, conn)


@router.put("/connections/{conn_id}", response_model=ConnectionOut, dependencies=WRITE)
async def update_connection(
    conn_id: uuid.UUID, data: ConnectionIn, request: Request, session: core_api.Session
) -> ConnectionOut:
    conn = await _connection(session, conn_id)
    if not data.secret and (data.base_url, data.system) != (conn.base_url, conn.system):
        # sonst ginge der gespeicherte Schlüssel beim nächsten Abgleich an die neue Adresse
        raise _unprocessable("Adresse geändert: Bitte den Schlüssel bzw. das Token neu eingeben")
    earlier = conn.orders_since
    _apply(conn, data, request.app.state.settings)
    if conn.orders_since != earlier:
        conn.orders_watermark = None  # neuer Stichtag: von dort an neu lesen
    await session.commit()
    return await _out(session, conn)


@router.delete("/connections/{conn_id}", status_code=204, dependencies=WRITE)
async def delete_connection(conn_id: uuid.UUID, session: core_api.Session) -> None:
    conn = await _connection(session, conn_id)
    await session.delete(conn)
    await session.commit()


class TestResult(BaseModel):
    ok: bool
    sales_channels: list[dict[str, Any]] = []


@router.post("/connections/{conn_id}/test", response_model=TestResult, dependencies=WRITE)
async def test_connection(
    conn_id: uuid.UUID, request: Request, session: core_api.Session
) -> TestResult:
    conn = await _connection(session, conn_id)
    client = service.make_client(request.app.state.settings, conn)
    try:
        info = await service._call(client.test)
    except ShopError as exc:
        raise _unprocessable(str(exc)) from exc
    return TestResult(ok=True, **info)


@router.post("/connections/{conn_id}/sync", response_model=dict[str, int], dependencies=WRITE)
async def sync_connection(
    conn_id: uuid.UUID, request: Request, session: core_api.Session
) -> dict[str, int]:
    conn = await _connection(session, conn_id)
    try:
        counts = await service.sync_connection(request.app.state.settings, session, conn)
    except (ShopError, service.SyncBusy) as exc:
        await session.rollback()
        if not isinstance(exc, service.SyncBusy):
            fresh = await session.get(ShopConnection, conn_id)
            if fresh is not None:
                fresh.last_error = service.error_text(exc)
                await session.commit()
        raise _unprocessable(str(exc)) from exc
    await session.commit()
    return counts


# ---------- Artikel ----------


class ProductOut(BaseModel):
    id: uuid.UUID
    state: Literal["linked", "pending", "unmatched"]
    item_id: uuid.UUID | None
    item_parent_id: uuid.UUID | None = None  # Grundartikel einer Variante (für den Link)
    item_number: str | None = None
    item_name: str | None = None
    external_id: str | None
    sku: str | None
    name: str | None
    is_variant: bool
    pushed_stock: Decimal | None
    last_error: str | None
    category_ids: list[uuid.UUID] = []


class ProductPage(BaseModel):
    total: int
    items: list[ProductOut]


@router.get("/connections/{conn_id}/products", response_model=ProductPage, dependencies=READ)
async def list_products(
    conn_id: uuid.UUID,
    session: core_api.Session,
    state: Literal["linked", "pending", "unmatched", "failed"] | None = None,
    q: str | None = Query(None, max_length=100),
    category_id: uuid.UUID | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> ProductPage:
    await _connection(session, conn_id)
    p = ShopProduct
    stmt = select(p).where(p.connection_id == conn_id)
    if state == "linked":
        stmt = stmt.where(p.item_id.is_not(None), p.external_id.is_not(None))
    elif state == "pending":
        stmt = stmt.where(p.item_id.is_not(None), p.external_id.is_(None))
    elif state == "unmatched":
        stmt = stmt.where(p.item_id.is_(None))
    elif state == "failed":
        stmt = stmt.where(p.last_error.is_not(None))
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(p.sku.ilike(like), p.name.ilike(like)))
    if category_id is not None:
        stmt = stmt.where(
            p.id.in_(
                select(ShopProductCategory.product_id).where(
                    ShopProductCategory.category_id == category_id
                )
            )
        )
    total = await session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    stmt = stmt.order_by(p.sku, p.name, p.id).limit(limit).offset(offset)
    rows = (await session.scalars(stmt)).all()
    cats: dict[uuid.UUID, list[uuid.UUID]] = {}
    for link in await session.scalars(
        select(ShopProductCategory).where(ShopProductCategory.product_id.in_([r.id for r in rows]))
    ):
        cats.setdefault(link.product_id, []).append(link.category_id)
    out = []
    for r in rows:
        info = await artikel.get_item(session, r.item_id) if r.item_id else None
        out.append(
            ProductOut(
                id=r.id,
                state="unmatched" if not r.item_id else "linked" if r.external_id else "pending",
                item_id=r.item_id,
                item_parent_id=info.parent_id if info else None,
                item_number=info.number if info else None,
                item_name=info.display_name if info else None,
                external_id=r.external_id,
                sku=r.sku,
                name=r.name,
                is_variant=r.is_variant,
                pushed_stock=r.pushed_stock,
                last_error=r.last_error,
                category_ids=cats.get(r.id, []),
            )
        )
    return ProductPage(total=total, items=out)


class ItemRef(BaseModel):
    item_id: uuid.UUID


async def _product(session, row_id: uuid.UUID) -> ShopProduct:
    row = await session.get(ShopProduct, row_id)
    if row is None:
        raise _not_found("Shop-Produkt")
    return row


@router.post("/connections/{conn_id}/products", dependencies=WRITE)
async def release_item(conn_id: uuid.UUID, data: ItemRef, session: core_api.Session) -> dict:
    """Artikel (mit Varianten) im Shop anbieten; der nächste Abgleich legt ihn an."""
    conn = await _connection(session, conn_id)
    try:
        added = await service.release_item(session, conn, data.item_id)
    except ValueError as exc:
        raise _unprocessable(str(exc)) from exc
    await session.commit()
    return {"added": added}


@router.put("/products/{row_id}/item", dependencies=WRITE)
async def link_product(row_id: uuid.UUID, data: ItemRef, session: core_api.Session) -> dict:
    row = await _product(session, row_id)
    try:
        await service.link_product(session, row, data.item_id)
    except ValueError as exc:
        raise _unprocessable(str(exc)) from exc
    await session.commit()
    return {"ok": True}


@router.delete("/products/{row_id}", status_code=204, dependencies=WRITE)
async def unlink_product(row_id: uuid.UUID, session: core_api.Session) -> None:
    row = await _product(session, row_id)
    await service.unlink_product(session, row)
    await session.commit()


@router.post("/products/{row_id}/import", dependencies=WRITE)
async def import_product(row_id: uuid.UUID, request: Request, session: core_api.Session) -> dict:
    """Shop-Produkt einmalig als Artikel übernehmen (mit Varianten)."""
    row = await _product(session, row_id)
    conn = await _connection(session, row.connection_id)
    try:
        number = await service.import_from_shop(request.app.state.settings, session, conn, row)
    except (ValueError, ShopError) as exc:
        await session.rollback()
        raise _unprocessable(str(exc)) from exc
    await session.commit()
    return {"number": number}


# ---------- Bestellungen ----------


class OrderOut(BaseModel):
    id: uuid.UUID
    connection_id: uuid.UUID
    connection_name: str
    number: str | None
    ordered_at: datetime | None
    customer_name: str | None
    total_gross: Decimal | None
    shop_state: str | None
    payment_state: str | None
    state: str
    message: str | None
    order_id: uuid.UUID | None
    order_number: str | None = None
    order_status: str | None = None
    status_pushed_at: datetime | None


class OrderPage(BaseModel):
    total: int
    items: list[OrderOut]


@router.get("/orders", response_model=OrderPage, dependencies=READ)
async def list_orders(
    session: core_api.Session,
    connection_id: uuid.UUID | None = None,
    state: Literal["imported", "review", "skipped"] | None = None,
    q: str | None = Query(None, max_length=100),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> OrderPage:
    o = ShopOrder
    stmt = select(o, ShopConnection.name).join(ShopConnection, ShopConnection.id == o.connection_id)
    if connection_id:
        stmt = stmt.where(o.connection_id == connection_id)
    if state:
        stmt = stmt.where(o.state == state)
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(o.number.ilike(like), o.customer_name.ilike(like)))
    total = await session.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = (
        await session.execute(
            stmt.order_by(o.ordered_at.desc().nulls_last(), o.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    items = []
    for row, conn_name in rows:
        info = await auftraege.get_order(session, row.order_id) if row.order_id else None
        items.append(
            OrderOut(
                id=row.id,
                connection_id=row.connection_id,
                connection_name=conn_name,
                number=row.number,
                ordered_at=row.ordered_at,
                customer_name=row.customer_name,
                total_gross=row.total_gross,
                shop_state=row.shop_state,
                payment_state=row.payment_state,
                state=row.state,
                message=row.message,
                order_id=row.order_id,
                order_number=info.number if info else None,
                order_status=info.status if info else None,
                status_pushed_at=row.status_pushed_at,
            )
        )
    return OrderPage(total=total or 0, items=items)


async def _order(session, row_id: uuid.UUID) -> ShopOrder:
    row = await session.get(ShopOrder, row_id)
    if row is None:
        raise _not_found("Bestellung")
    return row


@router.post("/orders/{row_id}/retry", dependencies=WRITE)
async def retry_order(row_id: uuid.UUID, request: Request, session: core_api.Session) -> dict:
    row = await _order(session, row_id)
    conn = await _connection(session, row.connection_id)
    try:
        await service.retry_order(request.app.state.settings, session, conn, row)
    except ValueError as exc:
        raise _unprocessable(str(exc)) from exc
    await session.commit()
    return {"state": row.state, "message": row.message}


class PartyRef(BaseModel):
    party_id: uuid.UUID


@router.put("/orders/{row_id}/customer", dependencies=WRITE)
async def assign_customer(
    row_id: uuid.UUID, data: PartyRef, request: Request, session: core_api.Session
) -> dict:
    """Kunden von Hand festlegen und die Bestellung erneut übernehmen."""
    row = await _order(session, row_id)
    conn = await _connection(session, row.connection_id)
    if await core_api.get_party(session, data.party_id) is None:
        raise _not_found("Kunde")
    try:
        await service.assign_customer(session, conn, row, data.party_id)
        await service.retry_order(request.app.state.settings, session, conn, row)
    except ValueError as exc:
        raise _unprocessable(str(exc)) from exc
    await session.commit()
    return {"state": row.state, "message": row.message}


# ---------- Kategorien ----------


class CategoryOut(BaseModel):
    id: uuid.UUID
    parent_id: uuid.UUID | None
    name: str
    position: int
    active: bool
    managed: bool  # falsch: nur im Shop (übernehmen oder löschen)
    in_shop: bool
    last_error: str | None
    product_count: int = 0


class CategoryIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    parent_id: uuid.UUID | None = None
    active: bool = True


class CategoryPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=255)
    active: bool | None = None


class CategoryMove(BaseModel):
    parent_id: uuid.UUID | None = None
    position: int = Field(ge=0)


class ProductCategories(BaseModel):
    product_ids: list[uuid.UUID] = Field(min_length=1, max_length=500)
    add: list[uuid.UUID] = []
    remove: list[uuid.UUID] = []


async def _category(session, category_id: uuid.UUID) -> ShopCategory:
    row = await session.get(ShopCategory, category_id)
    if row is None or row.deleted_at is not None:
        raise _not_found("Kategorie")
    return row


def _category_out(row: ShopCategory, count: int = 0) -> CategoryOut:
    return CategoryOut(
        id=row.id,
        parent_id=row.parent_id,
        name=row.name,
        position=row.position,
        active=row.active,
        managed=row.managed,
        in_shop=row.external_id is not None,
        last_error=row.last_error,
        product_count=count,
    )


@router.get(
    "/connections/{conn_id}/categories", response_model=list[CategoryOut], dependencies=READ
)
async def list_categories(conn_id: uuid.UUID, session: core_api.Session) -> list[CategoryOut]:
    await _connection(session, conn_id)
    rows = await service.categories_of(session, conn_id)
    counts = dict(
        (
            await session.execute(
                select(ShopProductCategory.category_id, func.count())
                .where(ShopProductCategory.category_id.in_([r.id for r in rows]))
                .group_by(ShopProductCategory.category_id)
            )
        ).all()
    )
    rows.sort(key=lambda r: (r.position, r.name))
    return [_category_out(r, counts.get(r.id, 0)) for r in rows]


@router.post(
    "/connections/{conn_id}/categories",
    response_model=CategoryOut,
    status_code=201,
    dependencies=WRITE,
)
async def create_category(
    conn_id: uuid.UUID, data: CategoryIn, session: core_api.Session
) -> CategoryOut:
    conn = await _connection(session, conn_id)
    try:
        row = await service.create_category(
            session, conn, data.name.strip(), data.parent_id, data.active
        )
    except ValueError as exc:
        raise _unprocessable(str(exc)) from exc
    await session.commit()
    return _category_out(row)


@router.patch("/categories/{category_id}", response_model=CategoryOut, dependencies=WRITE)
async def update_category(
    category_id: uuid.UUID, data: CategoryPatch, session: core_api.Session
) -> CategoryOut:
    row = await _category(session, category_id)
    if data.name is not None:
        row.name = data.name.strip()
    if data.active is not None:
        row.active = data.active
    if data.name is not None or data.active is not None:
        row.managed = True  # wer sie im ERP ändert, übernimmt sie
    await session.commit()
    return _category_out(row)


@router.put("/categories/{category_id}/position", dependencies=WRITE)
async def move_category(category_id: uuid.UUID, data: CategoryMove, session: core_api.Session):
    row = await _category(session, category_id)
    try:
        await service.move_category(session, row, data.parent_id, data.position)
    except ValueError as exc:
        raise _unprocessable(str(exc)) from exc
    row.managed = True
    await session.commit()
    return {"ok": True}


@router.post("/categories/{category_id}/adopt", dependencies=WRITE)
async def adopt_category(category_id: uuid.UUID, session: core_api.Session):
    await service.adopt_category(session, await _category(session, category_id))
    await session.commit()
    return {"ok": True}


@router.delete("/categories/{category_id}", status_code=204, dependencies=WRITE)
async def delete_category(category_id: uuid.UUID, session: core_api.Session) -> None:
    await service.delete_category(session, await _category(session, category_id))
    await session.commit()


@router.post("/connections/{conn_id}/product-categories", dependencies=WRITE)
async def set_product_categories(
    conn_id: uuid.UUID, data: ProductCategories, session: core_api.Session
) -> dict:
    conn = await _connection(session, conn_id)
    try:
        changed = await service.set_categories(
            session, conn, data.product_ids, data.add, data.remove
        )
    except ValueError as exc:
        raise _unprocessable(str(exc)) from exc
    await session.commit()
    return {"changed": changed}
