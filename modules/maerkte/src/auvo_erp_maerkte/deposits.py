"""Anzahlungen: eine Zeile der Kasse als Zahlung einer Rechnung eintragen.

Der Betrag zählt dann bei der Rechnung (Modul Rechnungen) und nicht mehr als Umsatz des Markts.
Wird die Zahlung dort entfernt, zählt er wieder hier.
"""

import uuid
from collections.abc import Iterable
from decimal import Decimal

from auvo_erp import core_api
from sqlalchemy.ext.asyncio import AsyncSession

from .models import Sale, SaleLine
from .service import MarketError, day_of

try:
    from auvo_erp_rechnungen import public as _invoices
except ImportError:  # Modul Rechnungen nicht installiert
    _invoices = None

SOURCE = "maerkte"


async def invoices_api(session: AsyncSession):
    """Schnittstelle des Moduls Rechnungen, wenn installiert und aktiv."""
    if _invoices is None or not await core_api.module_active(session, "rechnungen"):
        return None
    return _invoices


async def payments(session: AsyncSession, lines: Iterable[SaleLine]) -> dict[uuid.UUID, object]:
    """Zahlungen der Anzahlungen, die es in den Rechnungen noch gibt: Zahlung → Angaben."""
    ids = [x.payment_id for x in lines if x.payment_id is not None]
    api = await invoices_api(session)
    if api is None or not ids:
        return {}
    return {p.id: p for p in await api.payments_by_ids(session, ids)}


async def open_invoices(session: AsyncSession, q: str) -> list:
    """Offene Rechnungen mit Kundennamen, Abschläge zuerst; Suche über Nummer, Auftrag, Name."""
    api = await invoices_api(session)
    if api is None:
        return []
    needle, out = q.strip().casefold(), []
    names: dict[uuid.UUID, str] = {}
    for inv in await api.open_invoices(session):
        if inv.kind == "cancellation" or inv.amount_due <= inv.paid_amount:
            continue
        if inv.party_id not in names:
            party = await core_api.get_party(session, inv.party_id)
            names[inv.party_id] = party.display_name if party else ""
        text = " ".join((inv.number or "", inv.order_number or "", names[inv.party_id]))
        if needle in text.casefold():
            out.append((inv, names[inv.party_id]))
    return sorted(out, key=lambda r: r[0].kind != "advance")[:20]


async def assign(
    session: AsyncSession, line: SaleLine, sale: Sale, invoice_id: uuid.UUID, user_id: uuid.UUID
) -> None:
    api = await invoices_api(session)
    if api is None:
        raise MarketError("Das Modul Rechnungen ist nicht aktiv")
    inv = await api.get_invoice(session, invoice_id)
    if inv is None:
        raise MarketError("Rechnung nicht gefunden")
    rest = inv.amount_due - inv.paid_amount
    if line.amount > max(rest, Decimal(0)):
        raise MarketError(
            f"Zu {inv.number or 'dieser Rechnung'} sind nur noch {core_api.format_money(rest)} € "
            "offen, kassiert wurde mehr"
        )
    await release(session, line)
    try:
        [payment] = await api.record_payment(
            session,
            invoice_id,
            paid_on=day_of(sale.sold_at),
            amount=line.amount,
            source=SOURCE,
            source_ref=str(line.id),
            method="card" if sale.card else "cash" if sale.cash else "other",
            note=f"Markt, Beleg {sale.number}" if sale.number is not None else "Markt",
            created_by=user_id,
        )
    except api.PaymentError as exc:
        raise MarketError(str(exc)) from exc
    await session.flush()
    line.assignment, line.item_id = "deposit", None
    line.invoice_id, line.payment_id = invoice_id, payment.id


async def release(session: AsyncSession, line: SaleLine) -> None:
    """Zuordnung lösen und die Zahlung in der Rechnung entfernen, falls es sie noch gibt."""
    if line.payment_id is not None and (api := await invoices_api(session)) is not None:
        await api.delete_payment(session, line.payment_id)
    elif line.payment_id is not None:
        raise MarketError("Dafür muss das Modul Rechnungen aktiv sein")
    line.assignment, line.item_id = "open", None
    line.invoice_id = line.payment_id = None
