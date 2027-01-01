"""Teilrechnungen zu einem Auftrag (seit 0.100): Mengen vorschlagen, prüfen, Stand melden.

Eine Teilrechnung ist eine Rechnung (`kind = "invoice"`, `partial`), deren Positionen auf die des
Auftrags zeigen (`order_line_id`). Berechnet ist immer die Summe der nicht stornierten
Teilrechnungen. Der Auftrag bekommt davon eine Kopie (`auftraege.set_invoiced_quantities`),
damit er Positionen schützen und den Rest zeigen kann; sie wird nie fortgeschrieben, sondern
jedes Mal neu berechnet.

Welche Lieferscheine eine Position abrechnet (`deliveries`), ergibt das Leistungsdatum. Eine
Rechnungskorrektur gibt keine Mengen frei, ein Storno schon."""

import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from auvo_erp import core_api
from auvo_erp_auftraege import public as auftraege
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import Invoice, InvoiceLine
from .settings import RechnungenEinstellungen

ZERO = Decimal(0)
PRICED = ("item", "free")


async def allowed(session: AsyncSession) -> bool:
    conf = await core_api.module_settings(session, "rechnungen", RechnungenEinstellungen)
    return conf.partial_invoices


def _active(order_id: uuid.UUID):
    return (
        Invoice.order_id == order_id,
        Invoice.kind == "invoice",
        Invoice.partial.is_(True),
        Invoice.status != "cancelled",
    )


async def billed(
    session: AsyncSession,
    order_id: uuid.UUID,
    *,
    drafts: bool = True,
    exclude: uuid.UUID | None = None,
) -> dict[uuid.UUID, Decimal]:
    """Berechnete Menge je Position des Auftrags, auf Wunsch mit Entwürfen."""
    stmt = (
        select(InvoiceLine.order_line_id, func.sum(InvoiceLine.quantity))
        .join(Invoice, Invoice.id == InvoiceLine.invoice_id)
        .where(*_active(order_id), InvoiceLine.order_line_id.is_not(None))
        .group_by(InvoiceLine.order_line_id)
    )
    if not drafts:
        stmt = stmt.where(Invoice.finalized_at.is_not(None))
    if exclude is not None:
        stmt = stmt.where(Invoice.id != exclude)
    return {line_id: Decimal(q) for line_id, q in (await session.execute(stmt)).all()}


async def sync_order(session: AsyncSession, order_id: uuid.UUID) -> None:
    """Berechnete Mengen am Auftrag nachziehen (nach Festschreiben und Storno)."""
    await session.flush()
    quantities = await billed(session, order_id, drafts=False)
    await auftraege.set_invoiced_quantities(session, order_id, quantities)


# ---------- Vorschlag ----------


@dataclass(frozen=True)
class Row:
    line: auftraege.OrderLineInfo
    billed: Decimal  # samt Entwürfen
    open: Decimal  # höchstens noch zu berechnen
    suggested: Decimal


@dataclass(frozen=True)
class State:
    started: bool  # es gibt schon Teilrechnungen (auch Entwürfe)
    problem: str | None = None  # warum keine Teilrechnung geht
    rows: list[Row] = field(default_factory=list)


def _rest(goal: Decimal, done: Decimal) -> Decimal:
    rest = goal - done
    return rest if rest * goal > 0 else ZERO


async def load(session: AsyncSession, order: auftraege.OrderInfo) -> State:
    """Stand des Auftrags: Geliefertes, das noch nicht berechnet ist, wird vorgeschlagen."""
    others = (
        await session.execute(
            select(Invoice.kind, Invoice.partial, Invoice.number).where(
                Invoice.order_id == order.id,
                Invoice.kind.in_(("invoice", "advance", "final")),
                Invoice.status != "cancelled",
            )
        )
    ).all()
    started = any(partial for _, partial, _ in others)
    problem = None
    if any(kind == "advance" for kind, _, _ in others):
        problem = "Zu diesem Auftrag gibt es Abschläge, er wird mit der Schlussrechnung abgerechnet"
    elif whole := next((o for o in others if not o.partial), None):
        problem = f"Zu diesem Auftrag gibt es schon eine Rechnung ({whole.number or 'Entwurf'})"
    elif order.invoiced_at is not None:
        problem = f"Auftrag {order.number} ist schon abgerechnet"
    elif order.delivery_notes and not order.by_quantity:
        problem = (
            "Der Lieferschein dieses Auftrags stammt von vor Version 0.84 und gilt für den ganzen "
            "Auftrag; er lässt sich nur als Ganzes abrechnen"
        )
    done = await billed(session, order.id)
    rows = []
    for ln in order.lines:
        if ln.kind not in PRICED or ln.id is None or not ln.quantity:
            continue
        ready = ln.quantity if order.rest == "delivered" else ln.delivered
        mine = done.get(ln.id, ZERO)
        rows.append(Row(ln, mine, _rest(ln.quantity, mine), _rest(ready, mine)))
    if problem is None and not any(r.open for r in rows):
        problem = "Es ist schon alles berechnet, zum Teil in Entwürfen"
    return State(started, problem, rows)


# ---------- Positionen ----------


def choose(state: State, wanted: list | None) -> dict[uuid.UUID, Decimal]:
    """Gewählte Mengen (`line_id`, `quantity`), geprüft gegen den offenen Rest; ohne Angabe der
    Vorschlag."""
    rows = {r.line.id: r for r in state.rows}
    if wanted is None:
        chosen = {i: r.suggested for i, r in rows.items() if r.suggested}
    else:
        chosen, errors = {}, []
        for i, w in enumerate(wanted):
            loc = ("body", "lines", i, "quantity")
            row = rows.get(w.line_id)
            if row is None or w.line_id in chosen:
                errors.append((loc, "Position nicht gefunden, bitte neu laden"))
            elif w.quantity == 0:
                continue
            elif w.quantity * row.open <= 0 or abs(w.quantity) > abs(row.open):
                errors.append((loc, f"Offen sind noch {core_api.format_number(row.open)}"))
            else:
                chosen[w.line_id] = w.quantity
        core_api.raise_errors(errors)
    if not chosen:
        core_api.raise_errors([(("body", "lines"), "Mindestens eine Menge eintragen")])
    return chosen


def copy_lines(
    order: auftraege.OrderInfo, chosen: dict[uuid.UUID, Decimal] | None
) -> list[InvoiceLine]:
    """Positionen des Auftrags mit den vereinbarten Preisen. Mit `chosen` nur diese Mengen;
    Überschriften bleiben mit einer Position darunter, Texte mit der Position davor."""
    out: list[InvoiceLine] = []
    pending: list[InvoiceLine] = []
    waiting, shown = False, True
    for ln in order.lines:
        new = InvoiceLine(
            kind=ln.kind,
            item_id=ln.item_id,
            item_number=ln.item_number,
            name=ln.name,
            description=ln.description,
            quantity=ln.quantity,
            unit=ln.unit,
            unit_price_gross=ln.unit_price_gross,
            price_manual=True,  # vereinbarter Preis aus dem Auftrag
            discount_percent=ln.discount_percent,
            tax_rate=ln.tax_rate,
            is_service=ln.is_service,
        )
        if chosen is None:
            out.append(new)
        elif ln.kind == "heading":
            pending, waiting = [new], True
        elif ln.kind == "text":
            if waiting:
                pending.append(new)
            elif shown:
                out.append(new)
        elif ln.kind in PRICED:
            waiting, shown = False, ln.id in chosen
            if shown:
                new.quantity, new.order_line_id = chosen[ln.id], ln.id
                out += [*pending, new]
                pending = []
    for position, line in enumerate(out, start=1):
        line.position = position
    return out


async def allocate(session: AsyncSession, inv: Invoice) -> list[auftraege.DeliveryInfo]:
    """Den Positionen die ältesten Lieferscheine zuordnen, die noch keine andere Teilrechnung
    abrechnet. Rückgabe: die benutzten Lieferscheine."""
    assert inv.order_id is not None
    notes = await auftraege.order_deliveries(session, inv.order_id)
    free = {(n.id, line_id): q for n in notes for line_id, q in n.quantities.items()}
    rows = await session.execute(
        select(InvoiceLine.order_line_id, InvoiceLine.deliveries)
        .join(Invoice, Invoice.id == InvoiceLine.invoice_id)
        .where(*_active(inv.order_id), Invoice.id != inv.id, InvoiceLine.deliveries.is_not(None))
    )
    for line_id, parts in rows:
        for note_id, q in parts.items():
            key = (uuid.UUID(note_id), line_id)
            if key in free:
                free[key] -= Decimal(q)
    used = set()
    for line in inv.lines:
        need, parts = line.quantity, {}
        for note in notes:
            q = free.get((note.id, line.order_line_id), ZERO)
            if need * q <= 0:
                continue
            part = min(need, q, key=abs)
            free[(note.id, line.order_line_id)] -= part
            need -= part
            parts[str(note.id)] = str(part)
            used.add(note.id)
        line.deliveries = parts or None
    return [n for n in notes if n.id in used]


def service_dates(notes: list[auftraege.DeliveryInfo]) -> tuple[date, date | None]:
    days = [n.day for n in notes]
    return min(days), max(days) if max(days) > min(days) else None


def intro(notes: list[auftraege.DeliveryInfo]) -> str:
    names = [f"{n.number} vom {core_api.format_date(n.day)}" for n in notes]
    text = " und ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)
    return f"Diese Rechnung umfasst die Lieferung laut Lieferschein {text}."


# ---------- Ändern und Festschreiben ----------


def keep_links(inv: Invoice, new: list[InvoiceLine], ids: list[uuid.UUID | None]) -> None:
    """Beim Ersetzen der Positionen eines Entwurfs den Bezug zum Auftrag behalten."""
    old = {ln.id: ln for ln in inv.lines if ln.order_line_id is not None}
    for line, line_id in zip(new, ids, strict=True):
        before = old.pop(line_id, None) if line_id else None
        if before is not None and line.kind in PRICED:
            line.order_line_id = before.order_line_id


async def problems(
    session: AsyncSession, inv: Invoice, order: auftraege.OrderInfo, *, drafts: bool
) -> list[tuple[int, str]]:
    """Positionen, die mehr berechnen, als am Auftrag offen ist: (Stelle, Text)."""
    known = {ln.id: ln for ln in order.lines}
    done = await billed(session, order.id, drafts=drafts, exclude=inv.id)
    out = []
    for i, line in enumerate(inv.lines):
        if line.order_line_id is None:
            continue
        ordered = known.get(line.order_line_id)
        if ordered is None:
            out.append((i, "Diese Position gibt es im Auftrag nicht mehr"))
            continue
        if (line.item_id, line.unit) != (ordered.item_id, ordered.unit):
            out.append((i, "Artikel und Einheit müssen zum Auftrag passen"))
            continue
        rest = _rest(ordered.quantity, done.get(line.order_line_id, ZERO))
        if line.quantity * ordered.quantity <= 0 or abs(line.quantity) > abs(rest):
            out.append((i, f"Offen sind noch {core_api.format_number(rest)}"))
    return out


async def check(session: AsyncSession, inv: Invoice) -> None:
    """Vor dem Festschreiben, mit gesperrtem Auftrag. Fehler: Invalid."""
    from .service import Invalid

    assert inv.order_id is not None
    order = await auftraege.get_order(session, inv.order_id, lock=True)
    if order is None:
        raise Invalid("Der Auftrag zu dieser Teilrechnung fehlt")
    if not any(ln.order_line_id for ln in inv.lines):
        raise Invalid("Die Teilrechnung enthält keine Position des Auftrags")
    found = await problems(session, inv, order, drafts=False)
    if found:
        i, text = found[0]
        raise Invalid(f"{inv.lines[i].name or 'Position'}: {text}")
