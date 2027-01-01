"""Auskunft und Löschung: Rechnungen mit Zahlungen und Mahnungen eines Kunden (seit 0.70)."""

import uuid
from collections.abc import Sequence
from datetime import date

from auvo_erp import core_api
from sqlalchemy import delete, or_, select
from sqlalchemy.orm import selectinload

from .models import Deduction, Dunning, Invoice, InvoiceFile, InvoiceProof, Payment
from .service import OPEN

_KINDS = {
    "invoice": "Rechnung",
    "advance": "Abschlagsrechnung",
    "final": "Schlussrechnung",
    "cancellation": "Storno",
    "credit_note": "Gutschrift",
}


def _euro(value) -> str:
    return f"{core_api.format_money(value)} €"


def _invoice(i: Invoice, counts_from: date) -> core_api.PrivacyItem:
    files = [(f.file_id, f.filename) for f in [*i.files, *i.proofs]]
    if i.pdf_file_id:
        files.insert(0, (i.pdf_file_id, f"Rechnung_{i.number}.pdf"))
    fixed = i.finalized_at is not None
    rest = i.amount_due - i.paid_amount
    return core_api.PrivacyItem(
        i.id,
        f"{_KINDS[i.kind]} {i.number}" if i.number else f"{_KINDS[i.kind]} (Entwurf)",
        i.invoice_date,
        "document" if fixed else "none",
        {
            "Betrag": _euro(i.total_gross),
            "Betreff": i.subject,
            "Ihr Zeichen": i.customer_reference,
            "Zahlungen": ", ".join(
                f"{core_api.format_date(p.paid_on)} {_euro(p.amount)}" for p in i.payments
            ),
            "Notizen": i.notes,
        },
        files=tuple(core_api.PrivacyFile(*f) for f in files),
        entity_type="rechnungen.invoice",
        blocker=f"noch offen: {_euro(rest)}" if fixed and i.status in OPEN and rest else None,
        counts_from=counts_from,
    )


def _dunning(d: Dunning, counts_from: date) -> core_api.PrivacyItem:
    issued = d.issued_at is not None
    return core_api.PrivacyItem(
        d.id,
        f"{d.level_name} {d.number or '(Entwurf)'}",
        d.dunning_date,
        "letter" if issued else "none",
        {"Betrag": _euro(d.total), "Frist": core_api.format_date(d.deadline), "Notizen": d.notes},
        files=(core_api.PrivacyFile(d.pdf_file_id, f"Mahnung_{d.number}.pdf"),)
        if d.pdf_file_id
        else (),
        entity_type="rechnungen.dunning",
        counts_from=counts_from,
    )


async def collect(session, party_id: uuid.UUID) -> list[core_api.PrivacyItem]:
    found = await session.scalars(
        select(Invoice)
        .where(Invoice.party_id == party_id)
        .options(
            selectinload(Invoice.files),
            selectinload(Invoice.proofs),
            selectinload(Invoice.payments),
            selectinload(Invoice.deductions),
        )
        .order_by(Invoice.invoice_date)
    )
    invoices = list(found.unique())
    dunnings = list(
        (
            await session.scalars(
                select(Dunning)
                .where(Dunning.party_id == party_id)
                .options(selectinload(Dunning.items))
                .order_by(Dunning.dunning_date)
            )
        ).unique()
    )
    # Storno, Schlussrechnung, Verrechnung und Mahnung laufen gemeinsam ab
    days = {i.id: max([i.invoice_date, *(p.paid_on for p in i.payments)]) for i in invoices}
    days |= {d.id: d.dunning_date for d in dunnings}
    links = [(i.id, i.cancels_id) for i in invoices]
    links += [(i.id, d.advance_id) for i in invoices for d in i.deductions]
    links += [(i.id, p.related_invoice_id) for i in invoices for p in i.payments]
    links += [(d.id, x.invoice_id) for d in dunnings for x in d.items]
    counts = core_api.linked_days(days, links)
    return [_invoice(i, counts[i.id]) for i in invoices] + [
        _dunning(d, counts[d.id]) for d in dunnings
    ]


async def erase(session, _party_id, items: Sequence[core_api.PrivacyItem]) -> None:
    """Entwürfe und Belege nach Ablauf der Frist; vorher lässt die Datenbank es nicht zu."""
    ids = [i.id for i in items]
    await session.execute(delete(Dunning).where(Dunning.id.in_(ids)))
    await session.execute(
        delete(Payment).where(or_(Payment.invoice_id.in_(ids), Payment.related_invoice_id.in_(ids)))
    )
    await session.execute(delete(InvoiceFile).where(InvoiceFile.invoice_id.in_(ids)))
    await session.execute(delete(InvoiceProof).where(InvoiceProof.invoice_id.in_(ids)))
    # erst Storno und Schlussrechnung, dann die Rechnungen, auf die sie verweisen
    links = [
        tuple(r)
        for r in await session.execute(
            select(Invoice.id, Invoice.cancels_id).where(
                Invoice.id.in_(ids), Invoice.cancels_id.is_not(None)
            )
        )
    ]
    links += [
        tuple(r)
        for r in await session.execute(
            select(Deduction.invoice_id, Deduction.advance_id).where(Deduction.invoice_id.in_(ids))
        )
    ]
    left = set(ids)
    while left:
        needed = {target for source, target in links if source in left and source != target}
        free = (left - needed) or left
        await session.execute(delete(Invoice).where(Invoice.id.in_(free)))
        left -= free
    for f in {f.id for i in items for f in i.files}:
        await core_api.delete_file(session, f)
