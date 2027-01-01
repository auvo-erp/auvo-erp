"""Nachweise für steuerfreie Lieferungen (seit 0.98): Gelangensbestätigung in der EU,
Ausfuhrnachweis im Drittland. Ohne Nachweis kann das Finanzamt die Umsatzsteuer nachfordern
(§ 6 Abs. 4, § 6a Abs. 3 UStG); fehlende zeigt die Rechnungsliste."""

import hashlib
import uuid
from typing import Annotated, Literal
from urllib.parse import quote as url_quote

from auvo_erp import core_api
from fastapi import APIRouter, File, Form, HTTPException, Request, Response, UploadFile
from sqlalchemy import and_, not_, select
from sqlalchemy.exc import IntegrityError

from .models import Invoice, InvoiceLine, InvoiceProof
from .schemas import ProofOut

ENTITY = "rechnungen.invoice"
READ = [core_api.require("rechnungen.read")]
WRITE = [core_api.require("rechnungen.write")]
MAX_MB = 20
KINDS = ("invoice", "final")
LABELS = {"entry": "Gelangensnachweis", "export": "Ausfuhrnachweis", "other": "Nachweis"}

router = APIRouter(tags=["Rechnungen"])


def needed(inv: Invoice) -> bool:
    """Braucht die Rechnung einen Nachweis? Nur für Waren, nicht für Leistungen."""
    return (
        inv.finalized_at is not None
        and inv.status != "cancelled"
        and inv.kind in KINDS
        and inv.tax_case in core_api.BY_SUPPLY
        and any(ln.kind in ("item", "free") and not ln.is_service for ln in inv.lines)
    )


def missing():
    """Bedingung für Rechnungen, denen ein Nachweis fehlt (wie `needed`)."""
    goods = select(InvoiceLine.id).where(
        InvoiceLine.invoice_id == Invoice.id,
        InvoiceLine.kind.in_(("item", "free")),
        InvoiceLine.is_service.is_(False),
    )
    proof = select(InvoiceProof.id).where(InvoiceProof.invoice_id == Invoice.id)
    return and_(
        Invoice.finalized_at.is_not(None),
        Invoice.status != "cancelled",
        Invoice.kind.in_(KINDS),
        Invoice.tax_case.in_(core_api.BY_SUPPLY),
        goods.exists(),
        not_(proof.exists()),
    )


async def _invoice(session, invoice_id: uuid.UUID) -> Invoice:
    inv = await session.get(Invoice, invoice_id)
    if inv is None:
        raise HTTPException(404, "Rechnung nicht gefunden")
    return inv


async def _proof(session, proof_id: uuid.UUID) -> InvoiceProof:
    row = await session.get(InvoiceProof, proof_id)
    if row is None:
        raise HTTPException(404, "Nachweis nicht gefunden")
    return row


def _record(session, inv: Invoice, what: str, text: str) -> None:
    core_api.record_event(
        session,
        action=f"rechnungen.proof.{what}",
        summary=f"Rechnung {inv.number}: {text}",
        entity_type=ENTITY,
        entity_id=inv.id,
    )


@router.post(
    "/invoices/{invoice_id}/proofs", response_model=ProofOut, status_code=201, dependencies=WRITE
)
async def add_proof(
    invoice_id: uuid.UUID,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
    file: Annotated[UploadFile, File()],
    kind: Annotated[Literal["entry", "export", "other"], Form()],
) -> InvoiceProof:
    inv = await _invoice(session, invoice_id)
    if inv.finalized_at is None:
        raise HTTPException(409, "Nachweise gehören an festgeschriebene Rechnungen")
    data = await file.read(MAX_MB * 1024 * 1024 + 1)
    if not data:
        core_api.raise_errors([(("body", "file"), "Die Datei ist leer")])
    if len(data) > MAX_MB * 1024 * 1024:
        core_api.raise_errors([(("body", "file"), f"Datei höchstens {MAX_MB} MB")])
    stored = await core_api.save_file(
        session,
        request.app.state.settings,
        filename=file.filename or "nachweis",
        data=data,
        content_type="application/pdf"
        if data[:5] == b"%PDF-"
        else core_api.image_type(data) or "application/octet-stream",
        created_by=auth.user_id,
    )
    row = InvoiceProof(
        invoice_id=inv.id,
        file_id=stored.id,
        kind=kind,
        filename=stored.filename,
        size=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        created_by=auth.user_id,
    )
    session.add(row)
    _record(session, inv, "added", f"{LABELS[kind]} „{stored.filename}“ hinzugefügt")
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(409, "Diese Datei hängt schon an der Rechnung") from exc
    await session.refresh(row)
    return row


@router.delete("/proofs/{proof_id}", status_code=204, dependencies=WRITE)
async def delete_proof(proof_id: uuid.UUID, session: core_api.Session) -> Response:
    row = await _proof(session, proof_id)
    inv = await _invoice(session, row.invoice_id)
    _record(session, inv, "removed", f"{LABELS[row.kind]} „{row.filename}“ gelöscht")
    stored = row.file_id
    await session.delete(row)
    await session.flush()
    await core_api.delete_file(session, stored)
    await session.commit()
    return Response(status_code=204)


@router.get("/proofs/{proof_id}/content", dependencies=READ)
async def proof_content(
    proof_id: uuid.UUID, request: Request, session: core_api.Session
) -> Response:
    """Inhalt als Download."""
    row = await _proof(session, proof_id)
    _, data = await core_api.read_file(session, request.app.state.settings, row.file_id)
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{url_quote(row.filename)}",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, max-age=3600",
        },
    )
