"""REST-API der Voranmeldung: /api/buchhaltung/ustva/…"""

import uuid
from datetime import date

from auvo_erp import core_api
from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from sqlalchemy import select

from ..eur.api import _download
from ..eur.compute import SOURCES
from . import compute, ec, service
from .compute import YearData
from .forms import SECTIONS
from .models import EcFiling, VatEntry, VatFiling, VatYear
from .periods import Period
from .schemas import (
    CheckOut,
    ConfigIn,
    ConfigOut,
    DetailOut,
    DueOut,
    EcDetailOut,
    EcDueOut,
    EcFilingIn,
    EcFilingOut,
    EcPeriodOut,
    EcRowOut,
    EntryIn,
    EntryOut,
    FilingIn,
    FilingOut,
    ItemOut,
    LineOut,
    OverviewOut,
)

READ = [core_api.require("buchhaltung.ustva.read")]
MANAGE = [core_api.require("buchhaltung.ustva.manage")]

router = APIRouter(prefix="/ustva", tags=["Umsatzsteuer-Voranmeldung"])


async def _load(session, year: int, number: int) -> tuple[YearData, Period]:
    data = await compute.load(session, year)
    if data.config is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Zuerst Versteuerung und Zeitraum für das Jahr festlegen"
        )
    p = Period(year, number)
    if p not in data.periods:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Diesen Zeitraum gibt es in dem Jahr nicht")
    return data, p


async def _overview(session, year: int) -> OverviewOut:
    data = await compute.load(session, year)
    c = data.config
    monthly = c is not None and c.interval == "month" and not data.small_business
    return OverviewOut(
        year=year,
        small_business=data.small_business,
        config=ConfigOut.model_validate(c) if c else None,
        suggested_prepayment=await service.suggested_prepayment(session, year) if monthly else None,
        periods=[s.out() for s in await service.states(session, data, date.today())],
    )


@router.get("/due", response_model=DueOut, dependencies=READ)
async def due(session: core_api.Session) -> DueOut:
    """Offene Voranmeldungen für das Dashboard."""
    today = date.today()
    data, found = await service.due(session, today)
    return DueOut(
        configured=data.config is not None,
        small_business=data.small_business,
        periods=[s.out() for _, s in found],
        year_of={s.period.label: year for year, s in found},
        ec=[EcDueOut(**s.out(), year=year) for year, s in await service.ec_due(session, today)],
    )


@router.get("/years/{year}", response_model=OverviewOut, dependencies=READ)
async def overview(year: int, session: core_api.Session) -> OverviewOut:
    if not 2000 <= year <= 2100:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Jahr nicht gefunden")
    return await _overview(session, year)


@router.put("/years/{year}", response_model=OverviewOut, dependencies=MANAGE)
async def set_year(year: int, body: ConfigIn, session: core_api.Session) -> OverviewOut:
    """Versteuerung, Zeitraum und Dauerfristverlängerung ab diesem Jahr festlegen."""
    if not 2000 <= year <= 2100:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Jahr nicht gefunden")
    if body.special_prepayment and not (body.extension and body.interval == "month"):
        core_api.raise_errors(
            [
                (
                    ("body", "special_prepayment"),
                    "Nur bei monatlicher Abgabe mit Dauerfristverlängerung",
                )
            ]
        )
    rows = await compute.configs(session)
    before = compute.config_for(rows, year, False)
    if before is not None and (before.method, before.interval) != (body.method, body.interval):
        # auch spätere Jahre, die diese Festlegung übernehmen
        until = min((r.year for r in rows if r.year > year), default=9999)
        filed = await session.scalar(
            select(VatFiling.year)
            .where(VatFiling.year >= year, VatFiling.year < until)
            .order_by(VatFiling.year)
            .limit(1)
        )
        if filed is not None:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"Für {filed} ist schon eine Voranmeldung abgegeben: Versteuerung und Zeitraum "
                "lassen sich erst ab dem nächsten Jahr ändern",
            )
    row = next((r for r in rows if r.year == year), None)
    if row is None:
        row = VatYear(year=year)
        session.add(row)
    for key, value in body.model_dump().items():
        setattr(row, key, value)
    row.special_prepayment = body.special_prepayment or None
    await session.commit()
    return await _overview(session, year)


@router.get("/periods/{year}/{number}", response_model=DetailOut, dependencies=READ)
async def detail(year: int, number: int, session: core_api.Session) -> DetailOut:
    data, p = await _load(session, year, number)
    lines = compute.build_lines(data, p)
    filed = (await service.filings(session, year)).get(number, [])
    checks = await compute.checks(session, data, p)
    state = service.state_of(data, p, filed, date.today()).out()
    return DetailOut(
        period=state | {"preliminary": any(c.level == "error" for c in checks)},
        form_source=data.form.source,
        sections=SECTIONS,
        lines=[LineOut.model_validate(ln) for ln in lines],
        checks=[CheckOut.model_validate(c) for c in checks],
        entries=[EntryOut.model_validate(e) for e in data.entries_of(p)],
        filings=[FilingOut.model_validate(f) for f in filed],
        deviations=service.deviations(lines, filed[0]) if filed else [],
    )


@router.get("/periods/{year}/{number}/items", response_model=list[ItemOut], dependencies=READ)
async def items(
    year: int, number: int, session: core_api.Session, line: int = Query()
) -> list[ItemOut]:
    """Einzelposten einer Zeile bis zum Beleg."""
    data, p = await _load(session, year, number)
    found = next((ln for ln in data.form.lines if ln.number == line), None)
    keys = {found.base, found.tax} - {None} if found else set()
    return [
        ItemOut(
            day=i.day,
            net=i.net,
            vat=i.vat,
            source_label=SOURCES[i.source],
            ref=i.ref,
            text=i.text,
            link=i.link,
        )
        for i in data.of(p)
        if i.kz in keys
    ]


# ---------- Einträge von Hand ----------


@router.post(
    "/entries", response_model=EntryOut, status_code=status.HTTP_201_CREATED, dependencies=MANAGE
)
async def create_entry(body: EntryIn, session: core_api.Session) -> EntryOut:
    data, _ = await _load(session, body.year, body.period)
    ln = next((x for x in data.form.lines if x.number == body.line), None)
    errors = []
    if ln is None or ln.total or ln.tax == "39":
        errors.append((("body", "line"), "In dieser Zeile sind keine Einträge möglich"))
    else:
        if body.base is None and ln.base:
            errors.append((("body", "base"), "Bemessungsgrundlage fehlt"))
        if body.base is not None and not ln.base:
            errors.append((("body", "base"), "Diese Zeile hat nur einen Steuerbetrag"))
        if body.tax is None and ln.tax:
            errors.append((("body", "tax"), "Steuer fehlt"))
        if body.tax is not None and not ln.tax:
            errors.append((("body", "tax"), "Diese Zeile hat nur eine Bemessungsgrundlage"))
    core_api.raise_errors(errors)
    entry = VatEntry(**body.model_dump())
    session.add(entry)
    await session.flush()
    out = EntryOut.model_validate(entry)
    await session.commit()
    return out


@router.delete("/entries/{entry_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=MANAGE)
async def delete_entry(entry_id: uuid.UUID, session: core_api.Session) -> Response:
    entry = await session.get(VatEntry, entry_id)
    if entry is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Eintrag nicht gefunden")
    await session.delete(entry)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------- Abgabe ----------


@router.post(
    "/filings", response_model=FilingOut, status_code=status.HTTP_201_CREATED, dependencies=MANAGE
)
async def file(
    body: FilingIn, request: Request, session: core_api.Session, auth: core_api.Auth
) -> FilingOut:
    """In Mein ELSTER übermittelte Voranmeldung festhalten; AuVo sendet nichts."""
    data, p = await _load(session, body.year, body.period)
    if body.filed_on <= p.end:
        core_api.raise_errors([(("body", "filed_on"), "Der Zeitraum war da noch nicht zu Ende")])
    if body.filed_on > date.today():
        core_api.raise_errors([(("body", "filed_on"), "Das Datum liegt in der Zukunft")])
    before = (await service.filings(session, body.year)).get(body.period, [])
    if before and not service.deviations(compute.build_lines(data, p), before[0]):
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Schon festgehalten, seitdem hat sich nichts geändert"
        )
    preliminary = any(c.level == "error" for c in await compute.checks(session, data, p))
    if preliminary and not body.confirm_preliminary:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Es sind noch Prüfungen offen. Trotzdem festhalten?"
        )
    try:
        filing = await service.file(
            session,
            request.app.state.settings,
            data,
            p,
            filed_on=body.filed_on,
            note=(body.note or "").strip() or None,
            corrected=bool(before),
            preliminary=preliminary,
            user_id=auth.user_id,
        )
    except (core_api.DocumentError, core_api.PdfError) as exc:
        await session.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    await session.refresh(filing)
    out = FilingOut.model_validate(filing)
    await session.commit()
    return out


@router.get("/filings/{filing_id}/pdf", dependencies=READ)
async def filing_pdf(filing_id: uuid.UUID, request: Request, session: core_api.Session) -> Response:
    filing = await session.get(VatFiling, filing_id)
    if filing is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Voranmeldung nicht gefunden")
    info, content = await core_api.read_file(session, request.app.state.settings, filing.file_id)
    return _download(content, info.filename)


# ---------- Zusammenfassende Meldung (seit 0.98) ----------


async def _load_ec(session, year: int, number: int) -> tuple[ec.EcData, Period]:
    data = await ec.load(session, year)
    p = Period(year, number)
    if p not in data.periods:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Diesen Zeitraum gibt es in dem Jahr nicht")
    return data, p


@router.get("/ec/years/{year}", response_model=list[EcPeriodOut], dependencies=READ)
async def ec_year(year: int, session: core_api.Session) -> list[EcPeriodOut]:
    """Meldezeiträume des Jahres; leer ohne Umsätze mit Unternehmen in der EU."""
    if not 2000 <= year <= 2100:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Jahr nicht gefunden")
    found = ec.states(await ec.load(session, year), date.today())
    if all(s.state == "none" for s in found):
        return []
    return [EcPeriodOut(**s.out()) for s in found]


@router.get("/ec/periods/{year}/{number}", response_model=EcDetailOut, dependencies=READ)
async def ec_detail(year: int, number: int, session: core_api.Session) -> EcDetailOut:
    data, p = await _load_ec(session, year, number)
    rows, filed = ec.rows(data, p), data.filings.get(number, [])
    return EcDetailOut(
        period=EcPeriodOut(**ec.state_of(data, p, date.today()).out()),
        rows=[EcRowOut.model_validate(r) for r in rows],
        checks=[CheckOut.model_validate(c) for c in ec.checks(rows)],
        filings=[EcFilingOut.model_validate(f) for f in filed],
        deviations=ec.deviations(rows, filed[0]) if filed else [],
    )


@router.post(
    "/ec/filings",
    response_model=EcFilingOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=MANAGE,
)
async def file_ec(body: EcFilingIn, session: core_api.Session, auth: core_api.Auth) -> EcFilingOut:
    """Beim BZSt abgegebene Meldung festhalten; AuVo sendet nichts."""
    data, p = await _load_ec(session, body.year, body.period)
    if body.filed_on <= p.end:
        core_api.raise_errors([(("body", "filed_on"), "Der Zeitraum war da noch nicht zu Ende")])
    if body.filed_on > date.today():
        core_api.raise_errors([(("body", "filed_on"), "Das Datum liegt in der Zukunft")])
    rows, before = ec.rows(data, p), data.filings.get(body.period, [])
    if not rows and not before:
        raise HTTPException(status.HTTP_409_CONFLICT, "In diesem Zeitraum ist nichts zu melden")
    if before and not ec.deviations(rows, before[0]):
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Schon festgehalten, seitdem hat sich nichts geändert"
        )
    if problems := ec.checks(rows):
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"{problems[0].title}: {', '.join(problems[0].items)}"
        )
    filing = EcFiling(
        year=p.year,
        period=p.number,
        corrected=bool(before),
        values=ec.snapshot(rows),
        filed_on=body.filed_on,
        note=(body.note or "").strip() or None,
        created_by=auth.user_id,
    )
    session.add(filing)
    await session.flush()
    await session.refresh(filing)
    out = EcFilingOut.model_validate(filing)
    await session.commit()
    return out
