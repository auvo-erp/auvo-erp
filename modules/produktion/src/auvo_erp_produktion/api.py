"""REST-API Produktion: /api/produktion/…"""

import uuid
from datetime import date
from decimal import Decimal

from auvo_erp import core_api
from fastapi import APIRouter, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from . import service
from .models import (
    Completion,
    CompletionLine,
    ProductionOrder,
    Recipe,
)
from .search import matches
from .settings import ProduktionSettings

READ = [core_api.require("produktion.read")]
WRITE = [core_api.require("produktion.write")]
COMPLETE = [core_api.require("produktion.complete")]

router = APIRouter(tags=["Produktion"])


def _unprocessable(message: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, message)


def _not_found(what: str) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, f"{what} nicht gefunden")


# ---------- Schemas ----------


class LineIn(BaseModel):
    kind: str = Field(pattern="^(material|labor)$")
    item_id: uuid.UUID | None = None
    quantity_per_unit: Decimal = Field(gt=0)
    waste_percent: Decimal = Field(Decimal(0), ge=0, le=1000)


class LineOut(BaseModel):
    id: uuid.UUID
    position: int
    kind: str
    item_id: uuid.UUID | None = None
    item_number: str | None = None
    item_name: str | None = None
    unit: str | None = None
    quantity_per_unit: Decimal
    waste_percent: Decimal


class RecipeIn(BaseModel):
    item_id: uuid.UUID
    notes: str | None = None
    lines: list[LineIn] = Field(min_length=1)


class RecipeOut(BaseModel):
    id: uuid.UUID
    item_id: uuid.UUID
    item_number: str
    item_name: str
    unit: str
    active: bool
    notes: str | None = None
    lines: list[LineOut] = []


class OrderIn(BaseModel):
    recipe_id: uuid.UUID
    quantity: Decimal = Field(gt=0)
    start_date: date | None = None
    due_date: date | None = None
    external_order_id: uuid.UUID | None = None
    notes: str | None = None


class ShortageOut(BaseModel):
    item_id: uuid.UUID
    number: str | None = None
    name: str | None = None
    unit: str | None = None
    required: Decimal
    available: Decimal
    missing: Decimal


class ChecksOut(BaseModel):
    shortages: list[ShortageOut] = []
    warnings: list[str] = []
    labor_hours: Decimal = Decimal(0)
    days_needed: int = 0


class OrderLineOut(LineOut):
    required_quantity: Decimal
    unit_price_net: Decimal | None = None


class CompletionLineOut(BaseModel):
    id: uuid.UUID
    order_line_id: uuid.UUID | None = None
    kind: str
    item_number: str | None = None
    item_name: str | None = None
    unit: str | None = None
    actual_quantity: Decimal


class CompletionOut(BaseModel):
    id: uuid.UUID
    quantity: Decimal
    completion_date: date
    notes: str | None = None
    cancelled_at: object | None = None
    cancel_reason: str | None = None
    created_at: object | None = None
    lines: list[CompletionLineOut] = []


class OrderOut(BaseModel):
    id: uuid.UUID
    number: str
    recipe_id: uuid.UUID | None = None
    product_item_id: uuid.UUID
    product_number: str
    product_name: str
    unit: str
    quantity: Decimal
    completed_quantity: Decimal
    status: str
    start_date: date | None = None
    due_date: date | None = None
    external_order_id: uuid.UUID | None = None
    notes: str | None = None
    material_cost: Decimal | None = None
    labor_cost: Decimal | None = None
    overhead_cost: Decimal | None = None
    total_cost: Decimal | None = None
    cost_per_unit: Decimal | None = None
    sell_price_net: Decimal | None = None
    margin_per_unit: Decimal | None = None
    labor_hours: Decimal | None = None
    lines: list[OrderLineOut] = []
    checks: ChecksOut | None = None
    completions: list[CompletionOut] = []


class CompleteIn(BaseModel):
    finished_quantity: Decimal = Field(gt=0)
    completion_date: date | None = None
    notes: str | None = None
    # Ist-Mengen je Auftragszeile (order_line_id als String); fehlend = anteilige Vorgabe
    actuals: dict[str, Decimal] = {}


class CancelIn(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


class ItemChoice(BaseModel):
    id: uuid.UUID
    number: str
    name: str
    unit: str


# ---------- Hilfen ----------


async def _checks_out(session, request, order: ProductionOrder) -> ChecksOut:
    settings = await core_api.module_settings(
        session, request.app.state.settings, ProduktionSettings
    )
    checks = await service.order_checks(session, settings, order)
    return ChecksOut(
        shortages=[
            ShortageOut(
                item_id=s.item_id,
                number=s.number,
                name=s.name,
                unit=s.unit,
                required=s.required,
                available=s.available,
                missing=s.missing,
            )
            for s in checks.shortages
        ],
        warnings=checks.warnings,
        labor_hours=checks.labor_hours,
        days_needed=checks.days_needed,
    )


def _line_out(line) -> LineOut:
    return LineOut(
        id=line.id,
        position=line.position,
        kind=line.kind,
        item_id=line.item_id,
        item_number=line.item_number,
        item_name=line.item_name,
        unit=line.unit,
        quantity_per_unit=line.quantity_per_unit,
        waste_percent=line.waste_percent,
    )


async def _recipe_out(session, recipe: Recipe) -> RecipeOut:
    lines = await service.recipe_lines(session, recipe.id)
    return RecipeOut(
        id=recipe.id,
        item_id=recipe.item_id,
        item_number=recipe.item_number,
        item_name=recipe.item_name,
        unit=recipe.unit,
        active=recipe.active,
        notes=recipe.notes,
        lines=[_line_out(line) for line in lines],
    )


async def _order_out(session, request, order: ProductionOrder, detail: bool = True) -> OrderOut:
    out = OrderOut(
        id=order.id,
        number=order.number,
        recipe_id=order.recipe_id,
        product_item_id=order.product_item_id,
        product_number=order.product_number,
        product_name=order.product_name,
        unit=order.unit,
        quantity=order.quantity,
        completed_quantity=order.completed_quantity,
        status=order.status,
        start_date=order.start_date,
        due_date=order.due_date,
        external_order_id=order.external_order_id,
        notes=order.notes,
        material_cost=order.material_cost,
        labor_cost=order.labor_cost,
        overhead_cost=order.overhead_cost,
        total_cost=order.total_cost,
        cost_per_unit=order.cost_per_unit,
        sell_price_net=order.sell_price_net,
        margin_per_unit=order.margin_per_unit,
        labor_hours=order.labor_hours,
    )
    if detail:
        lines = await service.order_lines(session, order.id)
        out.lines = [
            OrderLineOut(
                **_line_out(line).model_dump(),
                required_quantity=line.required_quantity,
                unit_price_net=line.unit_price_net,
            )
            for line in lines
        ]
        out.checks = await _checks_out(session, request, order)
        comps = (
            await session.scalars(
                select(Completion)
                .where(Completion.order_id == order.id)
                .order_by(Completion.created_at)
            )
        ).all()
        for comp in comps:
            clines = (
                await session.scalars(
                    select(CompletionLine).where(CompletionLine.completion_id == comp.id)
                )
            ).all()
            out.completions.append(
                CompletionOut(
                    id=comp.id,
                    quantity=comp.quantity,
                    completion_date=comp.completion_date,
                    notes=comp.notes,
                    cancelled_at=comp.cancelled_at,
                    cancel_reason=comp.cancel_reason,
                    created_at=comp.created_at,
                    lines=[
                        CompletionLineOut(
                            id=c.id,
                            order_line_id=c.order_line_id,
                            kind=c.kind,
                            item_number=c.item_number,
                            item_name=c.item_name,
                            unit=c.unit,
                            actual_quantity=c.actual_quantity,
                        )
                        for c in clines
                    ],
                )
            )
    return out


async def _settings(request, session) -> ProduktionSettings:
    return await core_api.module_settings(session, request.app.state.settings, ProduktionSettings)


async def _small_business_flag(session) -> bool:
    company = await core_api.company(session)
    return bool(company and company.small_business)


# ---------- Artikel-Suche fürs Formular ----------


@router.get("/items", response_model=list[ItemChoice], dependencies=READ)
async def search_items(
    session: core_api.Session,
    q: str = "",
    usage: str = Query("material", pattern="^(material|finished|product)$"),
) -> list[ItemChoice]:
    """Artikel für Stücklisten: material = verarbeitbar, finished = produzierbar (Endprodukt)."""
    from auvo_erp_artikel.public import search_items as artikel_search

    items = await artikel_search(session, q, limit=50)
    out = []
    for item in items:
        if usage == "material" and not item.can_process:
            continue
        if usage == "finished" and not item.can_produce:
            continue
        out.append(
            ItemChoice(id=item.id, number=item.number, name=item.display_name, unit=item.unit)
        )
    return out


# ---------- Stücklisten ----------


@router.get("/recipes", response_model=list[RecipeOut], dependencies=READ)
async def list_recipes(session: core_api.Session) -> list[RecipeOut]:
    recipes = (await session.scalars(select(Recipe).order_by(Recipe.item_number))).all()
    return [await _recipe_out(session, r) for r in recipes]


@router.get("/recipes/{recipe_id}", response_model=RecipeOut, dependencies=READ)
async def get_recipe(recipe_id: uuid.UUID, session: core_api.Session) -> RecipeOut:
    recipe = await session.get(Recipe, recipe_id)
    if recipe is None:
        raise _not_found("Stückliste")
    return await _recipe_out(session, recipe)


@router.put("/recipes", response_model=RecipeOut, dependencies=WRITE)
async def save_recipe(data: RecipeIn, session: core_api.Session, auth: core_api.Auth) -> RecipeOut:
    try:
        recipe = await service.save_recipe(
            session,
            item_id=data.item_id,
            lines=[line.model_dump() for line in data.lines],
            notes=data.notes,
            user_id=auth.user_id,
        )
    except service.ProdError as exc:
        raise _unprocessable(str(exc)) from exc
    await session.commit()
    return await _recipe_out(session, recipe)


@router.delete("/recipes/{recipe_id}", dependencies=WRITE)
async def delete_recipe(recipe_id: uuid.UUID, session: core_api.Session) -> dict:
    recipe = await session.get(Recipe, recipe_id)
    if recipe is None:
        raise _not_found("Stückliste")
    used = await session.scalar(
        select(func.count(ProductionOrder.id)).where(ProductionOrder.recipe_id == recipe_id)
    )
    if used:
        raise _unprocessable(
            "Die Stückliste wird in Produktionsaufträgen verwendet und kann nicht gelöscht werden"
        )
    await session.delete(recipe)
    await session.commit()
    return {"ok": True}


# ---------- Produktionsaufträge ----------


@router.get("/orders", response_model=list[OrderOut], dependencies=READ)
async def list_orders(
    request: Request,
    session: core_api.Session,
    status_filter: str | None = Query(None, alias="status"),
    q: str = "",
) -> list[OrderOut]:
    stmt = select(ProductionOrder).order_by(ProductionOrder.created_at.desc())
    if status_filter:
        stmt = stmt.where(ProductionOrder.status == status_filter)
    if q.strip():
        stmt = stmt.where(matches(q))
    orders = (await session.scalars(stmt.limit(200))).all()
    out = []
    for o in orders:
        item = await _order_out(session, request, o, detail=False)
        item.checks = await _checks_out(session, request, o)
        out.append(item)
    return out


@router.get("/orders/{order_id}", response_model=OrderOut, dependencies=READ)
async def get_order(order_id: uuid.UUID, request: Request, session: core_api.Session) -> OrderOut:
    order = await session.get(ProductionOrder, order_id)
    if order is None:
        raise _not_found("Produktionsauftrag")
    return await _order_out(session, request, order, detail=True)


@router.post(
    "/orders", response_model=OrderOut, status_code=status.HTTP_201_CREATED, dependencies=WRITE
)
async def create_order(
    data: OrderIn,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
) -> OrderOut:
    settings = await _settings(request, session)
    try:
        order = await service.create_order(
            session,
            settings,
            recipe_id=data.recipe_id,
            quantity=data.quantity,
            start_date=data.start_date,
            due_date=data.due_date,
            external_order_id=data.external_order_id,
            notes=data.notes,
            user_id=auth.user_id,
            small_business=await _small_business_flag(session),
        )
    except service.ProdError as exc:
        raise _unprocessable(str(exc)) from exc
    await session.commit()
    return await _order_out(session, request, order, detail=True)


@router.post("/orders/{order_id}/cancel", response_model=OrderOut, dependencies=WRITE)
async def cancel_order(
    order_id: uuid.UUID,
    data: CancelIn,
    request: Request,
    session: core_api.Session,
) -> OrderOut:
    order = await session.get(ProductionOrder, order_id)
    if order is None:
        raise _not_found("Produktionsauftrag")
    try:
        await service.cancel_order(session, order, data.reason)
    except service.ProdError as exc:
        raise _unprocessable(str(exc)) from exc
    await session.commit()
    return await _order_out(session, request, order, detail=True)


# ---------- Fertigmeldung ----------


@router.post("/orders/{order_id}/complete", response_model=OrderOut, dependencies=COMPLETE)
async def complete_order(
    order_id: uuid.UUID,
    data: CompleteIn,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
) -> OrderOut:
    order = await session.get(ProductionOrder, order_id)
    if order is None:
        raise _not_found("Produktionsauftrag")
    settings = await _settings(request, session)
    lines = await service.order_lines(session, order.id)
    defaults = service._completion_defaults(lines, data.finished_quantity, order.quantity)
    actuals: dict[uuid.UUID, Decimal] = {}
    for line in lines:
        raw = data.actuals.get(str(line.id)) if data.actuals else None
        actuals[line.id] = raw if raw is not None else defaults[line.id]
    try:
        await service.complete_order(
            session,
            settings,
            order=order,
            finished_quantity=data.finished_quantity,
            completion_date=data.completion_date or date.today(),
            actuals=actuals,
            notes=data.notes,
            user_id=auth.user_id,
            small_business=await _small_business_flag(session),
        )
    except service.ProdError as exc:
        raise _unprocessable(str(exc)) from exc
    await session.commit()
    return await _order_out(session, request, order, detail=True)


@router.post("/completions/{completion_id}/cancel", response_model=OrderOut, dependencies=COMPLETE)
async def cancel_completion(
    completion_id: uuid.UUID,
    data: CancelIn,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
) -> OrderOut:
    completion = await session.get(Completion, completion_id)
    if completion is None:
        raise _not_found("Fertigmeldung")
    try:
        await service.cancel_completion(
            session, completion=completion, reason=data.reason, user_id=auth.user_id
        )
    except service.ProdError as exc:
        raise _unprocessable(str(exc)) from exc
    await session.commit()
    order = await session.get(ProductionOrder, completion.order_id)
    assert order is not None
    settings = await _settings(request, session)
    lines = await service.order_lines(session, order.id)
    # Kalkulation auf den Stand nach dem Storno zurückrechnen (ohne diese Fertigmeldung)
    from . import kalkulation

    calc_lines = [
        kalkulation.CostLine(
            cl.kind,
            cl.actual_quantity,
            next(
                (
                    line.unit_price_net or Decimal(0)
                    for line in lines
                    if line.id == cl.order_line_id
                ),
                Decimal(0),
            ),
        )
        for cl in (
            await session.scalars(
                select(CompletionLine)
                .join(Completion, Completion.id == CompletionLine.completion_id)
                .where(
                    Completion.order_id == order.id,
                    Completion.cancelled_at.is_(None),
                )
            )
        ).all()
    ]
    hours = sum((c.quantity for c in calc_lines if c.kind == "labor"), Decimal(0))
    from auvo_erp_artikel.public import get_item as artikel_get

    product = await artikel_get(session, order.product_item_id)
    service._apply_costing(
        order,
        kalkulation.calculate(
            calc_lines,
            finished_quantity=order.completed_quantity,
            overhead_percent=settings.overhead_percent,
            sell_price_gross=product.price_gross if product else None,
            tax_rate_percent=product.tax_rate if product else Decimal(0),
            small_business=await _small_business_flag(session),
        ),
        hours,
    )
    await session.commit()
    return await _order_out(session, request, order, detail=True)


# ---------- Materialmangel ----------


class ShortageAllOut(BaseModel):
    item_id: uuid.UUID
    number: str | None = None
    name: str | None = None
    unit: str | None = None
    required: Decimal
    available: Decimal
    missing: Decimal


@router.get("/shortages", response_model=list[ShortageAllOut], dependencies=READ)
async def shortages(request: Request, session: core_api.Session) -> list[ShortageAllOut]:
    settings = await _settings(request, session)
    rows = await service.shortages_all(session, settings)
    return [ShortageAllOut(**r) for r in rows]
