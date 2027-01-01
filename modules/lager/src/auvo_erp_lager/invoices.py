"""Eingangsrechnungen im Lager (seit 0.3): Wareneingang mit einer Rechnung verknüpfen.

Eingangsrechnungen ist optional (ab 0.8 mit `register_invoice_hook`). Regeln (entschieden
12.12.2026):

- Verknüpft werden nur **gebuchte, nicht stornierte Rechnungen** desselben Lieferanten. Eine
  Rechnung kann mehrere Wareneingänge haben (Teillieferungen), ein Wareneingang höchstens eine
  Rechnung. Die Verknüpfung ändert keinen Bestand und ist auch nach dem Buchen änderbar.
- Das Buchen einer Rechnung bucht **nichts** ein (die Ware kommt meist vorher mit dem
  Lieferschein); es gibt nur den Knopf „Wareneingang anlegen“ mit den offenen Mengen.
- Abgleich je Artikel: berechnet = Positionen mit Artikel in der Einheit des Artikels (nur
  lagerfähige, geführte Artikel), eingegangen = gebuchte, verknüpfte Wareneingänge.
  Abweichungen sind nur Hinweise.
- Gutschriften und Rücksendungen bleiben außen vor (Korrektur mit Grund).
- Wird die Rechnung storniert, löst der Haken die Verknüpfung; die Wareneingänge bleiben.
"""

import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal

from auvo_erp import core_api
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from . import service
from .models import LagerReceipt, LagerReceiptLine
from .service import ZERO, Settings, qty_text

try:
    from auvo_erp_eingangsrechnungen import public as _invoices
except ImportError:  # Modul Eingangsrechnungen nicht installiert
    _invoices = None


def installed() -> bool:
    return _invoices is not None and hasattr(_invoices, "register_invoice_hook")


async def api(session: AsyncSession):
    """Schnittstelle der Eingangsrechnungen, wenn installiert (ab 0.8) und im Mandanten aktiv."""
    if not installed() or not await core_api.module_active(session, "eingangsrechnungen"):
        return None
    return _invoices


def linkable(info) -> bool:
    return info.kind == "invoice" and info.status not in ("draft", "cancelled")


async def check_link(session: AsyncSession, invoice_id: uuid.UUID, party_id: uuid.UUID | None):
    """Rechnung für eine Verknüpfung prüfen; Rückgabe InvoiceInfo, sonst ValueError mit Grund."""
    ei = await api(session)
    if ei is None:
        raise ValueError("Das Modul Eingangsrechnungen ist nicht aktiv")
    info = await ei.get_invoice(session, invoice_id)
    if info is None:
        raise ValueError("Eingangsrechnung nicht gefunden")
    if not linkable(info):
        raise ValueError("Nur gebuchte, nicht stornierte Rechnungen lassen sich verknüpfen")
    if party_id is None:
        raise ValueError("Erst den Lieferanten wählen")
    if info.party_id != party_id:
        raise ValueError("Die Rechnung gehört zu einem anderen Lieferanten")
    return info


@dataclass
class Comparison:
    """Abgleich einer Rechnung mit ihren Wareneingängen."""

    invoiced: dict[uuid.UUID, Decimal] = field(default_factory=dict)
    received: dict[uuid.UUID, Decimal] = field(default_factory=dict)
    hints: list[str] = field(default_factory=list)  # z. B. Einheit passt nicht
    names: dict[uuid.UUID, tuple[str, str]] = field(default_factory=dict)  # Nummer, Name

    def open_of(self, item_id: uuid.UUID) -> Decimal:
        return max(self.invoiced.get(item_id, ZERO) - self.received.get(item_id, ZERO), ZERO)


async def invoiced_of(session: AsyncSession, info, comp: Comparison) -> None:
    """Berechnete Mengen je Artikel aus den Positionen der Rechnung."""
    ids = {ln.item_id for ln in info.lines if ln.item_id is not None}
    products = await service.products_by_id(session, ids)
    config = await service.settings_of(session, list(products))
    result: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    for ln in info.lines:
        item = products.get(ln.item_id) if ln.item_id else None
        if item is None or not config.get(item.id, Settings()).tracked or ln.quantity <= 0:
            continue
        comp.names[item.id] = (item.number, item.display_name)
        if ln.unit not in (None, item.unit):
            comp.hints.append(
                f"Position {ln.position} ({ln.name}): Einheit passt nicht zum Artikel, "
                "bitte von Hand einbuchen"
            )
            continue
        result[item.id] += Decimal(ln.quantity)
    comp.invoiced = dict(result)


async def received_of(
    session: AsyncSession, invoice_id: uuid.UUID, *, extra: LagerReceipt | None = None
) -> dict[uuid.UUID, Decimal]:
    """Eingegangene Mengen je Artikel (gebuchte, verknüpfte Wareneingänge); `extra` zählt einen
    Entwurf mit, als wäre er gebucht."""
    rows = await session.execute(
        select(LagerReceiptLine.item_id, func.sum(LagerReceiptLine.quantity))
        .join(LagerReceipt, LagerReceipt.id == LagerReceiptLine.receipt_id)
        .where(LagerReceipt.invoice_id == invoice_id, LagerReceipt.status == "booked")
        .group_by(LagerReceiptLine.item_id)
    )
    result: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    for item_id, quantity in rows.all():
        result[item_id] += Decimal(quantity)
    if extra is not None and extra.status == "draft":
        for line in extra.lines:
            result[line.item_id] += line.quantity
    return dict(result)


async def compare(session: AsyncSession, info, *, extra: LagerReceipt | None = None) -> Comparison:
    comp = Comparison()
    await invoiced_of(session, info, comp)
    comp.received = await received_of(session, info.id, extra=extra)
    return comp


async def deviations(session: AsyncSession, receipt: LagerReceipt) -> list[str]:
    """Hinweise zu einem verknüpften Wareneingang: mehr als berechnet, nicht in der Rechnung."""
    if receipt.invoice_id is None or receipt.status == "cancelled":
        return []
    ei = await api(session)
    info = await ei.get_invoice(session, receipt.invoice_id) if ei else None
    if info is None:
        return []
    comp = await compare(session, info, extra=receipt)
    result: list[str] = []
    for line in receipt.lines:
        if line.item_id in comp.names and line.item_id not in comp.invoiced:
            continue  # Einheit passt nicht: steht schon in den Hinweisen der Rechnung
        invoiced = comp.invoiced.get(line.item_id)
        received = comp.received.get(line.item_id, ZERO)
        label = f"{line.item_number} {line.item_name}"
        if invoiced is None:
            result.append(f"{label}: nicht in der Rechnung {info.number}")
        elif received > invoiced:
            result.append(
                f"{label}: mehr als berechnet (berechnet {qty_text(invoiced)}, "
                f"eingegangen {qty_text(received)})"
            )
    return list(dict.fromkeys(result))


class InvoiceHook:
    """Haken für Eingangsrechnungen (ab 0.8): Hinweis beim Buchen, Verknüpfung lösen beim
    Storno."""

    async def invoice_changed(self, session: AsyncSession, invoice, *, event: str) -> Sequence[str]:
        if invoice.kind != "invoice":
            return []
        if event == "cancelled":
            receipts = (
                await session.scalars(
                    select(LagerReceipt)
                    .where(LagerReceipt.invoice_id == invoice.id)
                    .order_by(LagerReceipt.created_at)
                )
            ).all()
            notes: list[str] = []
            for r in receipts:
                r.invoice_id = None
                r.invoice_number = None
                if r.status == "booked":
                    notes.append(
                        f"Wareneingang {r.number} bleibt gebucht; die Verknüpfung mit der "
                        "Rechnung ist gelöst"
                    )
            return notes
        if event == "booked":
            comp = Comparison()
            await invoiced_of(session, invoice, comp)
            if comp.invoiced or comp.hints:
                return [
                    f"Lager: {len(comp.names)} Artikel aus der Rechnung. Wareneingang über die "
                    "Karte „Lager“ anlegen oder zuordnen."
                ]
        return []
