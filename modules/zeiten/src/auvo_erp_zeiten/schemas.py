"""Ein- und Ausgabe der API."""

import uuid
from datetime import date, datetime, time
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from .models import MAX_MINUTES

Minutes = Annotated[int, Field(ge=1, le=MAX_MINUTES)]
Day = Annotated[date, Field(ge=date(2000, 1, 1), le=date(2100, 12, 31))]


class _In(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)


class ActivityIn(_In):
    name: Annotated[str, Field(min_length=1, max_length=60)]
    active: bool = True


class ActivityOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    active: bool


class Reference(_In):
    """Bezug einer Zeit; mit Auftrag kommt der Kunde vom Auftrag."""

    note: Annotated[str, Field(max_length=2000)] | None = None
    party_id: uuid.UUID | None = None
    order_id: uuid.UUID | None = None


class StartIn(Reference):
    # ohne Angabe die zuletzt benutzte
    activity_id: uuid.UUID | None = None


class StopIn(BaseModel):
    # Dauer von Hand, z. B. wenn die Uhr vergessen wurde
    minutes: Minutes | None = None


class TimerIn(Reference):
    activity_id: uuid.UUID


class EntryIn(TimerIn):
    day: Day
    minutes: Minutes
    start: time | None = None


class EntryOut(BaseModel):
    id: uuid.UUID
    day: date
    started_at: datetime | None
    minutes: int | None  # None: die Uhr läuft
    activity_id: uuid.UUID
    activity: str
    note: str | None
    party_id: uuid.UUID | None
    party_name: str | None
    order_id: uuid.UUID | None
    order_number: str | None
    order_subject: str | None
    user_name: str | None
    own: bool


class TimerOut(BaseModel):
    now: datetime
    entry: EntryOut | None


class Entries(BaseModel):
    total: int
    minutes: int
    entries: list[EntryOut]


class OrderChoice(BaseModel):
    id: uuid.UUID
    number: str | None
    subject: str | None
    party_id: uuid.UUID
    party_name: str
    status: str


class PlanIn(BaseModel):
    minutes: Annotated[int, Field(ge=1, le=100_000)] | None


class NamedMinutes(BaseModel):
    id: uuid.UUID | None
    name: str
    minutes: int


class ResultOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    gross: bool
    value: Decimal
    minutes: int
    planned: int | None
    material: Decimal | None
    material_estimated: bool
    missing_prices: int
    labor: Decimal | None
    rest: Decimal
    profit: Decimal | None
    per_hour: Decimal | None


class OrderTimes(ResultOut):
    hourly_rate: Decimal | None
    activities: list[NamedMinutes]


class Period(BaseModel):
    start: date
    minutes: int
    order_minutes: int


class Report(BaseModel):
    minutes: int
    order_minutes: int
    activities: list[NamedMinutes]
    parties: list[NamedMinutes]
    weeks: list[Period]
    months: list[Period]


class OrderResult(ResultOut):
    id: uuid.UUID
    number: str | None
    subject: str | None
    party_name: str
    order_date: date


class OrderResults(BaseModel):
    hourly_rate: Decimal | None
    orders: list[OrderResult]
