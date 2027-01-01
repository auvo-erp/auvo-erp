"""REST-API Jahresabschluss-Check: /api/buchhaltung/jahr/{year} (seit 0.69)."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from auvo_erp import core_api
from fastapi import APIRouter, Path
from pydantic import BaseModel, ConfigDict

from ..eur.compute import form_for
from . import rechner, service

READ = [core_api.require("buchhaltung.eur.read")]
MANAGE = [core_api.require("buchhaltung.eur.manage")]

router = APIRouter(prefix="/jahr", tags=["Jahresabschluss"])
Year = Annotated[int, Path(ge=2000, le=2100)]


class ItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    state: Literal["ok", "open", "hint"]
    details: list[str]
    link: str | None
    link_label: str | None
    key: str | None
    done: bool


class SectionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    key: str
    title: str
    items: list[ItemOut]


class YearOut(BaseModel):
    year: int
    ended: bool
    small_business: bool
    profit: Decimal
    open: int
    ok: int
    total: int
    sections: list[SectionOut]
    deadline: date | None
    closed_at: datetime | None
    phone: rechner.PhoneIn | None
    rooms: rechner.RoomsIn | None


class DoneIn(BaseModel):
    done: bool


async def _out(session, year: int) -> YearOut:
    return YearOut.model_validate(await service.build(session, year, date.today()))


async def _store(session, year: int, key: str, helpers: tuple[str, ...], data, values) -> YearOut:
    codes = form_for(year).codes
    if any(v.code not in codes or codes[v.code].line is None for v in values):
        core_api.raise_errors([(("body",), f"Im Formular {year} fehlt die Zeile dafür")])
    await service.store(
        session, year, key, helpers, data.model_dump(mode="json") if data else None, values
    )
    await session.commit()
    return await _out(session, year)


@router.get("/{year}", response_model=YearOut, dependencies=READ)
async def overview(year: Year, session: core_api.Session) -> YearOut:
    """Was für die EÜR des Jahres noch fehlt."""
    return await _out(session, year)


@router.put("/{year}/punkte/{key}", response_model=YearOut, dependencies=MANAGE)
async def set_done(
    year: Year,
    key: Literal["zehn_tage", "fahrten", "raeume", "telefon", "privat_bezahlt", "entnahmen"],
    data: DoneIn,
    session: core_api.Session,
) -> YearOut:
    await service.set_done(session, year, key, data.done)
    await session.commit()
    return await _out(session, year)


@router.put("/{year}/telefon", response_model=YearOut, dependencies=MANAGE)
async def save_phone(year: Year, data: rechner.PhoneIn, session: core_api.Session) -> YearOut:
    """Betrieblicher Anteil an Telefon und Internet als Jahreswert (Zeile 44)."""
    return await _store(session, year, "telefon", ("telefon",), data, rechner.phone(data))


@router.delete("/{year}/telefon", response_model=YearOut, dependencies=MANAGE)
async def delete_phone(year: Year, session: core_api.Session) -> YearOut:
    return await _store(session, year, "telefon", ("telefon",), None, [])


@router.put("/{year}/raeume", response_model=YearOut, dependencies=MANAGE)
async def save_rooms(year: Year, data: rechner.RoomsIn, session: core_api.Session) -> YearOut:
    """Werkstatt (Zeile 40) und Büro zu Hause (Zeile 66 oder 67) als Jahreswerte."""
    return await _store(session, year, "raeume", ("werkstatt", "buero"), data, rechner.rooms(data))


@router.delete("/{year}/raeume", response_model=YearOut, dependencies=MANAGE)
async def delete_rooms(year: Year, session: core_api.Session) -> YearOut:
    return await _store(session, year, "raeume", ("werkstatt", "buero"), None, [])
