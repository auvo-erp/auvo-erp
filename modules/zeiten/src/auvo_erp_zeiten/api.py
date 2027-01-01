"""REST-API Zeiten: /api/zeiten/…"""

import csv
import io
import uuid
from typing import Annotated

from auvo_erp import core_api
from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from sqlalchemy import DateTime, case, cast, func, select
from sqlalchemy.exc import IntegrityError

from . import orders, service
from .models import Activity, OrderPlan, TimeEntry
from .schemas import (
    ActivityIn,
    ActivityOut,
    Day,
    Entries,
    EntryIn,
    EntryOut,
    NamedMinutes,
    OrderChoice,
    OrderResult,
    OrderResults,
    OrderTimes,
    Period,
    PlanIn,
    Reference,
    Report,
    ResultOut,
    StartIn,
    StopIn,
    TimerIn,
    TimerOut,
)
from .settings import ZeitenSettings

READ = [core_api.require("zeiten.read")]
WRITE = [core_api.require("zeiten.write")]
READ_ORDER = [*READ, core_api.require("auftraege.read")]

router = APIRouter(tags=["Zeiten"])

DONE = TimeEntry.minutes.is_not(None)


def _conflict(message: str) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, message)


def _missing(what: str) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, f"{what} nicht gefunden")


async def _rate(session, request: Request):
    settings = request.app.state.settings
    return (await core_api.module_settings(session, settings, ZeitenSettings)).hourly_rate


async def _outs(session, auth, rows: list[TimeEntry]) -> list[EntryOut]:
    parties = await core_api.party_names(session, [e.party_id for e in rows])
    users = await core_api.user_names(session, [e.user_id for e in rows])
    found = await orders.by_id(session, auth, list({e.order_id for e in rows if e.order_id}))
    names = dict((await session.execute(select(Activity.id, Activity.name))).all())
    out = []
    for e in rows:
        order = found.get(e.order_id)
        out.append(
            EntryOut(
                id=e.id,
                day=e.day,
                started_at=e.started_at,
                minutes=e.minutes,
                activity_id=e.activity_id,
                activity=names[e.activity_id],
                note=e.note,
                party_id=e.party_id,
                party_name=parties.get(e.party_id),
                # ohne Recht, abgeschaltet oder gelöscht: kein Link
                order_id=order.id if order else None,
                order_number=(order.number or "Entwurf") if order else None,
                order_subject=order.subject if order else None,
                user_name=users.get(e.user_id),
                own=e.user_id == auth.user_id,
            )
        )
    return out


async def _saved(session, auth, entry: TimeEntry) -> EntryOut:
    await session.commit()
    await session.refresh(entry)
    return (await _outs(session, auth, [entry]))[0]


async def _set_reference(session, auth, entry: TimeEntry, data: Reference) -> None:
    entry.note = data.note or None
    if data.order_id is not None:
        order = (await orders.by_id(session, auth, [data.order_id])).get(data.order_id)
        if order is None:
            core_api.raise_errors([(("body", "order_id"), "Auftrag nicht gefunden")])
        entry.order_id, entry.party_id = order.id, order.party_id
        return
    if data.party_id is not None and await core_api.get_party(session, data.party_id) is None:
        core_api.raise_errors([(("body", "party_id"), "Kunde nicht gefunden")])
    entry.order_id, entry.party_id = None, data.party_id


async def _set_activity(session, entry: TimeEntry, activity_id: uuid.UUID) -> None:
    if activity_id == entry.activity_id:  # ausgeblendete dürfen stehen bleiben
        return
    activity = await session.get(Activity, activity_id)
    if activity is None or not activity.active:
        core_api.raise_errors([(("body", "activity_id"), "Tätigkeit nicht gefunden")])
    entry.activity_id = activity_id


async def _own(session, auth, entry_id: uuid.UUID) -> TimeEntry:
    entry = await session.scalar(
        select(TimeEntry).where(TimeEntry.id == entry_id).with_for_update()
    )
    if entry is None:
        raise _missing("Zeit")
    if entry.user_id != auth.user_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Nur eigene Zeiten lassen sich ändern")
    return entry


# ---------- Tätigkeiten ----------


@router.get("/activities", response_model=list[ActivityOut], dependencies=READ)
async def list_activities(session: core_api.Session):
    return await service.activities(session)


async def _save_activity(session, activity: Activity) -> Activity:
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise _conflict("Eine Tätigkeit mit diesem Namen gibt es schon") from exc
    await session.refresh(activity)
    return activity


@router.post("/activities", response_model=ActivityOut, status_code=201, dependencies=WRITE)
async def create_activity(data: ActivityIn, session: core_api.Session):
    rows = await service.activities(session)
    activity = Activity(
        name=data.name, active=data.active, position=max(a.position for a in rows) + 1
    )
    session.add(activity)
    return await _save_activity(session, activity)


@router.put("/activities/{activity_id}", response_model=ActivityOut, dependencies=WRITE)
async def update_activity(activity_id: uuid.UUID, data: ActivityIn, session: core_api.Session):
    """Umbenennen, ausblenden, wieder einblenden. Mindestens eine bleibt sichtbar."""
    rows = await service.activities(session)
    activity = next((a for a in rows if a.id == activity_id), None)
    if activity is None:
        raise _missing("Tätigkeit")
    if not data.active and not any(a.active for a in rows if a.id != activity_id):
        raise _conflict("Mindestens eine Tätigkeit muss sichtbar bleiben")
    activity.name, activity.active = data.name, data.active
    return await _save_activity(session, activity)


# ---------- Stoppuhr ----------


@router.get("/timer", response_model=TimerOut, dependencies=READ)
async def get_timer(session: core_api.Session, auth: core_api.Auth) -> TimerOut:
    entry = await service.running(session, auth.user_id)
    outs = await _outs(session, auth, [entry]) if entry else [None]
    return TimerOut(now=service.now(), entry=outs[0])


@router.post("/timer/start", response_model=TimerOut, status_code=201, dependencies=WRITE)
async def start_timer(
    data: StartIn, request: Request, session: core_api.Session, auth: core_api.Auth
) -> TimerOut:
    """Uhr starten; eine laufende wird angehalten und gespeichert."""
    now = service.now()
    usual = data.activity_id or await service.usual_activity(session, auth.user_id, data.order_id)
    current = await service.running(session, auth.user_id, lock=True)
    if current is not None:
        try:
            service.stop(current, None, await _rate(session, request), now)
        except service.TimeError as exc:
            raise _conflict(str(exc)) from exc
        await session.flush()
    entry = TimeEntry(user_id=auth.user_id, day=now.astimezone(service.TZ).date(), started_at=now)
    await _set_activity(session, entry, usual)
    await _set_reference(session, auth, entry, data)
    session.add(entry)
    try:
        out = await _saved(session, auth, entry)
    except IntegrityError as exc:  # gleichzeitig in einem anderen Fenster gestartet
        await session.rollback()
        raise _conflict("Es läuft schon eine Uhr") from exc
    return TimerOut(now=service.now(), entry=out)


@router.put("/timer", response_model=TimerOut, dependencies=WRITE)
async def update_timer(data: TimerIn, session: core_api.Session, auth: core_api.Auth) -> TimerOut:
    """Tätigkeit, Bezug und Notiz der laufenden Uhr ändern."""
    entry = await service.running(session, auth.user_id, lock=True)
    if entry is None:
        raise _conflict("Es läuft keine Uhr")
    await _set_activity(session, entry, data.activity_id)
    await _set_reference(session, auth, entry, data)
    return TimerOut(now=service.now(), entry=await _saved(session, auth, entry))


@router.post("/timer/stop", response_model=EntryOut, dependencies=WRITE)
async def stop_timer(
    data: StopIn, request: Request, session: core_api.Session, auth: core_api.Auth
) -> EntryOut:
    entry = await service.running(session, auth.user_id, lock=True)
    if entry is None:
        raise _conflict("Es läuft keine Uhr")
    try:
        service.stop(entry, data.minutes, await _rate(session, request))
    except service.TimeError as exc:
        raise _conflict(str(exc)) from exc
    return await _saved(session, auth, entry)


# ---------- Zeiten ----------


def _filter(
    since: Day | None = None,
    until: Day | None = None,
    order_id: uuid.UUID | None = None,
    party_id: uuid.UUID | None = None,
    activity_id: uuid.UUID | None = None,
) -> list:
    wanted = [DONE]
    if since is not None:
        wanted.append(TimeEntry.day >= since)
    if until is not None:
        wanted.append(TimeEntry.day <= until)
    if order_id is not None:
        wanted.append(TimeEntry.order_id == order_id)
    if party_id is not None:
        wanted.append(TimeEntry.party_id == party_id)
    if activity_id is not None:
        wanted.append(TimeEntry.activity_id == activity_id)
    return wanted


Since = Annotated[Day | None, Query()]
NEWEST = (
    TimeEntry.day.desc(),
    TimeEntry.started_at.desc().nulls_last(),
    TimeEntry.created_at.desc(),
    TimeEntry.id,
)


@router.get("/entries", response_model=Entries, dependencies=READ)
async def list_entries(
    session: core_api.Session,
    auth: core_api.Auth,
    since: Since = None,
    until: Since = None,
    order_id: uuid.UUID | None = None,
    party_id: uuid.UUID | None = None,
    activity_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Entries:
    """Erfasste Zeiten, neueste zuerst, mit Summe über alle Treffer (ohne laufende Uhr)."""
    wanted = _filter(since, until, order_id, party_id, activity_id)
    total, minutes = (
        await session.execute(
            select(func.count(), func.coalesce(func.sum(TimeEntry.minutes), 0)).where(*wanted)
        )
    ).one()
    rows = await session.scalars(
        select(TimeEntry).where(*wanted).order_by(*NEWEST).limit(limit).offset(offset)
    )
    return Entries(total=total, minutes=minutes, entries=await _outs(session, auth, list(rows)))


async def _fill(session, auth, entry: TimeEntry, data: EntryIn) -> None:
    if data.day > service.today():
        core_api.raise_errors([(("body", "day"), "Der Tag liegt in der Zukunft")])
    await _set_activity(session, entry, data.activity_id)
    await _set_reference(session, auth, entry, data)
    entry.day, entry.minutes = data.day, data.minutes
    entry.started_at = service.at(data.day, data.start)


@router.post("/entries", response_model=EntryOut, status_code=201, dependencies=WRITE)
async def create_entry(
    data: EntryIn, request: Request, session: core_api.Session, auth: core_api.Auth
) -> EntryOut:
    entry = TimeEntry(user_id=auth.user_id, hourly_rate=await _rate(session, request))
    await _fill(session, auth, entry, data)
    session.add(entry)
    return await _saved(session, auth, entry)


@router.put("/entries/{entry_id}", response_model=EntryOut, dependencies=WRITE)
async def update_entry(
    entry_id: uuid.UUID, data: EntryIn, session: core_api.Session, auth: core_api.Auth
) -> EntryOut:
    """Erfasste Zeit ändern; ihr Stundensatz bleibt."""
    entry = await _own(session, auth, entry_id)
    if entry.minutes is None:
        raise _conflict("Die Uhr läuft noch. Bitte erst anhalten.")
    await _fill(session, auth, entry, data)
    return await _saved(session, auth, entry)


@router.delete("/entries/{entry_id}", status_code=204, dependencies=WRITE)
async def delete_entry(
    entry_id: uuid.UUID, session: core_api.Session, auth: core_api.Auth
) -> Response:
    """Zeit löschen, auch die laufende Uhr verwerfen."""
    await session.delete(await _own(session, auth, entry_id))
    await session.commit()
    return Response(status_code=204)


@router.get("/entries.csv", dependencies=READ)
async def export_entries(
    session: core_api.Session,
    auth: core_api.Auth,
    since: Since = None,
    until: Since = None,
) -> Response:
    """Zeiten eines Zeitraums für Excel oder LibreOffice, älteste zuerst."""
    rows = await session.scalars(
        select(TimeEntry)
        .where(*_filter(since, until))
        .order_by(TimeEntry.day, TimeEntry.started_at.asc().nulls_last(), TimeEntry.created_at)
    )
    out = io.StringIO()
    w = csv.writer(out, delimiter=";", lineterminator="\r\n")
    w.writerow(
        ["Tag", "Beginn", "Stunden", "Minuten", "Tätigkeit", "Kunde", "Auftrag", "Notiz", "Wer"]
    )
    for e in await _outs(session, auth, list(rows)):
        w.writerow(
            [
                f"{e.day:%d.%m.%Y}",
                f"{e.started_at.astimezone(service.TZ):%H:%M}" if e.started_at else "",
                f"{e.minutes / 60:.2f}".replace(".", ","),
                e.minutes,
                core_api.csv_text(e.activity),
                core_api.csv_text(e.party_name),
                core_api.csv_text(e.order_number),
                core_api.csv_text(e.note),
                core_api.csv_text(e.user_name),
            ]
        )
    return Response(
        # BOM, damit Excel die Umlaute erkennt
        out.getvalue().encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="Zeiten.csv"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


# ---------- Aufträge ----------


@router.get("/order-choices", response_model=list[OrderChoice], dependencies=READ_ORDER)
async def order_choices(
    session: core_api.Session, auth: core_api.Auth, q: Annotated[str, Query(max_length=100)] = ""
) -> list[OrderChoice]:
    """Aufträge zur Auswahl: ohne Suche die offenen, mit Suche alle außer stornierten."""
    api = await orders.api(session, auth)
    if api is None:
        return []
    statuses = ("draft", "confirmed", "in_progress") + (("done",) if q.strip() else ())
    found = await api.list_orders(session, q=q, statuses=statuses, limit=12)
    names = await core_api.party_names(session, [o.party_id for o in found])
    return [
        OrderChoice(
            id=o.id,
            number=o.number,
            subject=o.subject,
            party_id=o.party_id,
            party_name=names.get(o.party_id, ""),
            status=o.status,
        )
        for o in found
    ]


async def _by_activity(session, wanted: list) -> list[NamedMinutes]:
    minutes = func.sum(TimeEntry.minutes)
    rows = await session.execute(
        select(Activity.id, Activity.name, minutes)
        .join(TimeEntry, TimeEntry.activity_id == Activity.id)
        .where(*wanted)
        .group_by(Activity.id, Activity.name)
        .order_by(minutes.desc(), Activity.name)
    )
    return [NamedMinutes(id=i, name=n, minutes=m) for i, n, m in rows.all()]


async def _order(session, auth, order_id: uuid.UUID):
    order = (await orders.by_id(session, auth, [order_id])).get(order_id)
    if order is None:
        raise _missing("Auftrag")
    return order


async def _order_times(session, request, auth, order) -> OrderTimes:
    rate = await _rate(session, request)
    result = (await orders.results(session, auth, [order], rate))[order.id]
    return OrderTimes(
        **ResultOut.model_validate(result).model_dump(),
        hourly_rate=rate,
        activities=await _by_activity(session, _filter(order_id=order.id)),
    )


@router.get("/orders/{order_id}", response_model=OrderTimes, dependencies=READ_ORDER)
async def order_times(
    order_id: uuid.UUID, request: Request, session: core_api.Session, auth: core_api.Auth
) -> OrderTimes:
    """Stunden, Plan und was der Auftrag gebracht hat."""
    order = await _order(session, auth, order_id)
    return await _order_times(session, request, auth, order)


@router.put(
    "/orders/{order_id}/plan",
    response_model=OrderTimes,
    dependencies=[*WRITE, core_api.require("auftraege.read")],
)
async def set_plan(
    order_id: uuid.UUID,
    data: PlanIn,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
) -> OrderTimes:
    """Geplante Stunden eintragen; leer entfernt sie."""
    order = await _order(session, auth, order_id)
    plan = await session.scalar(select(OrderPlan).where(OrderPlan.order_id == order_id))
    if data.minutes is None:
        if plan is not None:
            await session.delete(plan)
    elif plan is None:
        session.add(OrderPlan(order_id=order_id, minutes=data.minutes))
    else:
        plan.minutes = data.minutes
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise _conflict("Die Stunden wurden gerade anderswo geändert") from exc
    return await _order_times(session, request, auth, order)


# ---------- Auswertung ----------


@router.get("/report", response_model=Report, dependencies=READ)
async def report(session: core_api.Session, since: Day, until: Day) -> Report:
    """Stunden eines Zeitraums nach Tätigkeit, Kunde, Woche und Monat."""
    wanted = _filter(since, until)
    minutes = func.coalesce(func.sum(TimeEntry.minutes), 0)
    on_orders = func.coalesce(
        func.sum(case((TimeEntry.order_id.is_not(None), TimeEntry.minutes), else_=0)), 0
    )
    total, order_minutes = (await session.execute(select(minutes, on_orders).where(*wanted))).one()
    parties = (
        await session.execute(
            select(TimeEntry.party_id, minutes)
            .where(*wanted)
            .group_by(TimeEntry.party_id)
            .order_by(minutes.desc(), TimeEntry.party_id)
        )
    ).all()
    names = await core_api.party_names(session, [p for p, _m in parties])

    async def periods(unit: str) -> list[Period]:
        start = func.date_trunc(unit, cast(TimeEntry.day, DateTime)).label("start")
        rows = await session.execute(
            select(start, minutes, on_orders).where(*wanted).group_by(start).order_by(start)
        )
        return [Period(start=s.date(), minutes=m, order_minutes=o) for s, m, o in rows.all()]

    return Report(
        minutes=total,
        order_minutes=order_minutes,
        activities=await _by_activity(session, wanted),
        parties=[
            NamedMinutes(id=p, name=names.get(p, "Ohne Kunde") if p else "Ohne Kunde", minutes=m)
            for p, m in parties
        ],
        weeks=await periods("week"),
        months=await periods("month"),
    )


@router.get("/report/orders", response_model=OrderResults, dependencies=READ_ORDER)
async def report_orders(
    request: Request, session: core_api.Session, auth: core_api.Auth, since: Day, until: Day
) -> OrderResults:
    """Erledigte Aufträge des Zeitraums (Auftragsdatum) mit erfassten Zeiten."""
    rate = await _rate(session, request)
    api = await orders.api(session, auth)
    if api is None:
        return OrderResults(hourly_rate=rate, orders=[])
    done = await api.list_orders(session, statuses=("done",), since=since, until=until, limit=None)
    worked = await service.minutes_by_order(session, [o.id for o in done])
    done = [o for o in done if o.id in worked]
    results = await orders.results(session, auth, done, rate)
    names = await core_api.party_names(session, [o.party_id for o in done])
    return OrderResults(
        hourly_rate=rate,
        orders=[
            OrderResult(
                **ResultOut.model_validate(results[o.id]).model_dump(),
                id=o.id,
                number=o.number,
                subject=o.subject,
                party_name=names.get(o.party_id, ""),
                order_date=o.order_date,
            )
            for o in done
        ],
    )
