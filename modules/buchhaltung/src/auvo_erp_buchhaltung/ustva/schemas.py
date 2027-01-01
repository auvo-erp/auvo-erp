"""Ein- und Ausgaben der Voranmeldung."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Year = Field(ge=2000, le=2100)
Amount = Field(None, max_digits=14, decimal_places=2)


class ConfigIn(BaseModel):
    method: Literal["ist", "soll"]
    interval: Literal["month", "quarter", "none"]
    extension: bool = False
    special_prepayment: Decimal | None = Field(None, ge=0, max_digits=14, decimal_places=2)


class ConfigOut(ConfigIn):
    model_config = ConfigDict(from_attributes=True)

    inherited: bool


class PeriodOut(BaseModel):
    number: int
    label: str
    due: date
    payment: Decimal
    # running: Zeitraum läuft noch, none: Kleinunternehmer ohne Meldepflicht, changed: weicht von
    # der Abgabe ab
    state: Literal["running", "open", "overdue", "filed", "changed", "none"]
    preliminary: bool
    filed_on: date | None


class OverviewOut(BaseModel):
    year: int
    small_business: bool
    config: ConfigOut | None
    # 1/11 der Vorauszahlungen des Vorjahres; None, wenn es nicht ganz abgegeben ist
    suggested_prepayment: Decimal | None
    periods: list[PeriodOut]


class LineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    number: int
    label: str
    section: str
    base_kz: str | None
    base: Decimal | None
    tax_kz: str | None
    tax: Decimal | None
    computed: bool
    total: bool


class CheckOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    level: Literal["error", "warning"]
    title: str
    items: list[str]


class EntryIn(BaseModel):
    year: int = Year
    period: int = Field(ge=1, le=44)
    line: int
    base: Decimal | None = Amount
    tax: Decimal | None = Amount
    note: str = Field(min_length=1, max_length=300)


class EntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    line: int
    base: Decimal | None
    tax: Decimal | None
    note: str


class FilingIn(BaseModel):
    year: int = Year
    period: int = Field(ge=1, le=44)
    filed_on: date
    note: str | None = Field(None, max_length=2000)
    confirm_preliminary: bool = False


class FilingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    corrected: bool
    payment: Decimal
    preliminary: bool
    filed_on: date
    note: str | None
    created_at: datetime


class DetailOut(BaseModel):
    period: PeriodOut
    form_source: str
    sections: dict[str, str]
    lines: list[LineOut]
    checks: list[CheckOut]
    entries: list[EntryOut]
    filings: list[FilingOut]
    deviations: list[str]


class ItemOut(BaseModel):
    day: date
    net: Decimal
    vat: Decimal
    source_label: str
    ref: str
    text: str | None
    link: str | None


class DueOut(BaseModel):
    """Offene Voranmeldungen für das Dashboard."""

    configured: bool
    small_business: bool
    periods: list[PeriodOut]
    year_of: dict[str, int]  # Bezeichnung → Jahr, für den Link
    ec: list["EcDueOut"] = []  # Zusammenfassende Meldungen (seit 0.98)


# ---------- Zusammenfassende Meldung (seit 0.98) ----------


class EcPeriodOut(BaseModel):
    number: int
    label: str
    due: date
    state: Literal["running", "open", "overdue", "filed", "changed", "none"]
    total: int  # Summe in vollen Euro
    filed_on: date | None


class EcDueOut(EcPeriodOut):
    year: int


class EcItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    day: date
    net: Decimal
    ref: str
    invoice_id: uuid.UUID


class EcRowOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    vat_id: str
    kind: Literal["L", "S"]
    amount: int
    party_name: str
    items: list[EcItemOut]


class EcFilingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    corrected: bool
    filed_on: date
    note: str | None
    created_at: datetime


class EcDetailOut(BaseModel):
    period: EcPeriodOut
    rows: list[EcRowOut]
    checks: list[CheckOut]
    filings: list[EcFilingOut]
    deviations: list[str]


class EcFilingIn(BaseModel):
    year: int = Year
    period: int = Field(ge=1, le=44)
    filed_on: date
    note: str | None = Field(None, max_length=2000)
