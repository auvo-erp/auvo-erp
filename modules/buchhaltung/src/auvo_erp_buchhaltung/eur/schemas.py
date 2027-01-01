"""Ein- und Ausgaben der API /api/buchhaltung/eur."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class LineOut(BaseModel):
    number: int
    label: str
    section: str
    abz: Decimal
    nabz: Decimal
    manual: bool
    twocol: bool
    total: bool
    codes: list[str]


class CheckOut(BaseModel):
    id: str
    ok: bool
    level: Literal["error", "warning"]
    title: str
    items: list[str]


class ClosingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    year: int
    form_year: int
    profit: Decimal
    preliminary: bool
    note: str | None
    closed_at: datetime


class ReportOut(BaseModel):
    year: int
    date_from: date
    date_to: date
    full_year: bool
    form_year: int
    form_source: str
    small_business: bool
    preliminary: bool
    profit: Decimal
    sections: dict[str, str]
    lines: list[LineOut]
    checks: list[CheckOut]
    closing: ClosingOut | None
    deviations: list[str]


class FlowOut(BaseModel):
    code: str
    code_label: str
    amount: Decimal
    source: str
    source_label: str
    date: date | None
    ref: str
    text: str | None
    link: str | None
    account: str | None
    note: str | None


class CodeOut(BaseModel):
    code: str
    label: str
    line: int
    line_label: str
    manual_only: bool


class YearsOut(BaseModel):
    years: list[int]
    current: int


class ManualIn(BaseModel):
    year: int = Field(ge=2000, le=2100)
    code: str = Field(min_length=1, max_length=20)
    amount: Decimal = Field(max_digits=14, decimal_places=2)
    note: str | None = Field(None, max_length=2000)


class ManualPatch(BaseModel):
    code: str | None = Field(None, min_length=1, max_length=20)
    amount: Decimal | None = Field(None, max_digits=14, decimal_places=2)
    note: str | None = Field(None, max_length=2000)


class ManualOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    year: int
    code: str
    code_label: str = ""
    line: int | None = None
    amount: Decimal
    note: str | None
    updated_at: datetime


class CloseIn(BaseModel):
    year: int = Field(ge=2000, le=2100)
    note: str | None = Field(None, max_length=2000)
    confirm_preliminary: bool = False


# ---------- Dashboard (seit 0.2) ----------


class MonthProfit(BaseModel):
    month: date  # erster des Monats
    profit: Decimal


class DashboardProfit(BaseModel):
    """Widget „Gewinn im laufenden Jahr“: Zwischenstand vom 1.1. bis zum Stichtag (ohne
    Jahreswerte von Hand), Vorjahr im selben Zeitraum, Gewinn je Monat."""

    year: int
    date_from: date
    date_to: date
    profit: Decimal
    income: Decimal
    expenses: Decimal
    preliminary: bool
    open_checks: int  # Prüfungen mit Fehler
    previous_profit: Decimal | None  # None: im Vorjahreszeitraum keine Zahlungen
    months: list[MonthProfit]


# ---------- Ausfüllhilfe (seit 0.64) ----------


class HelpLine(BaseModel):
    number: int | None
    label: str
    value: str | None = None  # so, wie er in ELSTER eingetragen wird
    nabz: str | None = None  # Spalte „nicht abziehbar“
    computed: bool = False  # Summe, rechnet ELSTER selbst: nur vergleichen
    hint: str | None = None


class HelpSection(BaseModel):
    form: Literal["EÜR", "AVEÜR"]
    title: str
    lines: list[HelpLine]


class HelpOut(BaseModel):
    year: int
    form_year: int
    form_source: str
    small_business: bool
    preliminary: bool
    open_checks: list[str]
    sections: list[HelpSection]
