"""REST-API der Fahrtenliste: /api/buchhaltung/fahrten (seit 0.67)."""

import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated
from urllib.parse import quote as url_quote

from auvo_erp import core_api
from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..eur.service import latest_closing
from . import service
from .models import RATE, Trip

READ = [core_api.require("buchhaltung.eur.read")]
MANAGE = [core_api.require("buchhaltung.eur.manage")]

router = APIRouter(prefix="/fahrten", tags=["Fahrtenliste"])
Year = Query(ge=2000, le=2100)
# Änderung in einem abgeschlossenen Jahr ausdrücklich bestätigt
ConfirmClosed = Annotated[bool, Query()]


class TripIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    day: Annotated[date, Field(ge=date(2014, 1, 1))]
    destination: Annotated[str, Field(min_length=1, max_length=200)]
    purpose: Annotated[str, Field(min_length=1, max_length=300)]
    distance: Annotated[Decimal, Field(gt=0, le=5000, decimal_places=1)]
    round_trip: bool = True
    party_id: uuid.UUID | None = None

    @field_validator("day")
    @classmethod
    def _day(cls, v: date) -> date:
        # ein Tag Luft: Der Server kann in einer anderen Zeitzone laufen als das Handy
        if v > date.today() + timedelta(days=1):
            raise ValueError("Das Datum liegt in der Zukunft")
        return v


class TripOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    day: date
    destination: str
    purpose: str
    distance: Decimal
    round_trip: bool
    party_id: uuid.UUID | None
    party_name: str | None = None
    km: Decimal
    amount: Decimal


class TripsOut(BaseModel):
    year: int
    rate: Decimal
    closed: bool  # EÜR des Jahres abgeschlossen
    km: Decimal
    amount: Decimal
    trips: list[TripOut]


class PlaceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    destination: str
    purpose: str
    distance: Decimal
    round_trip: bool
    party_id: uuid.UUID | None
    party_name: str | None = None
    count: int


async def _outs(session, rows: list[Trip]) -> list[TripOut]:
    names = await core_api.party_names(session, [t.party_id for t in rows])
    return [
        TripOut.model_validate(t).model_copy(update={"party_name": names.get(t.party_id)})
        for t in rows
    ]


async def _get(session, trip_id: uuid.UUID) -> Trip:
    t = await session.get(Trip, trip_id)
    if t is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Fahrt nicht gefunden")
    return t


async def _check_open(session, years: set[int], confirmed: bool) -> None:
    """Ein abgeschlossenes Jahr ändert sich nur, wenn das ausdrücklich gewollt ist; die EÜR
    zeigt danach die Abweichung zum Abschluss."""
    if confirmed:
        return
    for year in sorted(years):
        if await latest_closing(session, year) is not None:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"Die EÜR {year} ist abgeschlossen. Eine Änderung weicht von der abgegebenen "
                "Erklärung ab.",
            )


async def _check_party(session, party_id: uuid.UUID | None) -> None:
    if party_id is not None and await core_api.get_party(session, party_id) is None:
        core_api.raise_errors([(("body", "party_id"), "Kunde nicht gefunden")])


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


@router.get("", response_model=TripsOut, dependencies=READ)
async def list_trips(session: core_api.Session, year: int = Year) -> TripsOut:
    """Fahrten eines Jahres, neueste zuerst, mit Summen."""
    rows = await service.trips_of(session, year)
    return TripsOut(
        year=year,
        rate=RATE,
        closed=await latest_closing(session, year) is not None,
        km=sum((t.km for t in rows), Decimal("0.0")),
        amount=sum((t.amount for t in rows), Decimal("0.00")),
        trips=await _outs(session, rows[::-1]),
    )


@router.get("/ziele", response_model=list[PlaceOut], dependencies=READ)
async def places(session: core_api.Session) -> list[PlaceOut]:
    """Bekannte Ziele mit den Angaben der letzten Fahrt, häufigste zuerst."""
    rows = await service.places(session)
    names = await core_api.party_names(session, [p.party_id for p in rows])
    return [
        PlaceOut.model_validate(p).model_copy(update={"party_name": names.get(p.party_id)})
        for p in rows
    ]


@router.get("/liste.csv", dependencies=READ)
async def trips_csv(session: core_api.Session, year: int = Year) -> Response:
    rows = await service.trips_of(session, year)
    names = await core_api.party_names(session, [t.party_id for t in rows])
    text = "\ufeff" + service.trips_csv(rows, names)
    return _download(text.encode(), f"Fahrtenliste-{year}.csv")


@router.get("/liste.pdf", dependencies=READ)
async def trips_pdf(
    request: Request, session: core_api.Session, auth: core_api.Auth, year: int = Year
) -> Response:
    try:
        data = await service.render_pdf(
            session, request.app.state.settings, year, user_id=auth.user_id
        )
    except (core_api.DocumentError, core_api.PdfError) as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    return _download(data, f"Fahrtenliste-{year}.pdf")


@router.post("", response_model=TripOut, status_code=201, dependencies=MANAGE)
async def create(
    data: TripIn,
    session: core_api.Session,
    auth: core_api.Auth,
    confirm_closed: ConfirmClosed = False,
) -> TripOut:
    await _check_open(session, {data.day.year}, confirm_closed)
    await _check_party(session, data.party_id)
    t = Trip(**data.model_dump(), created_by=auth.user_id)
    session.add(t)
    await session.commit()
    await session.refresh(t)
    return (await _outs(session, [t]))[0]


@router.put("/{trip_id}", response_model=TripOut, dependencies=MANAGE)
async def update(
    trip_id: uuid.UUID,
    data: TripIn,
    session: core_api.Session,
    confirm_closed: ConfirmClosed = False,
) -> TripOut:
    t = await _get(session, trip_id)
    await _check_open(session, {t.day.year, data.day.year}, confirm_closed)
    await _check_party(session, data.party_id)
    for name, value in data.model_dump().items():
        setattr(t, name, value)
    await session.commit()
    await session.refresh(t)
    return (await _outs(session, [t]))[0]


@router.delete("/{trip_id}", status_code=204, dependencies=MANAGE)
async def delete(
    trip_id: uuid.UUID, session: core_api.Session, confirm_closed: ConfirmClosed = False
) -> Response:
    t = await _get(session, trip_id)
    await _check_open(session, {t.day.year}, confirm_closed)
    await session.delete(t)
    await session.commit()
    return Response(status_code=204)
