"""Tests mit dem Plugin des Kerns: echte Testdatenbank, Mandant, angemeldeter Admin. Geladen wird
Eingangsrechnungen, dazu ein kleines Prüfmodul, das `auvo_erp_eingangsrechnungen.public` (wie
für die Bank) sowie Postfach und Löschlauf des Imports über Routen erreichbar macht."""

import uuid
from datetime import date
from decimal import Decimal

import pytest
from auvo_erp import core_api
from auvo_erp.modules import AuvoModule, ModuleContext, ModuleManifest
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from auvo_erp_eingangsrechnungen import EingangsrechnungenModul, public
from auvo_erp_eingangsrechnungen.intake import mailbox, service

pytest_plugins = ["auvo_erp.testing"]

router = APIRouter(dependencies=[core_api.require("eingangsrechnungen.read")])


class DraftIn(BaseModel):
    party_id: uuid.UUID | None = None
    supplier_name: str | None = None
    supplier_number: str | None = None
    gross: Decimal
    file: str = "%PDF-1.4 Importbeleg"
    supplier: dict | None = None  # Felder wie public.SupplierData


@router.post("/draft")
async def draft(data: DraftIn, request: Request, session: core_api.Session) -> dict:
    try:
        info = await public.create_draft(
            session,
            request.app.state.settings,
            party_id=data.party_id,
            supplier_name=data.supplier_name,
            supplier_number=data.supplier_number,
            invoice_date=date(2026, 11, 3),
            prices_gross=True,
            lines=[public.DraftLine("Druckerpapier", data.gross, Decimal(19))],
            files=[("import.pdf", data.file.encode())],
            source="pruef" if data.supplier else None,
            source_ref="mail-1" if data.supplier else None,
            supplier=public.SupplierData(**data.supplier) if data.supplier else None,
        )
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    await session.commit()
    return {
        "id": str(info.id),
        "net": str(info.total_net),
        "vat": str(info.total_vat),
        "party_id": str(info.party_id) if info.party_id else None,
    }


@router.get("/open")
async def open_list(session: core_api.Session) -> list[dict]:
    return [
        {"id": str(i.id), "number": i.number, "open": str(i.open_amount)}
        for i in await public.open_invoices(session)
    ]


class PayIn(BaseModel):
    invoice_id: uuid.UUID
    amount: Decimal
    source_ref: str | None = None


@router.post("/pay")
async def pay(data: PayIn, session: core_api.Session) -> dict:
    try:
        p = await public.record_payment(
            session,
            data.invoice_id,
            paid_on=date(2026, 11, 20),
            amount=data.amount,
            source="bank" if data.source_ref else None,
            source_ref=data.source_ref,
        )
    except public.PaymentError as exc:
        raise HTTPException(409, str(exc)) from exc
    await session.commit()
    return {"id": str(p.id), "number": p.invoice_number}


@router.get("/manual")
async def manual(session: core_api.Session, amount: Decimal) -> list[str]:
    return [str(p.id) for p in await public.find_payments(session, amount=amount)]


@router.post("/link/{payment_id}")
async def link(payment_id: uuid.UUID, session: core_api.Session) -> dict:
    await public.set_payment_source(session, payment_id, "bank", "buchung-1")
    await session.commit()
    found = await public.payments_by_ids(session, [payment_id])
    return {"source": found[0].source, "ref": found[0].source_ref}


@router.delete("/payment/{payment_id}")
async def unpay(payment_id: uuid.UUID, session: core_api.Session) -> dict:
    await public.delete_payment(session, payment_id)
    await session.commit()
    return {}


@router.get("/by-file/{sha256}")
async def by_file(sha256: str, session: core_api.Session) -> dict:
    info = await public.invoice_by_file(session, sha256)
    return {"id": str(info.id) if info else None}


@router.get("/find")
async def find(
    session: core_api.Session,
    number: str,
    gross: Decimal | None = None,
    party_id: uuid.UUID | None = None,
) -> list[str]:
    found = await public.find_invoices(
        session, supplier_number=number, total_gross=gross, party_id=party_id
    )
    return [str(i.id) for i in found]


@router.get("/cash")
async def cash(session: core_api.Session, date_from: date, date_to: date) -> list[dict]:
    return [
        {
            "amount": str(c.amount),
            "kind": c.invoice_kind,
            "method": c.method,
            "parts": [[x.account, str(x.tax_rate), str(x.net), str(x.vat)] for x in c.parts],
        }
        for c in await public.cash_payments(session, date_from, date_to)
    ]


@router.get("/booked/{party_id}")
async def booked_list(party_id: uuid.UUID, session: core_api.Session) -> list[dict]:
    return [
        {
            "number": i.number,
            "status": i.status,
            "lines": [[ln.name, f"{ln.quantity.normalize():f}"] for ln in i.lines],
        }
        for i in await public.booked_invoices(session, party_id, with_lines=True)
    ]


@router.post("/postfach")
async def run_postfach(request: Request, session: core_api.Session) -> dict:
    result = await mailbox.postfach(session, request.app.state.settings)
    await session.commit()
    return {"result": result}


@router.post("/purge")
async def run_purge(request: Request, session: core_api.Session) -> dict:
    result = await service.purge(session, request.app.state.settings)
    await session.commit()
    return {"result": result}


class PruefModul(AuvoModule):
    manifest = ModuleManifest(
        id="pruef", name="Prüfung", version="0.1.0", depends=["eingangsrechnungen"]
    )

    def register(self, ctx: ModuleContext) -> None:
        ctx.add_router(router)


@pytest.fixture
def module_candidates():
    return [
        ("eingangsrechnungen", lambda: EingangsrechnungenModul),
        ("pruef", lambda: PruefModul),
    ]
