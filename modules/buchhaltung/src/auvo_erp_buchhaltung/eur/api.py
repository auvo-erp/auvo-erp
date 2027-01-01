"""REST-API der EÜR: /api/buchhaltung/eur/…"""

import uuid
from datetime import date
from typing import Literal
from urllib.parse import quote as url_quote

from auvo_erp import core_api
from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from sqlalchemy import select

from ..konten.chart import EUR_CODES
from . import ausfuellhilfe, service
from .compute import FORMS, SOURCES, UNASSIGNED, Report, compute, form_for
from .forms import MANUAL_LABELS, SECTIONS, Form
from .models import EurClosing, EurManualValue
from .schemas import (
    CheckOut,
    CloseIn,
    ClosingOut,
    CodeOut,
    DashboardProfit,
    FlowOut,
    HelpOut,
    LineOut,
    ManualIn,
    ManualOut,
    ManualPatch,
    MonthProfit,
    ReportOut,
    YearsOut,
)

READ = [core_api.require("buchhaltung.eur.read")]
MANAGE = [core_api.require("buchhaltung.eur.manage")]

router = APIRouter(prefix="/eur", tags=["EÜR"])


def code_label(form: Form, code: str) -> str:
    if code in UNASSIGNED:
        return UNASSIGNED[code]
    if code in EUR_CODES:
        return EUR_CODES[code].label
    if code in MANUAL_LABELS:
        return MANUAL_LABELS[code]
    c = form.codes.get(code)
    if c is not None and c.line in form.lines:
        return form.lines[c.line].label
    return code


def _download(data: bytes, filename: str) -> Response:
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{url_quote(filename)}",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


async def _report(session, year: int, date_from: date | None, date_to: date | None) -> Report:
    errors = []
    if date_from is not None and date_from.year != year:
        errors.append((("query", "date_from"), f"Datum muss im Jahr {year} liegen"))
    if date_to is not None and date_to.year != year:
        errors.append((("query", "date_to"), f"Datum muss im Jahr {year} liegen"))
    if date_from and date_to and date_from > date_to:
        errors.append((("query", "date_to"), "Ende liegt vor dem Anfang"))
    core_api.raise_errors(errors)
    return await compute(session, year, date_from, date_to)


Year = Query(ge=2000, le=2100)


@router.get("/years", response_model=YearsOut, dependencies=READ)
async def years(session: core_api.Session) -> YearsOut:
    """Jahre zur Auswahl: mit Formular, Abschluss oder Fahrten und das laufende."""
    from ..fahrten import service as fahrten  # Fahrten kennen den Abschluss (Kreis)

    closed = set(await session.scalars(select(EurClosing.year).distinct()))
    today = date.today().year
    return YearsOut(
        years=sorted({*FORMS, *closed, *await fahrten.years(session), today}, reverse=True),
        current=today,
    )


@router.get("/codes", response_model=list[CodeOut], dependencies=READ)
async def codes(year: int = Year) -> list[CodeOut]:
    """EÜR-Codes mit Zeile im Formular des Jahres (Auswahl für Jahreswerte)."""
    form = form_for(year)
    return [
        CodeOut(
            code=code,
            label=code_label(form, code),
            line=c.line,
            line_label=form.lines[c.line].label,
            manual_only=code not in EUR_CODES,
        )
        for code, c in form.codes.items()
        if c.line is not None
    ]


@router.get("/report", response_model=ReportOut, dependencies=READ)
async def report(
    session: core_api.Session,
    year: int = Year,
    date_from: date | None = None,
    date_to: date | None = None,
) -> ReportOut:
    r = await _report(session, year, date_from, date_to)
    closing = await service.latest_closing(session, year)
    return ReportOut(
        year=r.year,
        date_from=r.date_from,
        date_to=r.date_to,
        full_year=r.full_year,
        form_year=r.form.year,
        form_source=r.form.source,
        small_business=r.small_business,
        preliminary=r.preliminary,
        profit=r.profit,
        sections=dict(SECTIONS),
        lines=[LineOut(**ln.__dict__, codes=sorted(r.line_codes(ln.number))) for ln in r.lines],
        checks=[CheckOut(**c.__dict__) for c in r.checks],
        closing=ClosingOut.model_validate(closing) if closing else None,
        deviations=service.deviations(r, closing) if closing and r.full_year else [],
    )


@router.get("/ausfuellhilfe", response_model=HelpOut, dependencies=READ)
async def fill_in_help(session: core_api.Session, year: int = Year) -> HelpOut:
    """Zeilen der Anlagen EÜR und AVEÜR zum Abschreiben in Mein ELSTER (seit 0.64)."""
    return await ausfuellhilfe.build(session, await compute(session, year))


def _year_ago(on: date) -> date:
    try:
        return on.replace(year=on.year - 1)
    except ValueError:  # 29. Februar
        return on.replace(year=on.year - 1, day=28)


@router.get("/dashboard", response_model=DashboardProfit, dependencies=READ)
async def dashboard(session: core_api.Session, on: date | None = None) -> DashboardProfit:
    """Widget „Gewinn im laufenden Jahr“ (seit 0.2): dieselbe Rechnung wie die EÜR-Seite als
    Zwischenstand vom 1.1. bis `on` (Standard heute), also ohne Jahreswerte von Hand; dazu der
    Gewinn im selben Zeitraum des Vorjahres und je Monat."""
    on = on or date.today()
    r = await compute(session, on.year, date(on.year, 1, 1), on)
    before = _year_ago(on)
    prev = await compute(session, before.year, date(before.year, 1, 1), before)
    return DashboardProfit(
        year=r.year,
        date_from=r.date_from,
        date_to=r.date_to,
        profit=r.profit,
        income=r.income,
        expenses=r.expenses,
        preliminary=r.preliminary,
        open_checks=sum(1 for c in r.checks if not c.ok and c.level == "error"),
        previous_profit=prev.profit if prev.flows else None,
        months=[MonthProfit(month=m, profit=p) for m, p in r.monthly_profit()],
    )


@router.get("/flows", response_model=list[FlowOut], dependencies=READ)
async def flows(
    session: core_api.Session,
    year: int = Year,
    date_from: date | None = None,
    date_to: date | None = None,
    line: int | None = None,
    code: str | None = None,
) -> list[FlowOut]:
    """Einzelposten einer Zeile oder eines Codes (z. B. NZ_IN, NZ_OUT, N_AV_KAUF)."""
    if (line is None) == (code is None):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Zeile oder Code angeben")
    r = await _report(session, year, date_from, date_to)
    return [
        FlowOut(
            **f.__dict__,
            code_label=code_label(r.form, f.code),
            source_label=SOURCES[f.source],
        )
        for f in r.flows_for(line=line, code=code)
    ]


@router.get("/report.pdf", dependencies=READ)
async def report_pdf(
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
    year: int = Year,
    date_from: date | None = None,
    date_to: date | None = None,
) -> Response:
    r = await _report(session, year, date_from, date_to)
    try:
        data = await service.render_pdf(
            session, request.app.state.settings, r, user_id=auth.user_id
        )
    except (core_api.DocumentError, core_api.PdfError) as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    return _download(data, f"EUeR-{year}.pdf")


@router.get("/report.csv", dependencies=READ)
async def report_csv(
    session: core_api.Session,
    year: int = Year,
    date_from: date | None = None,
    date_to: date | None = None,
    kind: Literal["lines", "flows"] = "lines",
) -> Response:
    r = await _report(session, year, date_from, date_to)
    if kind == "lines":
        text = service.lines_csv(r)
    else:
        labels = {code: code_label(r.form, code) for code in {f.code for f in r.flows}}
        text = service.flows_csv(r, labels)
    name = f"EUeR-{year}-{'zeilen' if kind == 'lines' else 'einzelposten'}.csv"
    return _download(("﻿" + text).encode("utf-8"), name)


# ---------- Jahreswerte von Hand ----------


def _manual_out(m: EurManualValue) -> ManualOut:
    form = form_for(m.year)
    c = form.codes.get(m.code)
    return ManualOut.model_validate(m).model_copy(
        update={"code_label": code_label(form, m.code), "line": c.line if c else None}
    )


def _check_code(year: int, code: str, loc: tuple) -> None:
    c = form_for(year).codes.get(code)
    if c is None or c.line is None:
        core_api.raise_errors([(loc, f"EÜR-Code {code} hat keine Zeile im Formular {year}")])


async def _manual(session, value_id: uuid.UUID) -> EurManualValue:
    m = await session.get(EurManualValue, value_id)
    if m is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Jahreswert nicht gefunden")
    return m


@router.get("/manual", response_model=list[ManualOut], dependencies=READ)
async def list_manual(session: core_api.Session, year: int = Year) -> list[ManualOut]:
    rows = await session.scalars(
        select(EurManualValue)
        .where(EurManualValue.year == year)
        .order_by(EurManualValue.code, EurManualValue.created_at)
    )
    return [_manual_out(m) for m in rows]


@router.post(
    "/manual", response_model=ManualOut, status_code=status.HTTP_201_CREATED, dependencies=MANAGE
)
async def create_manual(data: ManualIn, session: core_api.Session) -> ManualOut:
    _check_code(data.year, data.code, ("body", "code"))
    m = EurManualValue(
        year=data.year, code=data.code, amount=data.amount, note=(data.note or "").strip() or None
    )
    session.add(m)
    await session.commit()
    await session.refresh(m)
    return _manual_out(m)


@router.patch("/manual/{value_id}", response_model=ManualOut, dependencies=MANAGE)
async def update_manual(
    value_id: uuid.UUID, data: ManualPatch, session: core_api.Session
) -> ManualOut:
    m = await _manual(session, value_id)
    fields = data.model_dump(exclude_unset=True)
    if fields.get("code") is not None:
        _check_code(m.year, fields["code"], ("body", "code"))
        m.code = fields["code"]
    if fields.get("amount") is not None:
        m.amount = fields["amount"]
    if "note" in fields:
        m.note = (fields["note"] or "").strip() or None
    await session.commit()
    await session.refresh(m)
    return _manual_out(m)


@router.delete("/manual/{value_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=MANAGE)
async def delete_manual(value_id: uuid.UUID, session: core_api.Session) -> Response:
    await session.delete(await _manual(session, value_id))
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------- Abschluss ----------


@router.get("/closings", response_model=list[ClosingOut], dependencies=READ)
async def list_closings(session: core_api.Session, year: int = Year) -> list[ClosingOut]:
    rows = await session.scalars(
        select(EurClosing).where(EurClosing.year == year).order_by(EurClosing.closed_at.desc())
    )
    return [ClosingOut.model_validate(c) for c in rows]


@router.post(
    "/closings", response_model=ClosingOut, status_code=status.HTTP_201_CREATED, dependencies=MANAGE
)
async def close_year(
    data: CloseIn, request: Request, session: core_api.Session, auth: core_api.Auth
) -> ClosingOut:
    """Abgegebene EÜR abschließen: PDF mit Datum speichern, Stand der Zeilen festhalten."""
    if data.year > date.today().year:
        raise HTTPException(status.HTTP_409_CONFLICT, "Das Jahr hat noch nicht begonnen")
    r = await compute(session, data.year)
    if r.preliminary and not data.confirm_preliminary:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Die Auswertung ist vorläufig (Prüfungen mit Fehlern). Trotzdem abschließen?",
        )
    try:
        closing = await service.close(
            session,
            request.app.state.settings,
            r,
            user_id=auth.user_id,
            note=(data.note or "").strip() or None,
        )
    except (core_api.DocumentError, core_api.PdfError) as exc:
        await session.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    out = ClosingOut.model_validate(closing)
    await session.commit()
    return out


@router.get("/closings/{closing_id}/pdf", dependencies=READ)
async def closing_pdf(
    closing_id: uuid.UUID, request: Request, session: core_api.Session
) -> Response:
    closing = await session.get(EurClosing, closing_id)
    if closing is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Abschluss nicht gefunden")
    info, data = await core_api.read_file(session, request.app.state.settings, closing.file_id)
    return _download(data, info.filename)
