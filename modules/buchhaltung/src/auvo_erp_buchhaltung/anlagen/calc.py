"""Abschreibung eines Anlageguts je Jahr (ohne Datenbank).

- linear (§ 7 Abs. 1 EStG): gleiche Beträge, im ersten Jahr ab dem Monat der Anschaffung
- degressiv (§ 7 Abs. 2 EStG): höchster zulässiger Satz vom Buchwert, nur für die gesetzlichen
  Zeiträume; Wechsel zur linearen AfA (§ 7 Abs. 3), sobald sie mehr ergibt
- full: Computerhardware und Software, ganz im Jahr der Anschaffung (BMF 22.02.2022)
- Sonderabschreibung nach § 7g Abs. 5 EStG zusätzlich, Beträge je Jahr von Hand; nach den fünf
  Jahren wird der Restwert auf die restliche Nutzungsdauer verteilt (§ 7a Abs. 9)

`opening_year`/`opening_value`: Buchwert am 1.1. bei Übernahme eines älteren Anlageguts. Davor
rechnet AuVo nichts, danach verteilt sich dieser Wert auf die restliche Nutzungsdauer.
"""

from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

CENT = Decimal("0.01")
ZERO = Decimal("0.00")
Group = Literal["immateriell", "kfz", "buero", "andere"]
Method = Literal["linear", "degressive", "full"]
SPECIAL_YEARS = 5  # Jahr der Anschaffung und die vier folgenden
FULL_SINCE = date(2021, 1, 1)

# (von, bis, Vielfaches der linearen AfA, höchstens): § 7 Abs. 2 EStG in den jeweiligen Fassungen
DEGRESSIVE = (
    (date(2020, 1, 1), date(2022, 12, 31), Decimal("2.5"), Decimal("0.25")),
    (date(2024, 4, 1), date(2024, 12, 31), Decimal("2"), Decimal("0.20")),
    (date(2025, 7, 1), date(2027, 12, 31), Decimal("3"), Decimal("0.30")),
)


def q(value: Decimal) -> Decimal:
    return value.quantize(CENT, ROUND_HALF_UP)


@dataclass(frozen=True)
class Asset:
    group: Group
    acquired_on: date
    cost: Decimal
    method: Method
    life_years: int | None = None
    opening_year: int | None = None
    opening_value: Decimal | None = None
    special: dict[int, Decimal] = field(default_factory=dict)
    disposed_on: date | None = None

    @property
    def first_year(self) -> int:
        return self.opening_year or self.acquired_on.year


@dataclass(frozen=True)
class YearValue:
    year: int
    start: Decimal  # Buchwert am 1.1.
    added: Decimal
    special: Decimal
    afa: Decimal
    disposed: Decimal  # Restbuchwert beim Abgang
    end: Decimal


def degressive_rate(acquired_on: date, life_years: int) -> Decimal | None:
    """Höchster zulässiger Satz oder None, wenn das Gesetz für das Datum keinen kennt."""
    for start, end, factor, cap in DEGRESSIVE:
        if start <= acquired_on <= end:
            return min(cap, factor / life_years)
    return None


def special_limit(asset: Asset) -> Decimal:
    share = Decimal("0.40") if asset.acquired_on >= date(2024, 1, 1) else Decimal("0.20")
    return q(asset.cost * share)


def _remaining(asset: Asset, year: int) -> int:
    """Monate der Nutzungsdauer, die am 1.1. (im ersten Jahr: im Kaufmonat) übrig sind."""
    a = asset.acquired_on
    elapsed = max((year - a.year) * 12 - (a.month - 1), 0)
    return max((asset.life_years or 1) * 12 - elapsed, 0)


def _months(asset: Asset, year: int) -> int:
    first = asset.acquired_on.month if year == asset.acquired_on.year else 1
    gone = asset.disposed_on
    last = gone.month if gone and gone.year == year else 12
    return max(last - first + 1, 0)


def schedule(asset: Asset, until: int) -> list[YearValue]:
    """Alle Jahre ab der Anschaffung (oder Übernahme) bis `until`, höchstens bis zum Abgang."""
    out: list[YearValue] = []
    book = asset.opening_value if asset.opening_year else ZERO
    assert book is not None
    linear = asset.method == "linear"
    base, base_months = ZERO, 1  # gleichmäßig verteilter Wert und seine Monate
    if asset.disposed_on:
        until = min(until, asset.disposed_on.year)
    for year in range(asset.first_year, until + 1):
        start = book
        added = asset.cost if year == asset.acquired_on.year else ZERO
        value = start + added
        remaining, months = _remaining(asset, year), _months(asset, year)
        if year == asset.first_year or (
            asset.special and year == asset.acquired_on.year + SPECIAL_YEARS
        ):
            base, base_months = value, max(remaining, 1)
            linear = linear or year > asset.first_year
        if asset.method == "full":
            afa = value
        else:
            months = min(months, remaining)
            if not linear:
                rate = degressive_rate(asset.acquired_on, asset.life_years or 1) or ZERO
                falling = q(value * rate * months / 12)
                if q(value * months / max(remaining, 1)) >= falling:
                    linear, base, base_months = True, value, max(remaining, 1)
                else:
                    afa = falling
            if linear:
                afa = value if months >= remaining else q(base * months / base_months)
        afa = min(afa, value)
        special = min(asset.special.get(year, ZERO), value - afa)
        rest = value - afa - special
        gone = asset.disposed_on is not None and asset.disposed_on.year == year
        book = ZERO if gone else rest
        out.append(YearValue(year, start, added, special, afa, rest if gone else ZERO, book))
    return out


def year_value(asset: Asset, year: int) -> YearValue | None:
    """Werte eines Jahres; None vor Anschaffung oder Übernahme und nach dem Abgang."""
    if year < asset.first_year or (asset.disposed_on and asset.disposed_on.year < year):
        return None
    return schedule(asset, year)[-1]


def last_year(asset: Asset) -> int:
    """Letztes Jahr mit Abschreibung (für die Übersicht je Anlagegut)."""
    if asset.disposed_on:
        return asset.disposed_on.year
    if asset.method == "full":
        return asset.first_year
    end = asset.acquired_on.year * 12 + asset.acquired_on.month - 2 + (asset.life_years or 1) * 12
    return max(end // 12, asset.first_year)


def problems(asset: Asset) -> list[tuple[str, str]]:
    """Fachliche Fehler als (Feld, Text)."""
    a, out = asset, []
    movable = a.group != "immateriell"
    if a.disposed_on and a.disposed_on < a.acquired_on:
        out.append(("disposed_on", "Abgang liegt vor der Anschaffung"))
    if a.method == "full":
        if a.acquired_on < FULL_SINCE:
            out.append(("method", "Sofort abschreiben geht erst bei Anschaffung ab 2021"))
        if a.group == "kfz":
            out.append(("method", "Gilt nur für Computer, Zubehör und Software"))
    elif not a.life_years:
        out.append(("life_years", "Nutzungsdauer in Jahren angeben"))
    if a.method == "degressive":
        if not movable:
            out.append(("method", "Degressiv geht nur bei beweglichen Wirtschaftsgütern"))
        elif degressive_rate(a.acquired_on, a.life_years or 1) is None:
            out.append(("method", "Für dieses Anschaffungsdatum gibt es keine degressive AfA"))
    if (a.opening_year is None) != (a.opening_value is None):
        out.append(("opening_value", "Jahr und Buchwert zusammen angeben"))
    elif a.opening_year is not None and a.opening_value is not None:
        if a.opening_year <= a.acquired_on.year:
            out.append(("opening_year", "Die Übernahme muss nach dem Jahr der Anschaffung liegen"))
        elif a.disposed_on and a.disposed_on.year < a.opening_year:
            out.append(("opening_year", "Die Übernahme liegt nach dem Abgang"))
        if a.opening_value > a.cost:
            out.append(("opening_value", "Buchwert ist höher als die Anschaffungskosten"))
        elif a.opening_value and a.method == "full":
            out.append(("opening_value", "Schon im Jahr der Anschaffung abgeschrieben"))
        elif a.opening_value and a.life_years and not _remaining(a, a.opening_year):
            out.append(
                (
                    "opening_value",
                    "Die Nutzungsdauer ist da schon abgelaufen: Buchwert 0 oder eine längere "
                    "Nutzungsdauer angeben",
                )
            )
    if a.special:
        first = a.acquired_on.year
        if not movable:
            out.append(("special", "Sonderabschreibung nur bei beweglichen Wirtschaftsgütern"))
        elif a.opening_year is not None:
            out.append(
                (
                    "special",
                    "Bei Sonderabschreibung den Buchwert leer lassen und alle Jahre eintragen",
                )
            )
        elif any(not first <= y < first + SPECIAL_YEARS for y in a.special):
            out.append(("special", f"Nur in den Jahren {first} bis {first + SPECIAL_YEARS - 1}"))
        elif sum(a.special.values()) > special_limit(a):
            text = str(special_limit(a)).replace(".", ",")
            out.append(("special", f"Zusammen höchstens {text} €"))
        elif not out:
            done = {v.year: v.special for v in schedule(a, max(a.special))}
            if any(done.get(y, ZERO) != v for y, v in a.special.items()):
                out.append(("special", "Mehr als der Buchwert, der noch übrig ist"))
    return out
