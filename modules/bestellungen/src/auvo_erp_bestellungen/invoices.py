"""Anbindung an das Modul Eingangsrechnungen (optional): Rechnung zur Bestellung, Abgleich.

- Zugeordnet werden Rechnungen und Gutschriften desselben Lieferanten, auch schon im Entwurf. Eine
  Rechnung kann mehrere Bestellungen abdecken und umgekehrt.
- Der Abgleich gibt nur Hinweise; Buchen und Überweisen bleiben immer möglich.
- Wird die Rechnung storniert, löst der Haken die Zuordnung.
"""

import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from auvo_erp import core_api
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from .matching import ZERO, Entry, Match, Rest, match
from .models import InvoiceLineChoice, InvoiceLink, PurchaseOrder, PurchaseOrderLine
from .settings import BestellungenSettings

try:
    from auvo_erp_eingangsrechnungen import public as _invoices
except ImportError:  # Modul Eingangsrechnungen nicht installiert
    _invoices = None

PLACED = ("ordered", "partial", "received")


def installed() -> bool:
    return _invoices is not None and hasattr(_invoices, "document_text")


async def api(session: AsyncSession):
    """Schnittstelle der Eingangsrechnungen, wenn installiert und im Mandanten aktiv."""
    if not installed() or not await core_api.module_active(session, "eingangsrechnungen"):
        return None
    return _invoices


# ---------- Laden ----------


@dataclass
class Bundle:
    """Bestellungen und Belege, die zusammenhängen, mit verteilten Positionen."""

    orders: list[PurchaseOrder] = field(default_factory=list)
    invoices: list = field(default_factory=list)  # InvoiceInfo, ohne stornierte
    links: set[tuple[uuid.UUID, uuid.UUID]] = field(default_factory=set)  # (Bestellung, Beleg)
    # von Hand: (Beleg, Position) → Bestellposition oder None (Nebenkosten)
    chosen: dict[tuple[uuid.UUID, int], uuid.UUID | None] = field(default_factory=dict)
    result: Match = field(default_factory=Match)

    def invoices_of(self, order_id: uuid.UUID) -> list:
        return [i for i in self.invoices if (order_id, i.id) in self.links]

    def orders_of(self, invoice_id: uuid.UUID) -> list[PurchaseOrder]:
        return [o for o in self.orders if (o.id, invoice_id) in self.links]


async def load(
    session: AsyncSession,
    *,
    order_ids: Sequence[uuid.UUID] = (),
    invoice_id: uuid.UUID | None = None,
    booked_only: bool = False,
) -> Bundle:
    """Alles laden, was über gemeinsame Belege mit diesen Bestellungen (oder dem Beleg)
    zusammenhängt; nur so stimmt die Verteilung der Mengen."""
    bundle = Bundle()
    ei = await api(session)
    orders = set(order_ids)
    ids = {invoice_id} if invoice_id else set()
    while ei is not None:
        rows = (
            await session.execute(
                select(InvoiceLink.order_id, InvoiceLink.invoice_id).where(
                    InvoiceLink.order_id.in_(orders) | InvoiceLink.invoice_id.in_(ids)
                )
            )
        ).all()
        found = {(o, i) for o, i in rows}
        orders |= {o for o, _i in found}
        ids |= {i for _o, i in found}
        if found == bundle.links:
            break
        bundle.links = found
    if orders:
        bundle.orders = list(
            await session.scalars(
                select(PurchaseOrder)
                .where(PurchaseOrder.id.in_(orders))
                .order_by(PurchaseOrder.order_date, PurchaseOrder.created_at)
            )
        )
    if ei is None:
        return bundle
    for i in ids:
        info = await ei.get_invoice(session, i)
        if info is None or info.status == "cancelled":
            continue
        if booked_only and info.status == "draft":
            continue
        bundle.invoices.append(info)
    # Rechnungen füllen vor Gutschriften, ältere vor neueren, Entwürfe zuletzt
    bundle.invoices.sort(
        key=lambda i: (
            i.kind == "credit_note",
            i.status == "draft",
            i.invoice_date or date.max,
            i.number or "",
        )
    )
    choices = await session.scalars(
        select(InvoiceLineChoice).where(InvoiceLineChoice.invoice_id.in_(ids))
    )
    names = {(i.id, ln.position): ln.name for i in bundle.invoices for ln in i.lines}
    bundle.chosen = {
        (c.invoice_id, c.position): c.order_line_id
        for c in choices
        if names.get((c.invoice_id, c.position)) == c.name
    }
    # Jeder Beleg sieht nur die Positionen seiner Bestellungen
    lines = [x for o in bundle.orders for x in o.lines]
    allowed = {i.id: {o.id for o in bundle.orders_of(i.id)} for i in bundle.invoices}
    bundle.result = match(lines, bundle.invoices, bundle.chosen, allowed)
    return bundle


# ---------- Abgleich ----------


@dataclass(frozen=True)
class Hint:
    level: str  # warn | info
    text: str


def _qty(value: Decimal) -> str:
    return core_api.format_number(value)


def price_hint(
    line: PurchaseOrderLine, entry: Entry, settings: BestellungenSettings
) -> Hint | None:
    """Teurer als bestellt, über beiden Grenzen; günstiger ist kein Hinweis."""
    if line.price_net is None or entry.unit_differs or entry.quantity <= 0:
        return None
    more = entry.unit_net - line.price_net
    if more <= 0 or more * entry.quantity < settings.price_amount:
        return None
    percent = more / line.price_net * 100 if line.price_net else None
    if percent is not None and percent < settings.price_percent:
        return None
    # wie Einzelpreise sonst: zwei Stellen, bei Bedarf vier
    prices = (line.price_net, entry.unit_net)
    old, new = (core_api.format_money(v.quantize(Decimal("0.01"))) for v in prices)
    if old == new:
        old, new = (_qty(v.quantize(Decimal("0.0001"))) for v in prices)
    return Hint(
        "warn",
        f"Preis {new} € statt {old} €, zusammen "
        f"{core_api.format_money((more * entry.quantity).quantize(Decimal('0.01')))} € mehr",
    )


def line_hints(
    order: PurchaseOrder,
    line: PurchaseOrderLine,
    entries: Sequence[Entry],
    charged: Decimal,
    settings: BestellungenSettings,
) -> list[Hint]:
    """Hinweise zu einer Bestellposition. `entries`: die Teile des betrachteten Belegs (oder
    aller), `charged`: berechnete Menge über alle Belege."""
    hints: list[Hint] = []
    for e in entries:
        hint = price_hint(line, e, settings)
        if hint is not None and hint not in hints:
            hints.append(hint)
    if any(e.unit_differs for e in entries):
        hints.append(Hint("warn", "Andere Einheit als bestellt, bitte Menge selbst vergleichen"))
        return hints
    if not entries:
        return hints
    if charged > line.quantity:
        hints.append(Hint("warn", f"{_qty(charged - line.quantity)} mehr berechnet als bestellt"))
    if charged > line.received:
        missing = _qty(charged - line.received)
        if order.status == "ordered":  # Rechnung kam vor der Ware
            hints.append(Hint("info", f"{missing} berechnet, aber noch nicht geliefert"))
        else:
            hints.append(Hint("warn", f"{missing} mehr berechnet als geliefert"))
    return hints


@dataclass(frozen=True)
class Row:
    order: PurchaseOrder
    line: PurchaseOrderLine
    charged: Decimal  # über alle Belege
    here: Decimal  # auf dem betrachteten Beleg
    unit_net: Decimal | None  # Preis laut Beleg, bei mehreren der höchste
    net: Decimal
    hints: list[Hint]


def rows_of(
    bundle: Bundle,
    orders: Sequence[PurchaseOrder],
    settings: BestellungenSettings,
    invoice_id: uuid.UUID | None = None,
) -> list[Row]:
    rows = []
    for order in orders:
        for line in order.lines:
            every = [e for e in bundle.result.entries if e.line_id == line.id]
            entries = [e for e in every if invoice_id in (None, e.invoice_id)]
            charged = sum((e.quantity for e in every), ZERO)
            rows.append(
                Row(
                    order,
                    line,
                    charged,
                    sum((e.quantity for e in entries), ZERO),
                    max((e.unit_net for e in entries if not e.unit_differs), default=None),
                    sum((e.net for e in entries), ZERO),
                    line_hints(order, line, entries, charged, settings),
                )
            )
    return rows


def rest_of(bundle: Bundle, invoice_id: uuid.UUID) -> list[Rest]:
    return [r for r in bundle.result.rest if r.invoice_id == invoice_id]


# ---------- Zuordnen ----------


def on_document(reference: str | None, text: str) -> bool:
    """Steht die Nummer als eigenes Wort im Text? Sehr kurze Nummern sagen nichts aus."""
    reference = (reference or "").strip()
    if len(reference) < 4:
        return False
    pattern = rf"(?<![0-9A-Za-z]){re.escape(reference)}(?![0-9A-Za-z])"
    return re.search(pattern, text, re.IGNORECASE) is not None


@dataclass(frozen=True)
class Choice:
    order: PurchaseOrder
    reason: str | None  # warum vorgeschlagen; None: nur zur Auswahl


async def choices(session: AsyncSession, settings, info) -> list[Choice]:
    """Bestellungen des Lieferanten, die noch nicht zugeordnet sind; Vorschläge zuerst."""
    ei = await api(session)
    if ei is None or info.party_id is None:
        return []
    linked = select(InvoiceLink.order_id).where(InvoiceLink.invoice_id == info.id)
    orders = list(
        await session.scalars(
            select(PurchaseOrder)
            .where(
                PurchaseOrder.party_id == info.party_id,
                PurchaseOrder.status.in_(PLACED),
                PurchaseOrder.id.not_in(linked),
            )
            .order_by(PurchaseOrder.order_date.desc(), PurchaseOrder.created_at.desc())
            .limit(100)
        )
    )
    if not orders:
        return []
    text = await ei.document_text(session, settings, info.id)
    charged = set(
        await session.scalars(
            select(InvoiceLink.order_id).where(InvoiceLink.order_id.in_([o.id for o in orders]))
        )
    )
    items = {ln.item_id for ln in info.lines if ln.item_id is not None}
    found = []
    for o in orders:
        reason = None
        number = next((n for n in (o.number, o.supplier_reference) if on_document(n, text)), None)
        if number:
            reason = f"Nummer {number} steht auf der Rechnung"
        elif o.id not in charged and items & {x.item_id for x in o.lines}:
            reason = "Gleiche Artikel, noch ohne Rechnung"
        found.append(Choice(o, reason))
    found.sort(key=lambda c: (c.reason is None, not (c.reason or "").startswith("Nummer")))
    return found


async def link(session: AsyncSession, info, order: PurchaseOrder) -> None:
    """Beleg einer Bestellung zuordnen; ValueError mit Grund, wenn das nicht passt."""
    if info.status == "cancelled":
        raise ValueError("Der Beleg ist storniert")
    if info.party_id is None:
        raise ValueError("Erst den Lieferanten an der Rechnung eintragen und speichern")
    if order.party_id != info.party_id:
        raise ValueError("Die Bestellung gehört zu einem anderen Lieferanten")
    if order.status not in PLACED:
        raise ValueError("Nur bestellte Ware lässt sich einer Rechnung zuordnen")
    exists = await session.scalar(
        select(InvoiceLink.id).where(
            InvoiceLink.order_id == order.id, InvoiceLink.invoice_id == info.id
        )
    )
    if exists is None:
        session.add(InvoiceLink(order_id=order.id, invoice_id=info.id))
        await session.flush()


async def unlink(session: AsyncSession, invoice_id: uuid.UUID, order_id: uuid.UUID) -> None:
    await session.execute(
        delete(InvoiceLink).where(
            InvoiceLink.invoice_id == invoice_id, InvoiceLink.order_id == order_id
        )
    )
    # von Hand gewählte Positionen dieser Bestellung sind damit hinfällig
    await session.execute(
        delete(InvoiceLineChoice).where(
            InvoiceLineChoice.invoice_id == invoice_id,
            InvoiceLineChoice.order_line_id.in_(
                select(PurchaseOrderLine.id).where(PurchaseOrderLine.order_id == order_id)
            ),
        )
    )


async def choose(
    session: AsyncSession, info, position: int, order_line_id: uuid.UUID | None
) -> None:
    """Rechnungsposition von Hand zuordnen; ohne Bestellposition: Nebenkosten."""
    name = next((ln.name for ln in info.lines if ln.position == position), None)
    if name is None:
        raise ValueError("Position nicht gefunden")
    if order_line_id is not None:
        allowed = await session.scalar(
            select(PurchaseOrderLine.id)
            .join(InvoiceLink, InvoiceLink.order_id == PurchaseOrderLine.order_id)
            .where(PurchaseOrderLine.id == order_line_id, InvoiceLink.invoice_id == info.id)
        )
        if allowed is None:
            raise ValueError("Die Bestellposition gehört nicht zu einer zugeordneten Bestellung")
    await reset(session, info.id, position)
    session.add(
        InvoiceLineChoice(
            invoice_id=info.id, position=position, name=name, order_line_id=order_line_id
        )
    )
    await session.flush()


async def reset(session: AsyncSession, invoice_id: uuid.UUID, position: int) -> None:
    await session.execute(
        delete(InvoiceLineChoice).where(
            InvoiceLineChoice.invoice_id == invoice_id, InvoiceLineChoice.position == position
        )
    )


class InvoiceHook:
    """Haken der Eingangsrechnungen: Hinweise beim Buchen, Zuordnung lösen beim Storno."""

    async def invoice_changed(self, session: AsyncSession, invoice, *, event: str) -> Sequence[str]:
        if event == "cancelled":
            for model in (InvoiceLink, InvoiceLineChoice):
                await session.execute(delete(model).where(model.invoice_id == invoice.id))
            return []
        bundle = await load(session, invoice_id=invoice.id)
        orders = bundle.orders_of(invoice.id)
        if not orders:
            waiting = invoice.kind == "invoice" and await session.scalar(
                select(PurchaseOrder.id)
                .where(
                    PurchaseOrder.party_id == invoice.party_id,
                    PurchaseOrder.status.in_(PLACED),
                    PurchaseOrder.id.not_in(select(InvoiceLink.order_id)),
                )
                .limit(1)
            )
            if not waiting:
                return []
            return [
                "Bestellungen: Zu diesem Lieferanten gibt es Bestellungen ohne Rechnung. "
                "Zuordnen im Tab „Bestellung“."
            ]
        settings = await core_api.module_settings(session, None, BestellungenSettings)
        warnings = sum(
            1
            for r in rows_of(bundle, orders, settings, invoice.id)
            if any(h.level == "warn" for h in r.hints)
        ) + sum(1 for r in rest_of(bundle, invoice.id) if not r.extra)
        if not warnings:
            return []
        count = "1 Position weicht" if warnings == 1 else f"{warnings} Positionen weichen"
        return [f"Bestellungen: {count} von der Bestellung ab, siehe Tab „Bestellung“."]
