"""Eingangsrechnungen, Gutschriften und Zahlungen im Belegfluss, offene Enden (seit 0.75)."""

from datetime import timedelta
from urllib.parse import urlencode

from auvo_erp import core_api
from sqlalchemy import func, select

from . import service
from .intake.models import PurchaseImport
from .models import PurchaseInvoice, PurchasePayment
from .search import STATUS

KIND = "eingangsrechnungen.invoice"
PAYMENT = "eingangsrechnungen.payment"
IMPORT = "eingangsrechnungen.import"
IMPORT_STATUS = {
    "pending": "Nicht verarbeitet",
    "unrecognized": "Nicht erkannt",
    "duplicate": "Dublette",
    "error": "Fehler",
}
TONE = {"open": "info", "partial": "info", "paid": "good", "cancelled": "cancelled"}
METHODS = {
    "transfer": "Überweisung",
    "cash": "Bar",
    "card": "Karte",
    "paypal": "PayPal",
    "other": "Sonstige",
    "offset": "Verrechnung",
    "skonto": "Skonto-Abzug",
}


async def load(session, ids) -> list[core_api.FlowDoc]:
    stmt = select(PurchaseInvoice).where(PurchaseInvoice.id.in_(ids))
    return await _docs(session, list(await session.scalars(stmt)))


async def _docs(session, rows) -> list[core_api.FlowDoc]:
    names = await core_api.party_names(session, [x.party_id for x in rows])
    out = []
    for x in rows:
        invoice = x.kind == "invoice"
        overdue = invoice and service.is_overdue(x)
        supplier = names.get(x.party_id) if x.party_id else x.supplier_name
        out.append(
            core_api.FlowDoc(
                kind=KIND,
                id=x.id,
                label="Eingangsrechnung" if invoice else "Gutschrift",
                path=f"/eingangsrechnungen/{x.id}",
                number=x.number,
                subtitle=" · ".join(t for t in (supplier, x.supplier_number) if t),
                day=x.invoice_date,
                amount=x.total_gross,
                status="Überfällig" if overdue else STATUS[x.status],
                tone="warn" if overdue else TONE.get(x.status, "neutral"),
                step_state=None if x.status in ("draft", "cancelled") else "Gebucht",
                state=x.status,
                void=not invoice or x.status == "cancelled",
                open=max(x.total_gross - x.paid_amount, 0)
                if invoice and x.status in ("open", "partial", "paid")
                else None,
                due=x.due_date,
            )
        )
    return out


async def load_payments(session, ids) -> list[core_api.FlowDoc]:
    rows = await session.execute(
        select(PurchasePayment, PurchaseInvoice.number)
        .join(PurchaseInvoice, PurchaseInvoice.id == PurchasePayment.invoice_id)
        .where(PurchasePayment.id.in_(ids))
    )
    return [
        core_api.FlowDoc(
            kind=PAYMENT,
            id=p.id,
            label="Zahlung",
            path=f"/eingangsrechnungen/{p.invoice_id}?tab=payments",
            subtitle=" · ".join(t for t in (f"zu {number}" if number else None, p.note) if t),
            day=p.paid_on,
            amount=p.amount,
            status=METHODS[p.method],
        )
        for p, number in rows
    ]


async def up(session, refs) -> set:
    rows = await session.scalars(
        select(PurchaseInvoice.credit_for_id).where(
            PurchaseInvoice.id.in_(refs.get(KIND, ())), PurchaseInvoice.credit_for_id.is_not(None)
        )
    )
    return {(KIND, i) for i in rows}


async def down(session, refs) -> set:
    ids = refs.get(KIND, ())
    credits_ = await session.scalars(
        select(PurchaseInvoice.id).where(PurchaseInvoice.credit_for_id.in_(ids))
    )
    payments = await session.scalars(
        select(PurchasePayment.id).where(PurchasePayment.invoice_id.in_(ids))
    )
    return {(KIND, i) for i in credits_} | {(PAYMENT, i) for i in payments}


# ---------- Offene Enden ----------


async def old_drafts(session, scope: core_api.OpenEndScope):
    """Entwürfe von Eingangsrechnungen, die seit über einer Woche liegen (seit 0.78)."""
    created = func.date(PurchaseInvoice.created_at)
    stmt = select(PurchaseInvoice).where(
        PurchaseInvoice.status == "draft",
        created < service.today() - timedelta(days=core_api.STALE_DAYS),
    )
    stmt = scope.filter(stmt, PurchaseInvoice.id, created).order_by(
        PurchaseInvoice.created_at, PurchaseInvoice.id
    )
    rows, total = await core_api.search_page(session, stmt, scope.limit)
    return await _docs(session, rows), total


async def unclear_imports(session, scope: core_api.OpenEndScope):
    """Dateien im Rechnungsimport, die seit über einer Woche auf eine Entscheidung warten
    (seit 0.78)."""
    created = func.date(PurchaseImport.created_at)
    stmt = select(PurchaseImport).where(
        PurchaseImport.status.in_(IMPORT_STATUS),
        created < service.today() - timedelta(days=core_api.STALE_DAYS),
    )
    stmt = scope.filter(stmt, PurchaseImport.id, created).order_by(
        PurchaseImport.created_at, PurchaseImport.id
    )
    rows, total = await core_api.search_page(session, stmt, scope.limit)
    return [
        core_api.FlowDoc(
            kind=IMPORT,
            id=x.id,
            label="Datei im Rechnungsimport",
            path=f"/eingangsrechnungen/import?{urlencode({'q': x.filename})}",
            subtitle=" · ".join(t for t in (x.supplier_name, x.filename) if t),
            day=x.created_at.astimezone().date(),
            amount=x.total_gross,
            status=IMPORT_STATUS[x.status],
            tone="warn",
        )
        for x in rows
    ], total
