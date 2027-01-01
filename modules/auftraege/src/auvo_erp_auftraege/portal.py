"""Aufträge mit Lieferstand in der Übersicht des Kundenportals (seit 0.87)."""

import uuid

from auvo_erp import core_api
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from . import deliveries, service, shipping
from .models import Order, OrderDocument

STATUS = {
    "confirmed": "Bestätigt",
    "in_progress": "In Arbeit",
    "done": "Erledigt",
    "cancelled": "Storniert",
}


def status_text(order: Order, state: deliveries.DeliveryState) -> tuple[str, str]:
    """Stand für den Kunden und Farbe."""
    if order.status == "cancelled":
        return STATUS["cancelled"], "neutral"
    progress = deliveries.progress(order, state)
    if progress in ("full", "legacy") or order.rest == "delivered":
        return "Geliefert", "good"
    if order.status == "done":
        return STATUS["done"], "good"
    if progress == "partial":
        return "Teilweise geliefert", "neutral"
    return STATUS[order.status], "neutral"


class OrderHandler:
    """Auftrag im Kundenportal (`auvo_erp_portal.public.PortalHandler`), nur zum Ansehen."""

    async def overview(self, session, party_ids, *, target_id=None):
        from auvo_erp_portal import public as portal

        stmt = (
            select(Order)
            .where(
                Order.party_id.in_(party_ids), Order.status.in_(STATUS), Order.number.is_not(None)
            )
            .options(selectinload(Order.lines))
            .order_by(Order.order_date.desc(), Order.number.desc())
        )
        if target_id is not None:
            stmt = stmt.where(Order.id == target_id)
        orders = list(await session.scalars(stmt.limit(portal.OVERVIEW_LIMIT)))
        states = await deliveries.load_states(session, [o.id for o in orders])
        out = []
        for o in orders:
            status, tone = status_text(o, states[o.id])
            out.append(
                portal.PortalEntry(
                    id=o.id,
                    party_id=o.party_id,
                    group="Aufträge",
                    title=f"Auftrag {o.number}",
                    text=o.subject,
                    day=o.order_date,
                    amount=f"{core_api.format_money(o.total_gross)} €",
                    status=status,
                    tone=tone,
                )
            )
        return out

    async def _documents(self, session, order_id: uuid.UUID) -> list[OrderDocument]:
        """Verschickte Auftragsbestätigung (neueste Fassung) und gültige Lieferscheine."""
        rows = await session.scalars(
            select(OrderDocument)
            .where(OrderDocument.order_id == order_id, OrderDocument.cancelled_at.is_(None))
            .order_by(OrderDocument.kind, OrderDocument.revision)
        )
        latest: dict[tuple, OrderDocument] = {}
        for d in rows:
            if d.kind == "confirmation" and d.sent_at is None:
                continue
            latest[d.kind, d.number] = d
        return list(latest.values())

    async def load(self, session, target_id):
        from auvo_erp_portal import public as portal

        order = await session.scalar(
            select(Order)
            .where(Order.id == target_id, Order.status.in_(STATUS))
            .options(selectinload(Order.lines))
        )
        if order is None:
            return None
        state = await deliveries.load_state(session, order.id)
        _, rows = service.document_values(order, "confirmation", None)
        lines = []
        for line, r in zip(order.lines, rows["lines"], strict=True):
            note = None
            done = state.delivered(line)
            if done:
                part = core_api.format_number(done)
                note = f"geliefert: {part} von {core_api.format_number(line.quantity)}"
            pos, label = r["line_pos"], r["line_product_label"]
            total = r["line_price_ttc_locale"]
            lines.append(
                portal.PortalLine(
                    title=f"{pos}. {label}" if pos else label,
                    text=r["line_desc"] or None,
                    quantity=f"{r['line_qty']} {r['line_unit']}".strip(),
                    total=f"{total} €" if total else "",
                    note=note,
                )
            )
        if order.discount_percent:
            lines.append(
                portal.PortalLine(
                    title=f"abzüglich {core_api.format_number(order.discount_percent)} % Rabatt"
                )
            )
        facts = [f"vom {core_api.format_date(order.order_date)}", status_text(order, state)[0]]
        open_order = order.status in ("confirmed", "in_progress")
        if order.delivery_date and open_order and deliveries.progress(order, state) != "full":
            facts.append(f"geplant für {core_api.format_date(order.delivery_date)}")
        if order.customer_reference:
            facts.append(f"Ihr Zeichen {order.customer_reference}")
        return portal.PortalItem(
            title=f"Auftrag {order.number}",
            reference=" · ".join(facts),
            message=order.subject,
            files=[
                portal.PortalFile(
                    d.id,
                    f"{service.TITLES[d.kind]} {d.number or order.number}",
                    "application/pdf",
                    0,
                )
                for d in await self._documents(session, order.id)
            ],
            files_as_list=True,
            lines=lines,
            shipping=[
                portal.PortalShipping(
                    text=f"{'Abholung' if s.pickup else 'Verschickt'} am "
                    f"{core_api.format_date(s.shipped_on)}"
                    + ("" if s.pickup else f" · {s.carrier or s.method_name}"),
                    number=s.tracking_number,
                    url=s.tracking_url,
                )
                for s in await shipping.shipments_of(session, order.id)
                if not s.document_cancelled and s.label_state in (None, "bought")
            ],
            total=f"{core_api.format_money(order.total_gross)} €",
            total_note="Kein Ausweis der Umsatzsteuer (Kleinunternehmer, § 19 UStG)"
            if order.small_business
            else "ohne Umsatzsteuer"
            if order.tax_case
            else f"inkl. {core_api.format_money(order.total_vat)} € Umsatzsteuer",
        )

    async def read_file(self, session, settings, target_id, file_id):
        from auvo_erp_portal import public as portal

        found = await self._documents(session, target_id)
        doc = next((d for d in found if d.id == file_id), None)
        if doc is None:
            return None
        info, data = await core_api.read_file(session, settings, doc.file_id)
        return portal.PortalFile(doc.id, info.filename, "application/pdf", len(data)), data

    async def answer(self, session, settings, target_id, **_) -> None:
        raise ValueError("Auf einen Auftrag lässt sich hier nicht antworten.")
