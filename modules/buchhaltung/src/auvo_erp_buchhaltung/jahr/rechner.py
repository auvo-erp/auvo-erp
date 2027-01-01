"""Rechner für den Jahresabschluss: betrieblicher Anteil an Telefon und Internet, Räume zu Hause.

Reine Funktionen: Eingaben → Jahreswerte (Code, Betrag, Rechenweg als Notiz).

Räume nach § 4 Abs. 5 Satz 1 Nr. 6b und 6c EStG, BMF-Schreiben vom 15.08.2023
(IV C 6 - S 2145/19/10006 :027):
- Werkstatt, Lager und andere Räume, die keinem Büro entsprechen, sind kein häusliches
  Arbeitszimmer (Rn. 6): anteilige Kosten ohne Begrenzung.
- Büro als häusliches Arbeitszimmer nur, wenn es der Mittelpunkt der Tätigkeit ist (Rn. 12):
  Jahrespauschale 1.260 €, je Monat ein Zwölftel (Rn. 1), oder anteilige Kosten nach Fläche
  (Rn. 9). Sonst Tagespauschale 6 € je Tag, höchstens 1.260 € (Rn. 28); nicht nebeneinander.
- Telefon und Internet sind davon nicht umfasst (Rn. 11).
"""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Literal, Self

from auvo_erp import core_api
from pydantic import BaseModel, ConfigDict, Field, model_validator

CENT = Decimal("0.01")
YEARLY = Decimal("1260.00")
DAILY = Decimal("6.00")

Name = Annotated[str, Field(min_length=1, max_length=60)]
Money = Annotated[Decimal, Field(gt=0, le=100000, decimal_places=2)]
Months = Annotated[int, Field(ge=1, le=12)]
Area = Annotated[Decimal, Field(gt=0, le=10000, decimal_places=2)]


@dataclass(frozen=True)
class Value:
    helper: str
    code: str
    amount: Decimal
    note: str


class _In(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)


class Contract(_In):
    name: Name
    monthly: Money
    months: Months = 12
    percent: Annotated[int, Field(ge=1, le=100)]


class PhoneIn(_In):
    contracts: Annotated[list[Contract], Field(min_length=1, max_length=10)]


class Cost(_In):
    name: Name
    amount: Money  # für das ganze Jahr


class RoomsIn(_In):
    costs: Annotated[list[Cost], Field(max_length=20)] = []
    total_area: Area | None = None
    workshop_area: Area | None = None  # None: keine Werkstatt
    workshop_months: Months = 12
    office: Literal["none", "yearly", "costs", "daily"] = "none"
    office_area: Area | None = None
    office_months: Months = 12
    office_days: Annotated[int, Field(ge=1, le=366)] | None = None

    @model_validator(mode="after")
    def _complete(self) -> Self:
        if self.workshop_area is None and self.office == "none":
            raise ValueError("Werkstatt oder Büro angeben")
        if self.workshop_area is not None or self.office == "costs":
            if not self.costs:
                raise ValueError("Kosten der Wohnung oder des Hauses angeben")
            if self.total_area is None:
                raise ValueError("Gesamtfläche angeben")
            if self.office == "costs" and self.office_area is None:
                raise ValueError("Fläche des Büros angeben")
            used = (self.workshop_area or 0) + (
                self.office_area or 0 if self.office == "costs" else 0
            )
            if used > self.total_area:
                raise ValueError("Die Räume sind zusammen größer als die Gesamtfläche")
        if self.office == "daily" and self.office_days is None:
            raise ValueError("Zahl der Tage angeben")
        return self


def _round(v: Decimal) -> Decimal:
    return v.quantize(CENT, ROUND_HALF_UP)


def _money(v: Decimal) -> str:
    return core_api.format_money(v) + " €"


def _number(v: Decimal) -> str:
    return f"{v.normalize():f}".replace(".", ",")


def phone(data: PhoneIn) -> list[Value]:
    parts, total = [], Decimal("0.00")
    for c in data.contracts:
        amount = _round(c.monthly * c.months * c.percent / 100)
        total += amount
        parts.append(f"{c.name}: {c.months} × {_money(c.monthly)} × {c.percent} %")
    return [Value("telefon", "A_TELEKOM", total, "Betrieblicher Anteil. " + "; ".join(parts))]


def rooms(data: RoomsIn) -> list[Value]:
    out = []
    costs = sum((c.amount for c in data.costs), Decimal("0.00"))
    detail = ", ".join(f"{c.name} {_money(c.amount)}" for c in data.costs)

    def share(area: Decimal, months: int) -> tuple[Decimal, str]:
        assert data.total_area is not None
        amount = _round(costs * area / data.total_area * months / 12)
        text = f"{_number(area)} von {_number(data.total_area)} m² × {_money(costs)}"
        if months < 12:
            text += f" × {months}/12"
        return amount, f"{text} ({detail})"

    if data.workshop_area is not None:
        amount, text = share(data.workshop_area, data.workshop_months)
        out.append(Value("werkstatt", "A_RAUM", amount, f"Werkstatt zu Hause: {text}"))
    if data.office == "costs":
        assert data.office_area is not None
        amount, text = share(data.office_area, data.office_months)
        out.append(Value("buero", "A_ARBZI", amount, f"Arbeitszimmer: {text}"))
    elif data.office == "yearly":
        amount = _round(YEARLY * data.office_months / 12)
        text = f"Arbeitszimmer: Jahrespauschale für {data.office_months} Monate"
        out.append(Value("buero", "A_ARBZI", amount, text))
    elif data.office == "daily":
        assert data.office_days is not None
        amount = min(DAILY * data.office_days, YEARLY)
        text = f"Tagespauschale: {data.office_days} Tage × 6,00 €"
        if DAILY * data.office_days > YEARLY:
            text += ", höchstens 1.260,00 €"
        out.append(Value("buero", "A_HOMEOFFICE", amount, text))
    return out
