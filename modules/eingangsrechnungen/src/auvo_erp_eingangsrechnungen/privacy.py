"""Auskunft und Löschung: Belege, Überweisungen und gelernte Zuordnungen eines Lieferanten
(seit 0.70)."""

import uuid
from collections.abc import Sequence
from datetime import date

from auvo_erp import core_api
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import selectinload

from . import service
from .models import (
    PurchaseAccountRule,
    PurchaseInvoice,
    PurchaseItemRule,
    PurchasePayment,
    PurchaseTransfer,
)


def _euro(value) -> str:
    return f"{core_api.format_money(value)} €"


def _day(i: PurchaseInvoice) -> date:
    return i.invoice_date or i.created_at.astimezone().date()


def _invoice(i: PurchaseInvoice, counts_from: date) -> core_api.PrivacyItem:
    draft = i.status == "draft"
    rest = service.open_amount(i)
    return core_api.PrivacyItem(
        i.id,
        f"Eingangsrechnung {i.number or i.supplier_number or '(Entwurf)'}",
        _day(i),
        "none" if draft else "document",
        {
            "Betrag": _euro(i.total_gross),
            "Nummer des Lieferanten": i.supplier_number,
            "Lieferant laut Beleg": i.supplier_name,
            "IBAN": i.iban,
            "Zahlungen": ", ".join(
                f"{core_api.format_date(p.paid_on)} {_euro(p.amount)}" for p in i.payments
            ),
            "Notizen": i.notes,
        },
        files=tuple(core_api.PrivacyFile(f.file_id, f.filename) for f in i.files),
        entity_type="eingangsrechnungen.invoice",
        blocker=f"noch offen: {_euro(rest)}" if not draft and rest else None,
        counts_from=counts_from,
    )


async def collect(session, party_id: uuid.UUID) -> list[core_api.PrivacyItem]:
    found = await session.scalars(
        select(PurchaseInvoice)
        .where(PurchaseInvoice.party_id == party_id)
        .options(selectinload(PurchaseInvoice.payments), selectinload(PurchaseInvoice.files))
        .order_by(PurchaseInvoice.invoice_date)
    )
    invoices = list(found.unique())
    found_transfers = await session.scalars(
        select(PurchaseTransfer)
        .where(PurchaseTransfer.party_id == party_id)
        .options(selectinload(PurchaseTransfer.items))
        .order_by(PurchaseTransfer.created_at)
    )
    transfers = list(found_transfers.unique())
    # Gutschrift, Verrechnung und Überweisung laufen mit ihrer Rechnung ab
    days = {i.id: max([_day(i), *(p.paid_on for p in i.payments)]) for i in invoices}
    days |= {t.id: t.created_at.astimezone().date() for t in transfers}
    links = [(i.id, i.credit_for_id) for i in invoices]
    links += [(i.id, p.related_invoice_id) for i in invoices for p in i.payments]
    links += [(t.id, x.invoice_id) for t in transfers for x in t.items]
    counts = core_api.linked_days(days, links)
    items = [_invoice(i, counts[i.id]) for i in invoices]
    items += [
        core_api.PrivacyItem(
            t.id,
            f"Vorbereitete Überweisung über {_euro(t.amount)}",
            t.created_at.astimezone().date(),
            "document",
            {"Empfänger": t.recipient, "IBAN": t.iban, "Verwendungszweck": t.reference},
            entity_type="eingangsrechnungen.transfer",
            counts_from=counts[t.id],
        )
        for t in transfers
    ]
    rules = 0
    for model in (PurchaseItemRule, PurchaseAccountRule):
        rules += (
            await session.scalar(
                select(func.count()).select_from(model).where(model.party_id == party_id)
            )
            or 0
        )
    if rules:
        items.append(
            core_api.PrivacyItem(
                uuid.uuid5(party_id, "regeln"),
                f"Gelernte Zuordnungen ({rules})",
                retention="attached",
                fields={"Inhalt": "Artikel und Konten zu Positionen früherer Rechnungen"},
            )
        )
    return items


async def erase(session, party_id: uuid.UUID, items: Sequence[core_api.PrivacyItem]) -> None:
    """Entwürfe, Belege und Überweisungen nach Ablauf der Frist, gelernte Zuordnungen."""
    ids = [i.id for i in items]
    if any(i.retention == "attached" for i in items):
        for model in (PurchaseItemRule, PurchaseAccountRule):
            await session.execute(delete(model).where(model.party_id == party_id))
    await session.execute(delete(PurchaseTransfer).where(PurchaseTransfer.id.in_(ids)))
    await session.execute(
        delete(PurchasePayment).where(
            or_(PurchasePayment.invoice_id.in_(ids), PurchasePayment.related_invoice_id.in_(ids))
        )
    )
    # erst Gutschriften, dann ihre Rechnungen; vor Ablauf der Frist lehnt die Datenbank ab
    await session.execute(
        delete(PurchaseInvoice).where(
            PurchaseInvoice.id.in_(ids), PurchaseInvoice.credit_for_id.is_not(None)
        )
    )
    await session.execute(delete(PurchaseInvoice).where(PurchaseInvoice.id.in_(ids)))
    for f in {f.id for i in items for f in i.files}:
        await core_api.delete_file(session, f)
