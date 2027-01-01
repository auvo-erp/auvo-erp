"""Fachlogik Produktion: Stücklisten, Aufträge, Prüfungen, Fertigmeldung, Kalkulation.

Alle Lagerwirkungen laufen über `auvo_erp_lager.public.book_movement`, Artikel über
`auvo_erp_artikel.public` — nie über fremde Tabellen. Funktionen committen nicht (außer der
Aufrufer sagt es anders); die API committet je Vorgang.
"""

import math
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal

from auvo_erp import core_api
from auvo_erp_artikel.public import get_item
from auvo_erp_lager.public import Reservation, book_movement, stock
from sqlalchemy import func, select

from . import kalkulation
from .models import (
    Completion,
    CompletionLine,
    ProductionOrder,
    ProductionOrderLine,
    Recipe,
    RecipeLine,
)
from .settings import ProduktionSettings

NUMBER_RANGE = "produktion.auftrag"


class ProdError(Exception):
    """Fachlicher Fehler mit deutscher Meldung (API macht daraus 422)."""


def _now() -> datetime:
    return datetime.now(UTC)


def _dec(value) -> Decimal:
    return Decimal(str(value))


# ---------- Artikel prüfen ----------


async def _item(session, item_id: uuid.UUID):
    info = await get_item(session, item_id)
    if info is None or info.archived:
        raise ProdError("Artikel nicht gefunden oder archiviert")
    return info


# ---------- Stücklisten ----------


async def save_recipe(session, *, item_id, lines: list[dict], notes, user_id=None) -> Recipe:
    """Stückliste anlegen oder ersetzen (Positionen werden komplett neu geschrieben)."""
    product = await _item(session, item_id)
    if not product.can_produce:
        raise ProdError(
            f"Artikel {product.number} ist nicht als produzierbar markiert "
            "(Artikel → Eigenschaften)"
        )
    recipe = await session.scalar(select(Recipe).where(Recipe.item_id == item_id))
    if recipe is None:
        recipe = Recipe(item_id=item_id)
        session.add(recipe)
    recipe.item_number = product.number
    recipe.item_name = product.display_name
    recipe.unit = product.unit
    recipe.notes = (notes or "").strip() or None
    recipe.active = True
    await session.flush()
    old = (await session.scalars(select(RecipeLine).where(RecipeLine.recipe_id == recipe.id))).all()
    for line in old:
        await session.delete(line)
    await session.flush()
    for pos, raw in enumerate(lines, start=1):
        kind = raw.get("kind")
        qty = _dec(raw.get("quantity_per_unit", 0))
        waste = _dec(raw.get("waste_percent", 0) or 0)
        if qty <= 0:
            raise ProdError("Die Menge je Stück muss größer als 0 sein")
        if waste < 0 or waste > 1000:
            raise ProdError("Der Verschnitt muss zwischen 0 und 1000 % liegen")
        item = None
        if raw.get("item_id"):
            item = await _item(session, uuid.UUID(str(raw["item_id"])))
        if kind == "material":
            if item is None:
                raise ProdError("Eine Materialposition braucht einen Artikel")
            if not item.can_process:
                raise ProdError(f"Artikel {item.number} ist nicht als verarbeitbar markiert")
        elif kind == "labor":
            pass  # Arbeitszeit ohne Artikel (Stunden je Stück) ist zulässig
        else:
            raise ProdError("Positionstyp muss Material oder Arbeitszeit sein")
        session.add(
            RecipeLine(
                recipe_id=recipe.id,
                position=pos,
                kind=kind,
                item_id=item.id if item else None,
                item_number=item.number if item else None,
                item_name=item.display_name if item else None,
                unit=item.unit if item else None,
                quantity_per_unit=qty,
                waste_percent=waste if kind == "material" else Decimal(0),
            )
        )
    await session.flush()
    return recipe


async def recipe_lines(session, recipe_id) -> list[RecipeLine]:
    return (
        await session.scalars(
            select(RecipeLine)
            .where(RecipeLine.recipe_id == recipe_id)
            .order_by(RecipeLine.position)
        )
    ).all()


# ---------- Prüfungen ----------


@dataclass
class Shortage:
    item_id: uuid.UUID
    number: str
    name: str
    unit: str | None
    required: Decimal
    available: Decimal
    missing: Decimal


@dataclass
class Checks:
    shortages: list[Shortage] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    labor_hours: Decimal = Decimal(0)
    days_needed: int = 0


def _business_days(start: date, end: date) -> int:
    if end < start:
        return 0
    days = (end - start).days + 1
    full_weeks, rest = divmod(days, 7)
    count = full_weeks * 5
    weekday = start.weekday()
    for i in range(rest):
        if (weekday + i) % 7 < 5:
            count += 1
    return count


async def _available(
    session, item_ids: list[uuid.UUID], own: dict[uuid.UUID, Decimal] | None = None
) -> dict[uuid.UUID, Decimal]:
    """Verfügbarer Bestand je Artikel (nur lagergeführte; Rest fehlt im Dict). Seit 0.48
    reservieren offene Produktionsaufträge ihr Material im Lager; `own` sind die Mengen, die
    der geprüfte Auftrag selbst reserviert, und werden wieder hinzugerechnet."""
    if not item_ids:
        return {}
    infos = await stock(session, item_ids)
    own = own or {}
    return {i: s.available + own.get(i, Decimal(0)) for i, s in infos.items() if s.tracked}


# ---------- Reservierung im Lager (seit 0.48) ----------

OPEN = ("planned", "running")


def remaining_need(order: "ProductionOrder", line: "ProductionOrderLine") -> Decimal:
    """Noch offener Materialbedarf einer Position: Bedarf anteilig zur Restmenge."""
    if not order.quantity or order.status not in OPEN:
        return Decimal(0)
    remaining = max(order.quantity - order.completed_quantity, Decimal(0))
    return line.required_quantity * remaining / order.quantity


async def reservations(session, item_ids: list[uuid.UUID] | None) -> list[tuple]:
    """Reservierungsquelle für das Lager: Material geplanter und laufender Aufträge, soweit
    noch nicht fertig gemeldet (angemeldet in `ProduktionModul.register`)."""
    stmt = (
        select(ProductionOrderLine, ProductionOrder)
        .join(ProductionOrder, ProductionOrder.id == ProductionOrderLine.order_id)
        .where(
            ProductionOrder.status.in_(OPEN),
            ProductionOrderLine.kind == "material",
            ProductionOrderLine.item_id.is_not(None),
        )
    )
    if item_ids is not None:
        stmt = stmt.where(ProductionOrderLine.item_id.in_(item_ids))
    out = []
    for line, order in (await session.execute(stmt)).all():
        need = remaining_need(order, line)
        if need > 0:
            out.append(
                (
                    line.item_id,
                    Reservation(
                        order.id,
                        order.number,
                        order.due_date,
                        need,
                        kind="Produktion",
                        link=f"/produktion/{order.id}",
                    ),
                )
            )
    return out


async def check_quantities(
    session,
    settings: ProduktionSettings,
    *,
    material_needs: list[tuple[uuid.UUID, str, str, str | None, Decimal]],
    labor_hours: Decimal,
    start_date: date | None,
    due_date: date | None,
    own: dict[uuid.UUID, Decimal] | None = None,
) -> Checks:
    """Material (inkl. Verschnitt ist schon in den Bedarfen) und Termin prüfen.

    material_needs: (item_id, Nummer, Name, Einheit, benötigte Menge).
    """
    checks = Checks(labor_hours=labor_hours)
    today = date.today()
    if labor_hours > 0 and settings.hours_per_day > 0:
        checks.days_needed = math.ceil(float(labor_hours) / settings.hours_per_day)
    avail = await _available(session, [n[0] for n in material_needs], own)
    for item_id, number, name, unit, required in material_needs:
        available = avail.get(item_id)
        if available is None:
            continue  # nicht lagergeführt: kein Mangel feststellbar
        if required > available:
            missing = required - available
            checks.shortages.append(
                Shortage(item_id, number, name, unit, required, available, missing)
            )
    if start_date and due_date and due_date < start_date:
        checks.warnings.append("Der Fertigstellungstermin liegt vor dem Starttermin.")
    if due_date and due_date < today:
        checks.warnings.append("Der Fertigstellungstermin ist bereits überschritten.")
    elif due_date and checks.days_needed:
        available_days = _business_days(today, due_date)
        if available_days < checks.days_needed:
            checks.warnings.append(
                f"Termin zu knapp kalkuliert: {labor_hours} Arbeitsstunden brauchen etwa "
                f"{checks.days_needed} Arbeitstage, bis zum Termin sind es nur {available_days}."
            )
    if checks.shortages and due_date:
        names = ", ".join(
            f"{s.missing} {s.unit or ''} {s.name} ({s.number})".strip() for s in checks.shortages
        )
        checks.warnings.append(
            f"Termin nicht haltbar: Rohmaterial fehlt ({names}) — erst nachbestellen."
        )
    return checks


def _required_for(recipe_lines_list, quantity: Decimal):
    """(Materialbedarf je Zeile inkl. Verschnitt, Arbeitsstunden) für eine Endprodukt-Menge."""
    needs = []
    hours = Decimal(0)
    for line in recipe_lines_list:
        qty = line.quantity_per_unit * quantity
        if line.kind == "material":
            qty = qty * (Decimal(1) + line.waste_percent / Decimal(100))
            if line.item_id:
                needs.append(
                    (line.item_id, line.item_number or "?", line.item_name or "?", line.unit, qty)
                )
        else:
            hours += qty
    return needs, hours


# ---------- Kalkulation ----------


def _apply_costing(
    order: ProductionOrder, costing: kalkulation.Costing, labor_hours: Decimal
) -> None:
    order.material_cost = costing.material_cost
    order.labor_cost = costing.labor_cost
    order.overhead_cost = costing.overhead_cost
    order.total_cost = costing.total_cost
    order.cost_per_unit = costing.cost_per_unit
    order.sell_price_net = costing.sell_price_net
    order.margin_per_unit = costing.margin_per_unit
    order.labor_hours = labor_hours


async def _price_snapshot(session, settings: ProduktionSettings, product, line) -> Decimal | None:
    if line.kind == "labor":
        return settings.labor_rate_per_hour
    item = await get_item(session, line.item_id) if line.item_id else None
    return item.purchase_price_net if item else None


# ---------- Produktionsaufträge ----------


async def create_order(
    session,
    settings: ProduktionSettings,
    *,
    recipe_id,
    quantity: Decimal,
    start_date: date | None,
    due_date: date | None,
    external_order_id,
    notes,
    user_id,
    small_business: bool,
) -> ProductionOrder:
    recipe = await session.get(Recipe, recipe_id)
    if recipe is None or not recipe.active:
        raise ProdError("Stückliste nicht gefunden oder nicht aktiv")
    if quantity <= 0:
        raise ProdError("Die Produktionsmenge muss größer als 0 sein")
    product = await _item(session, recipe.item_id)
    if not product.can_produce:
        raise ProdError(f"Artikel {product.number} ist nicht als produzierbar markiert")
    lines = await recipe_lines(session, recipe.id)
    if not lines:
        raise ProdError("Die Stückliste hat keine Positionen")
    order = ProductionOrder(
        number="",  # unten aus dem Nummernkreis
        recipe_id=recipe.id,
        product_item_id=recipe.item_id,
        product_number=recipe.item_number,
        product_name=recipe.item_name,
        unit=recipe.unit,
        quantity=quantity,
        completed_quantity=Decimal(0),
        status="planned",
        start_date=start_date,
        due_date=due_date,
        external_order_id=external_order_id,
        notes=(notes or "").strip() or None,
        created_by=user_id,
    )
    session.add(order)
    await session.flush()
    order.number = await core_api.issue_number(session, NUMBER_RANGE)
    cost_lines: list[kalkulation.CostLine] = []
    labor_hours = Decimal(0)
    for line in lines:
        price = await _price_snapshot(session, settings, product, line)
        if line.kind == "material":
            required = line.quantity_per_unit * quantity * (1 + line.waste_percent / 100)
        else:
            required = line.quantity_per_unit * quantity
            labor_hours += required
        session.add(
            ProductionOrderLine(
                order_id=order.id,
                recipe_line_id=line.id,
                position=line.position,
                kind=line.kind,
                item_id=line.item_id,
                item_number=line.item_number,
                item_name=line.item_name,
                unit=line.unit,
                quantity_per_unit=line.quantity_per_unit,
                waste_percent=line.waste_percent,
                required_quantity=required,
                unit_price_net=price,
            )
        )
        cost_lines.append(kalkulation.CostLine(line.kind, required, price or Decimal(0)))
    await session.flush()
    _apply_costing(
        order,
        kalkulation.calculate(
            cost_lines,
            finished_quantity=quantity,
            overhead_percent=settings.overhead_percent,
            sell_price_gross=product.price_gross,
            tax_rate_percent=product.tax_rate,
            small_business=small_business,
        ),
        labor_hours,
    )
    await session.flush()
    return order


async def order_lines(session, order_id) -> list[ProductionOrderLine]:
    return (
        await session.scalars(
            select(ProductionOrderLine)
            .where(ProductionOrderLine.order_id == order_id)
            .order_by(ProductionOrderLine.position)
        )
    ).all()


async def order_checks(session, settings: ProduktionSettings, order: ProductionOrder) -> Checks:
    """Prüfung für den *verbleibenden* Teil eines Auftrags (Restmenge)."""
    lines = await order_lines(session, order.id)
    remaining = order.quantity - order.completed_quantity
    needs = []
    hours = Decimal(0)
    for line in lines:
        if line.kind == "material" and line.item_id:
            need = (
                line.required_quantity * remaining / order.quantity
                if order.quantity
                else Decimal(0)
            )
            needs.append(
                (line.item_id, line.item_number or "?", line.item_name or "?", line.unit, need)
            )
        elif line.kind == "labor":
            hours += line.quantity_per_unit * remaining
    return await check_quantities(
        session,
        settings,
        material_needs=needs,
        labor_hours=hours,
        start_date=order.start_date,
        due_date=order.due_date,
        own=_own_reserved(order, lines),
    )


def _own_reserved(order: ProductionOrder, lines) -> dict[uuid.UUID, Decimal]:
    """Was der Auftrag selbst im Lager reserviert (für die eigenen Prüfungen abziehen)."""
    own: dict[uuid.UUID, Decimal] = {}
    for line in lines:
        if line.kind == "material" and line.item_id:
            own[line.item_id] = own.get(line.item_id, Decimal(0)) + remaining_need(order, line)
    return own


async def shortages_all(session, settings: ProduktionSettings) -> list[dict]:
    """Materialmangel über alle offenen Aufträge (Bestellliste)."""
    orders = (
        await session.scalars(
            select(ProductionOrder).where(ProductionOrder.status.in_(("planned", "running")))
        )
    ).all()
    totals: dict[uuid.UUID, dict] = {}
    for order in orders:
        lines = await order_lines(session, order.id)
        remaining = order.quantity - order.completed_quantity
        for line in lines:
            if line.kind != "material" or not line.item_id:
                continue
            need = (
                line.required_quantity * remaining / order.quantity
                if order.quantity
                else Decimal(0)
            )
            entry = totals.setdefault(
                line.item_id,
                {
                    "item_id": line.item_id,
                    "number": line.item_number,
                    "name": line.item_name,
                    "unit": line.unit,
                    "required": Decimal(0),
                },
            )
            entry["required"] += need
    if not totals:
        return []
    # der verfügbare Bestand enthält schon die Reservierungen aller offenen Produktionsaufträge
    avail = await _available(session, list(totals), {i: e["required"] for i, e in totals.items()})
    out = []
    for item_id, entry in totals.items():
        available = avail.get(item_id)
        if available is None:
            continue
        if entry["required"] > available:
            out.append({**entry, "available": available, "missing": entry["required"] - available})
    out.sort(key=lambda e: e["number"] or "")
    return out


# ---------- Fertigmeldung ----------


def _completion_defaults(order_lines_list, finished_quantity: Decimal, order_quantity: Decimal):
    """Vorschlag für Ist-Mengen: Bedarf anteilig zur gemeldeten Endprodukt-Menge."""
    out = {}
    for line in order_lines_list:
        share = finished_quantity / order_quantity if order_quantity else Decimal(0)
        out[line.id] = line.required_quantity * share
    return out


async def complete_order(
    session,
    settings: ProduktionSettings,
    *,
    order: ProductionOrder,
    finished_quantity: Decimal,
    completion_date: date,
    actuals: dict[uuid.UUID, Decimal],
    notes: str | None,
    user_id,
    small_business: bool,
) -> Completion:
    if order.status in ("done", "cancelled"):
        raise ProdError("Dieser Produktionsauftrag ist bereits fertig oder storniert")
    remaining = order.quantity - order.completed_quantity
    if finished_quantity <= 0 or finished_quantity > remaining:
        raise ProdError(f"Die Fertigmenge muss zwischen 0 und {remaining} (Restmenge) liegen")
    if completion_date and completion_date > date.today():
        raise ProdError("Das Fertigstellungsdatum liegt in der Zukunft")
    lines = await order_lines(session, order.id)
    if order.status == "planned":
        order.started_at = _now()
        order.status = "running"
    # Materialprüfung für die tatsächlichen Mengen (blockieren nur mit Einstellung)
    needs = [
        (
            line.item_id,
            line.item_number or "?",
            line.item_name or "?",
            line.unit,
            actuals.get(line.id, Decimal(0)),
        )
        for line in lines
        if line.kind == "material" and line.item_id
    ]
    checks = await check_quantities(
        session,
        settings,
        material_needs=needs,
        labor_hours=Decimal(0),
        start_date=None,
        due_date=None,
        own=_own_reserved(order, lines),
    )
    if checks.shortages and settings.block_on_shortage:
        names = ", ".join(f"{s.name} ({s.number})" for s in checks.shortages)
        raise ProdError(f"Materialmangel: {names} — erst nachbestellen")
    completion = Completion(
        order_id=order.id,
        quantity=finished_quantity,
        completion_date=completion_date,
        notes=(notes or "").strip() or None,
        created_by=user_id,
    )
    session.add(completion)
    await session.flush()
    for line in lines:
        actual = actuals.get(line.id, Decimal(0))
        if actual < 0:
            raise ProdError("Ist-Mengen dürfen nicht negativ sein")
        session.add(
            CompletionLine(
                completion_id=completion.id,
                order_line_id=line.id,
                kind=line.kind,
                item_id=line.item_id,
                item_number=line.item_number,
                item_name=line.item_name,
                unit=line.unit,
                actual_quantity=actual,
            )
        )
        if line.kind == "material" and line.item_id and actual > 0:
            await book_movement(
                session,
                item_id=line.item_id,
                quantity=-actual,
                kind="issue",
                movement_date=completion_date,
                reason="Produktion",
                source="produktion.order",
                source_id=order.id,
                source_label=order.number,
                user_id=user_id,
            )
    await book_movement(
        session,
        item_id=order.product_item_id,
        quantity=finished_quantity,
        kind="receipt",
        movement_date=completion_date,
        reason="Produktion",
        source="produktion.order",
        source_id=order.id,
        source_label=order.number,
        user_id=user_id,
    )
    order.completed_quantity += finished_quantity
    if order.completed_quantity >= order.quantity:
        order.status = "done"
        order.completed_at = _now()
    # Kalkulation mit den kumulierten Ist-Mengen neu rechnen
    all_lines = (
        await session.scalars(
            select(CompletionLine)
            .join(Completion, Completion.id == CompletionLine.completion_id)
            .where(
                Completion.order_id == order.id,
                Completion.cancelled_at.is_(None),
            )
        )
    ).all()
    price_by_line = {line.id: (line.unit_price_net or Decimal(0)) for line in lines}
    cost_lines = [
        kalkulation.CostLine(
            cl.kind,
            cl.actual_quantity,
            price_by_line.get(cl.order_line_id, Decimal(0)),
        )
        for cl in all_lines
    ]
    product = await get_item(session, order.product_item_id)
    labor_hours = sum((cl.actual_quantity for cl in all_lines if cl.kind == "labor"), Decimal(0))
    _apply_costing(
        order,
        kalkulation.calculate(
            cost_lines,
            finished_quantity=order.completed_quantity,
            overhead_percent=settings.overhead_percent,
            sell_price_gross=product.price_gross if product else None,
            tax_rate_percent=product.tax_rate if product else Decimal(0),
            small_business=small_business,
        ),
        labor_hours,
    )
    await session.flush()
    return completion


async def cancel_completion(
    session,
    *,
    completion: Completion,
    reason: str,
    user_id,
) -> None:
    """Fertigmeldung stornieren: Gegenbuchungen, Auftrag wieder offen."""
    if completion.cancelled_at is not None:
        raise ProdError("Diese Fertigmeldung ist bereits storniert")
    reason = (reason or "").strip()
    if not reason:
        raise ProdError("Bitte einen Grund für das Storno angeben")
    order = await session.get(ProductionOrder, completion.order_id)
    assert order is not None
    lines = (
        await session.scalars(
            select(CompletionLine).where(CompletionLine.completion_id == completion.id)
        )
    ).all()
    for line in lines:
        if line.kind == "material" and line.item_id and line.actual_quantity > 0:
            await book_movement(
                session,
                item_id=line.item_id,
                quantity=line.actual_quantity,
                kind="issue",
                movement_date=date.today(),
                reason=f"Storno: {reason}",
                source="produktion.order",
                source_id=order.id,
                source_label=order.number,
                user_id=user_id,
            )
    await book_movement(
        session,
        item_id=order.product_item_id,
        quantity=-completion.quantity,
        kind="receipt",
        movement_date=date.today(),
        reason=f"Storno: {reason}",
        source="produktion.order",
        source_id=order.id,
        source_label=order.number,
        user_id=user_id,
    )
    completion.cancelled_at = _now()
    completion.cancel_reason = reason
    order.completed_quantity -= completion.quantity
    order.completed_at = None
    # ein stornierter Auftrag bleibt storniert; nur die Lagerbuchungen gehen zurück
    if order.status != "cancelled":
        order.status = "running" if order.completed_quantity > 0 else "planned"
    await session.flush()


async def cancel_order(session, order: ProductionOrder, reason: str) -> None:
    if order.status == "done":
        raise ProdError(
            "Ein fertiger Auftrag lässt sich nicht stornieren — erst Fertigmeldungen stornieren"
        )
    if order.status == "cancelled":
        raise ProdError("Dieser Produktionsauftrag ist bereits storniert")
    order.status = "cancelled"
    order.cancelled_at = _now()
    order.cancel_reason = (reason or "").strip() or None
    await session.flush()


def completion_defaults(
    order: ProductionOrder, lines: list[ProductionOrderLine]
) -> dict[uuid.UUID, Decimal]:
    remaining = order.quantity - order.completed_quantity
    return _completion_defaults(lines, remaining, order.quantity)


async def waste_suggestion(session, recipe_id, line_position: int) -> Decimal | None:
    """Aus fertigen Aufträgen: tatsächlichen Mehrverbrauch (%) einer Stücklistenposition."""
    order_ids = (
        await session.scalars(
            select(ProductionOrderLine.order_id)
            .join(ProductionOrder, ProductionOrder.id == ProductionOrderLine.order_id)
            .where(ProductionOrder.recipe_id == recipe_id)
        )
    ).all()
    if not order_ids:
        return None
    rows = (
        await session.execute(
            select(
                ProductionOrderLine.position,
                func.sum(ProductionOrderLine.required_quantity),
                func.sum(CompletionLine.actual_quantity),
            )
            .join(CompletionLine, CompletionLine.order_line_id == ProductionOrderLine.id)
            .join(Completion, Completion.id == CompletionLine.completion_id)
            .where(
                ProductionOrderLine.order_id.in_(list(order_ids)), Completion.cancelled_at.is_(None)
            )
            .group_by(ProductionOrderLine.position)
        )
    ).all()
    for pos, required, actual in rows:
        if pos == line_position and required and actual is not None:
            # required enthält schon den eingestellten Verschnitt; Mehrquote darüber hinaus:
            return max(Decimal(0), (actual / required - 1) * 100) if required else None
    return None
