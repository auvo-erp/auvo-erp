"""Rechnungen in der Übersicht des Kundenportals (seit 0.87), über das Modul `portal` (optional).
Der Kunde sieht nur festgeschriebene Rechnungen mit ihrem aufbewahrten PDF."""

import uuid
from importlib.util import find_spec

from auvo_erp import core_api
from sqlalchemy import select

from . import service
from .models import Invoice
from .public import read_pdf
from .search import STATUS

KIND = "rechnungen.invoice"


def portal_installed() -> bool:
    return find_spec("auvo_erp_portal") is not None


def _visible():
    return Invoice.status != "draft", Invoice.pdf_file_id.is_not(None)


def _title(inv: Invoice) -> str:
    return f"{service.title(inv)} {inv.number}"


def _status(inv: Invoice) -> tuple[str, str]:
    """Text und Farbe. Storno und Korrektur sind keine Forderung und haben keinen Status."""
    if inv.kind not in service.CORRECTABLE:
        return "", "neutral"
    return STATUS[inv.status], "good" if inv.status == "paid" else "neutral"


class InvoiceHandler:
    """Rechnung im Kundenportal (`auvo_erp_portal.public.PortalHandler`), nur zum Ansehen."""

    async def overview(self, session, party_ids, *, target_id=None):
        from auvo_erp_portal import public as portal

        stmt = select(Invoice).where(Invoice.party_id.in_(party_ids), *_visible())
        if target_id is not None:
            stmt = stmt.where(Invoice.id == target_id)
        stmt = stmt.order_by(Invoice.invoice_date.desc(), Invoice.number.desc())
        out = []
        for inv in await session.scalars(stmt.limit(portal.OVERVIEW_LIMIT)):
            status, tone = _status(inv)
            if inv.status in service.OPEN and inv.kind in service.CORRECTABLE:
                status = f"{status}, fällig am {core_api.format_date(inv.due_date)}"
            out.append(
                portal.PortalEntry(
                    id=inv.id,
                    party_id=inv.party_id,
                    group="Rechnungen",
                    title=_title(inv),
                    text=inv.subject,
                    day=inv.invoice_date,
                    amount=f"{core_api.format_money(inv.total_gross)} €",
                    status=status,
                    tone=tone,
                )
            )
        return out

    async def _get(self, session, target_id: uuid.UUID) -> Invoice | None:
        return await session.scalar(select(Invoice).where(Invoice.id == target_id, *_visible()))

    async def load(self, session, target_id):
        from auvo_erp_portal import public as portal

        inv = await self._get(session, target_id)
        if inv is None:
            return None
        facts = [
            f"vom {core_api.format_date(inv.invoice_date)}",
            f"Betrag {core_api.format_money(inv.total_gross)} €",
        ]
        if inv.kind in service.CORRECTABLE and inv.status in service.OPEN:
            rest = core_api.format_money(max(inv.amount_due - inv.paid_amount, 0))
            facts.append(f"offen {rest} €, fällig am {core_api.format_date(inv.due_date)}")
        elif status := _status(inv)[0]:
            facts.append(status)
        return portal.PortalItem(
            title=_title(inv),
            reference=" · ".join(facts),
            message=inv.subject,
            files=[portal.PortalFile(inv.id, f"{inv.number}.pdf", "application/pdf", 0)],
        )

    async def read_file(self, session, settings, target_id, file_id):
        from auvo_erp_portal import public as portal

        inv = await self._get(session, target_id)
        if inv is None or file_id != inv.id:
            return None
        data = await read_pdf(session, settings, inv.id)
        name = f"{service.title(inv)}_{inv.number}.pdf"
        return portal.PortalFile(inv.id, name, "application/pdf", len(data)), data

    async def answer(self, session, settings, target_id, **_) -> None:
        raise ValueError("Auf eine Rechnung lässt sich hier nicht antworten.")
