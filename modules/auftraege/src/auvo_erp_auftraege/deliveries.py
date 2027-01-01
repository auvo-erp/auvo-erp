"""Lieferungen (seit 0.84): Lieferscheine mit Teilmengen, Rest und Storno.

Ein Lieferschein ist ein `OrderDocument` der Art `delivery_note` mit eigener Nummer
(`AT202600012-1`) und seinen Mengen je Position (`DeliveryLine`). Was geliefert ist, ergibt sich
immer aus der Summe der nicht stornierten Lieferscheine, es steht nirgends ein zweites Mal.

Lieferscheine von vor 0.84 haben keine Nummer und stehen für den ganzen Auftrag. Aufträge damit
(`DeliveryState.legacy`) behalten die alte Regel: neue Fassung statt Teillieferung.
"""

import hashlib
import json
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal

from auvo_erp import core_api
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from . import service
from .models import DeliveryLine, Order, OrderDocument, OrderLine

ZERO = Decimal(0)
KIND = "delivery_note"


class NothingOpen(ValueError):
    pass


@dataclass
class DeliveryState:
    """Lieferstand eines Auftrags."""

    legacy: int = 0  # Fassungen von vor 0.84 (ohne Nummer)
    numbered: int = 0  # Lieferscheine mit Nummer, auch stornierte
    active: int = 0  # davon nicht storniert
    quantities: dict[uuid.UUID, Decimal] = field(default_factory=dict)  # Position → geliefert

    @property
    def notes(self) -> int:
        """Gültige Lieferscheine (von vor 0.84: Fassungen)."""
        return self.legacy + self.active

    def delivered(self, line: OrderLine) -> Decimal:
        return self.quantities.get(line.id, ZERO)

    def open(self, line: OrderLine) -> Decimal:
        """Noch zu liefern; negativ bei Positionen mit negativer Menge (Rücknahme)."""
        return Decimal(line.quantity) - self.delivered(line) if deliverable(line) else ZERO


def deliverable(line: OrderLine) -> bool:
    return line.kind in service.PRICED and line.quantity != 0


async def load_states(
    session: AsyncSession, order_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, DeliveryState]:
    ids = list(order_ids)
    states = {i: DeliveryState() for i in ids}
    if not ids:
        return states
    numbered = OrderDocument.number.is_not(None)
    rows = await session.execute(
        select(
            OrderDocument.order_id,
            func.count().filter(~numbered),
            func.count().filter(numbered),
            func.count().filter(and_(numbered, OrderDocument.cancelled_at.is_(None))),
        )
        .where(OrderDocument.order_id.in_(ids), OrderDocument.kind == KIND)
        .group_by(OrderDocument.order_id)
    )
    for order_id, legacy, total, active in rows.all():
        states[order_id] = DeliveryState(legacy, total, active)
    rows = await session.execute(
        select(OrderDocument.order_id, DeliveryLine.line_id, func.sum(DeliveryLine.quantity))
        .join(DeliveryLine, DeliveryLine.document_id == OrderDocument.id)
        .where(
            OrderDocument.order_id.in_(ids),
            OrderDocument.cancelled_at.is_(None),
            DeliveryLine.line_id.is_not(None),
        )
        .group_by(OrderDocument.order_id, DeliveryLine.line_id)
    )
    for order_id, line_id, quantity in rows.all():
        states[order_id].quantities[line_id] = Decimal(quantity)
    return states


async def load_state(session: AsyncSession, order_id: uuid.UUID) -> DeliveryState:
    return (await load_states(session, [order_id]))[order_id]


def progress(order: Order, state: DeliveryState) -> str:
    """none | partial | full, bei Lieferscheinen von vor 0.84 legacy."""
    if state.legacy:
        return "legacy"
    if not state.active:
        return "none"
    return "partial" if any(state.open(ln) for ln in order.lines) else "full"


def partly_delivered():
    """SQL-Bedingung: etwas geliefert, aber noch nicht alles."""
    delivered = (
        select(func.coalesce(func.sum(DeliveryLine.quantity), 0))
        .join(OrderDocument, OrderDocument.id == DeliveryLine.document_id)
        .where(DeliveryLine.line_id == OrderLine.id, OrderDocument.cancelled_at.is_(None))
        .correlate(OrderLine)
        .scalar_subquery()
    )
    note = (
        select(OrderDocument.id)
        .where(
            OrderDocument.order_id == Order.id,
            OrderDocument.number.is_not(None),
            OrderDocument.cancelled_at.is_(None),
        )
        .correlate(Order)
        .exists()
    )
    rest = (
        select(OrderLine.id)
        .where(
            OrderLine.order_id == Order.id,
            OrderLine.kind.in_(service.PRICED),
            OrderLine.quantity != delivered,
        )
        .correlate(Order)
        .exists()
    )
    return and_(note, rest)


# ---------- Mengen wählen ----------


def choose(order: Order, state: DeliveryState, wanted: Sequence | None) -> dict[uuid.UUID, Decimal]:
    """Mengen des neuen Lieferscheins: die eingegebenen (`line_id`, `quantity`), geprüft gegen
    den offenen Rest; ohne Angabe alles, was noch offen ist."""
    still_open = {ln.id: q for ln in order.lines if (q := state.open(ln))}
    if not still_open:
        raise NothingOpen("Es ist schon alles geliefert")
    if wanted is None:
        return still_open
    chosen: dict[uuid.UUID, Decimal] = {}
    errors = []
    known = {ln.id for ln in order.lines}
    for i, w in enumerate(wanted):
        loc = ("body", "lines", i, "quantity")
        rest = still_open.get(w.line_id, ZERO)
        if w.line_id not in known or w.line_id in chosen:
            errors.append((loc, "Position nicht gefunden, bitte neu laden"))
        elif w.quantity == 0:
            continue
        elif w.quantity * rest <= 0 or abs(w.quantity) > abs(rest):
            errors.append((loc, f"Offen sind noch {core_api.format_number(rest)}"))
        else:
            chosen[w.line_id] = w.quantity
    core_api.raise_errors(errors)
    if not chosen:
        core_api.raise_errors([(("body", "lines"), "Mindestens eine Menge eintragen")])
    return chosen


# ---------- Beleg ----------


@dataclass(frozen=True)
class _Line:
    """Position mit der Menge dieser Lieferung (für die Zeilen der Vorlage)."""

    kind: str
    item_number: str | None
    name: str | None
    description: str | None
    quantity: Decimal
    unit: str | None
    unit_price_gross: Decimal = ZERO
    discount_percent: Decimal = ZERO
    tax_rate: Decimal = ZERO


def _printed(order: Order, quantities: dict[uuid.UUID, Decimal]) -> list[_Line]:
    """Gelieferte Positionen mit ihren Überschriften und Texten. Eine Überschrift erscheint nur
    mit einer Position darunter, ein Text nur, wenn die Position davor geliefert wird."""
    out: list[_Line] = []
    pending: list[_Line] = []  # Überschrift und Texte vor der ersten Position des Abschnitts
    waiting, shown = False, True
    for ln in order.lines:
        line = _Line(ln.kind, ln.item_number, ln.name, ln.description, ZERO, ln.unit)
        if ln.kind == "heading":
            pending, waiting = [line], True
        elif ln.kind == "text":
            if waiting:
                pending.append(line)
            elif shown:
                out.append(line)
        elif ln.kind in service.PRICED:
            waiting, shown = False, ln.id in quantities
            if shown:
                out += [*pending, replace(line, quantity=quantities[ln.id])]
                pending = []
    return out


def _rest_text(order: Order, state: DeliveryState, quantities: dict[uuid.UUID, Decimal]) -> str:
    """„Es folgt noch: …“ für den Schluss des Lieferscheins; leer, wenn nichts offen bleibt."""
    rest = []
    for ln in order.lines:
        left = state.open(ln) - quantities.get(ln.id, ZERO)
        if left > 0:
            unit = core_api.LINE_UNITS.get(ln.unit or "", ln.unit or "")
            rest.append(f"{core_api.format_number(left)} {unit} {ln.name or ''}".strip())
    return "\n".join(["Es folgt noch:", *rest]) if rest else ""


def _values(
    order: Order,
    state: DeliveryState,
    quantities: dict[uuid.UUID, Decimal],
    party: core_api.PartyInfo | None,
    number: str,
    day: date,
) -> tuple[dict, dict]:
    values, _ = service.document_values(order, KIND, party)
    _, rows = core_api.line_values(
        _printed(order, quantities), ZERO, small_business=order.small_business
    )
    values |= {
        "object_ref": number,
        "object_order_ref": order.number or "Entwurf",
        "object_date_delivery": core_api.format_date(day),
        "object_text_closing": _rest_text(order, state, quantities),
    }
    return values, rows


def _next(order: Order) -> int:
    return max((d.revision for d in order.documents if d.kind == KIND), default=0) + 1


async def _render(session, settings, order: Order, values, rows, user_id) -> bytes:
    return await core_api.render_document(
        session,
        settings,
        kind=service.KINDS[KIND],
        values=values,
        rows=rows,
        party_id=order.party_id,
        contact_id=order.contact_id,
        user_id=user_id,
    )


async def preview(
    session, settings, order: Order, state: DeliveryState, wanted, day: date | None, user_id
) -> bytes:
    """Lieferschein, wie er jetzt entstünde, ohne etwas aufzubewahren."""
    number = f"{order.number}-{_next(order)}" if order.number else "Entwurf"
    party = await core_api.get_party(session, order.party_id)
    chosen = choose(order, state, wanted)
    values, rows = _values(order, state, chosen, party, number, day or service.today())
    return await _render(session, settings, order, values, rows, user_id)


async def create(
    session, settings, order: Order, state: DeliveryState, wanted, day: date | None, user_id
) -> OrderDocument:
    """Lieferschein anlegen (ohne Commit). NothingOpen, wenn schon alles geliefert ist; Fehler
    der Vorlage als DocumentError/PdfError."""
    chosen = choose(order, state, wanted)
    revision = _next(order)
    number, day = f"{order.number}-{revision}", day or service.today()
    party = await core_api.get_party(session, order.party_id)
    values, rows = _values(order, state, chosen, party, number, day)
    pdf = await _render(session, settings, order, values, rows, user_id)
    stored = await core_api.save_file(
        session,
        settings,
        filename=f"{service.FILENAMES[KIND]}_{number}.pdf",
        data=pdf,
        content_type="application/pdf",
        created_by=user_id,
    )
    raw = json.dumps({"values": values, "rows": rows}, sort_keys=True, default=str)
    doc = OrderDocument(
        id=uuid.uuid4(),
        order_id=order.id,
        kind=KIND,
        revision=revision,
        number=number,
        delivery_date=day,
        file_id=stored.id,
        content_hash=hashlib.sha256(raw.encode()).hexdigest(),
        created_by=user_id,
    )
    session.add(doc)
    await session.flush()
    session.add_all(
        DeliveryLine(
            document_id=doc.id,
            line_id=ln.id,
            position=ln.position,
            name=ln.name,
            quantity=chosen[ln.id],
            unit=ln.unit,
        )
        for ln in order.lines
        if ln.id in chosen
    )
    await session.flush()
    return doc
