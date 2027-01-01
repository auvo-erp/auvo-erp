"""Ein- und Ausgaben der API /api/buchhaltung/anlagen."""

import uuid
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

from .calc import Group, Method

Money = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=2)]


def _clean(value):
    return (value.strip() or None) if isinstance(value, str) else value


def _text(length: int):
    return Annotated[Annotated[str, Field(max_length=length)] | None, BeforeValidator(_clean)]


Year = Annotated[int, Field(ge=1980, le=2100)]


class AssetIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: Annotated[str, Field(min_length=1, max_length=200)]
    group: Group
    acquired_on: Annotated[date, Field(ge=date(1980, 1, 1), le=date(2100, 12, 31))]
    contributed: bool = False
    cost: Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=2)]
    method: Method = "linear"
    life_years: Annotated[int, Field(ge=1, le=50)] | None = None
    opening_year: Year | None = None
    opening_value: Money | None = None
    special: dict[Year, Money] = {}
    disposed_on: Annotated[date, Field(le=date(2100, 12, 31))] | None = None
    disposal: Literal["sold", "scrapped", "withdrawn"] | None = None
    invoice_id: uuid.UUID | None = None
    supplier: _text(200) = None
    serial_number: _text(100) = None
    note: _text(2000) = None


class YearOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    year: int
    start: Decimal
    added: Decimal
    special: Decimal
    afa: Decimal
    disposed: Decimal
    end: Decimal


class AssetOut(AssetIn):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    value: YearOut | None  # None: im Jahr nicht (mehr) im Betrieb
    schedule: list[YearOut]


class AveuerLineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    number: int | None
    group: str
    label: str
    value: Decimal


class RegisterOut(BaseModel):
    year: int
    form_year: int
    small_business: bool
    assets: list[AssetOut]
    lines: list[AveuerLineOut]


class CandidateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    invoice_id: uuid.UUID
    invoice_ref: str
    name: str
    supplier: str | None
    acquired_on: date
    cost: Decimal
    group: Group
