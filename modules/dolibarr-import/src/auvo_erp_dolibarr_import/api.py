"""API des Dolibarr-Imports unter /api/dolibarr (Recht `dolibarr.import`, Zwei-Faktor-Pflicht).

Jeder Schritt läuft als Probelauf (`apply: false`, alles wird zurückgerollt) oder als Übernahme.
Reihenfolge: Kunden, Artikel, Rechnungen (in Paketen), zum Schluss der Nummernkreis.
"""

import asyncio
from collections.abc import Iterator
from typing import Annotated, Any

from auvo_erp import core_api
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from . import runner
from .config import load_settings
from .source import MariaDbSource, Source, SourceError

router = APIRouter(tags=["Dolibarr-Import"])  # Präfix /api/dolibarr setzt ctx.add_router
IMPORT = [core_api.require("dolibarr.import")]


def _open() -> Source:
    settings = load_settings()
    if settings.url is None:
        raise SourceError(
            "Dolibarr ist nicht eingerichtet: AUVO_DOLIBARR_URL fehlt in ~/.auvo-db.env"
        )
    return MariaDbSource(
        settings.url.get_secret_value(),
        documents=settings.documents,
        prefix=settings.prefix,
        entity=settings.entity,
    )


def get_source() -> Iterator[Source]:
    """Verbindung je Anfrage (in Tests per dependency_overrides ersetzt)."""
    try:
        source = _open()
    except SourceError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    try:
        yield source
    finally:
        source.close()


SourceDep = Annotated[Source, Depends(get_source)]


class EntryOut(BaseModel):
    dolibarr_id: int
    ref: str
    name: str
    status: str
    messages: list[str]
    changes: list[str]


class ReportOut(BaseModel):
    applied: bool
    counts: dict[str, int]
    notes: list[str]
    entries: list[EntryOut]
    total: int = 0
    next_offset: int | None = None


class CustomersIn(BaseModel):
    apply: bool = False
    # ausgewählte Zusatzfelder (societe.<name>, socpeople.<name>); None = alle übernehmbaren
    fields: list[str] | None = None
    # Kundennummern, die nicht übernommen werden (z. B. Testkunden)
    skip: list[str] = Field(default_factory=list, max_length=500)


class StepIn(BaseModel):
    apply: bool = False


class FinishIn(BaseModel):
    apply: bool = False
    # Rechnungsnummern, die nicht übernommen werden (z. B. Testbelege)
    skip: list[str] = Field(default_factory=list, max_length=500)


class InvoicesIn(FinishIn):
    offset: int = Field(0, ge=0)
    limit: int = Field(runner.INVOICE_BATCH, ge=1, le=200)


def _refs(values: list[str]) -> frozenset[str]:
    return frozenset(v.strip() for v in values if v.strip())


def _out(report: runner.Report, applied: bool) -> ReportOut:
    return ReportOut(
        applied=applied,
        counts=report.counts(),
        notes=report.notes,
        entries=[EntryOut(**e.__dict__) for e in report.entries],
        total=report.total,
        next_offset=report.next_offset,
    )


async def _finish(session, report: runner.Report, apply: bool, step: str) -> ReportOut:
    if apply:
        counts = report.counts()
        core_api.record_event(
            session,
            action=f"dolibarr.import.{step}",
            summary=f"Dolibarr-Import {step}: "
            + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())),
            changes={"counts": counts},
        )
        await session.commit()
    else:
        await session.rollback()
    return _out(report, apply)


@router.get("/status", dependencies=IMPORT)
async def status() -> dict[str, Any]:
    """Einrichtung und Verbindung prüfen; mit Verbindung Anzahlen und Zusatzfelder."""
    result: dict[str, Any] = {
        "configured": True,
        "documents_configured": False,
        "connected": False,
        "error": None,
    }
    try:
        settings = load_settings()
    except SourceError as exc:
        result["error"] = str(exc)
        return result
    result["configured"] = settings.url is not None
    result["documents_configured"] = settings.documents is not None
    if settings.url is None:
        return result
    try:
        source = await asyncio.to_thread(_open)
    except SourceError as exc:
        result["error"] = str(exc)
        return result
    try:
        result |= await runner.overview(source)
        result["connected"] = True
    except SourceError as exc:
        result["error"] = str(exc)
    finally:
        source.close()
    return result


@router.post("/customers", response_model=ReportOut, dependencies=IMPORT)
async def customers(body: CustomersIn, session: core_api.Session, source: SourceDep) -> ReportOut:
    try:
        report = await runner.import_customers(
            session,
            source,
            fields=set(body.fields) if body.fields is not None else None,
            skip={c.strip() for c in body.skip if c.strip()},
        )
    except SourceError as exc:
        await session.rollback()
        raise HTTPException(status_code=502, detail=str(exc)) from None
    return await _finish(session, report, body.apply, "customers")


@router.post("/bank-accounts", response_model=ReportOut, dependencies=IMPORT)
async def bank_accounts(body: StepIn, session: core_api.Session, source: SourceDep) -> ReportOut:
    """Bankverbindungen bei schon übernommenen Kunden ergänzen (seit 0.2)."""
    try:
        report = await runner.import_bank_accounts(session, source)
    except SourceError as exc:
        await session.rollback()
        raise HTTPException(status_code=502, detail=str(exc)) from None
    return await _finish(session, report, body.apply, "bank_accounts")


@router.post("/items", response_model=ReportOut, dependencies=IMPORT)
async def items(body: StepIn, session: core_api.Session, source: SourceDep) -> ReportOut:
    try:
        report = await runner.import_items(session, source)
    except SourceError as exc:
        await session.rollback()
        raise HTTPException(status_code=502, detail=str(exc)) from None
    return await _finish(session, report, body.apply, "items")


@router.post("/invoices", response_model=ReportOut, dependencies=IMPORT)
async def invoices(
    body: InvoicesIn,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
    source: SourceDep,
) -> ReportOut:
    try:
        report = await runner.import_invoices(
            session,
            source,
            request.app.state.settings,
            offset=body.offset,
            limit=body.limit,
            dry_run=not body.apply,
            user_id=auth.user_id,
            skip=_refs(body.skip),
        )
    except SourceError as exc:
        await session.rollback()
        raise HTTPException(status_code=502, detail=str(exc)) from None
    return await _finish(session, report, body.apply, "invoices")


@router.post("/invoices/finish", response_model=ReportOut, dependencies=IMPORT)
async def finish(body: FinishIn, session: core_api.Session, source: SourceDep) -> ReportOut:
    try:
        report = await runner.finish_invoices(session, source, _refs(body.skip))
    except SourceError as exc:
        await session.rollback()
        raise HTTPException(status_code=502, detail=str(exc)) from None
    if body.apply:
        await session.commit()
    else:
        await session.rollback()
    return _out(report, body.apply)
