"""Voranmeldungszeiträume und Fristen (§ 18 UStG, § 46 UStDV, § 108 Abs. 3 AO)."""

from dataclasses import dataclass
from datetime import date, timedelta

MONTHS = (
    "Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September",
    "Oktober", "November", "Dezember",
)  # fmt: skip
ROMAN = ("I", "II", "III", "IV")


@dataclass(frozen=True)
class Period:
    """Zeitraum mit der Nummer aus ELSTER: 1 bis 12 = Monat, 41 bis 44 = Vierteljahr."""

    year: int
    number: int

    @property
    def months(self) -> tuple[int, int]:
        if self.number > 40:
            last = (self.number - 40) * 3
            return last - 2, last
        return self.number, self.number

    @property
    def start(self) -> date:
        return date(self.year, self.months[0], 1)

    @property
    def end(self) -> date:
        return _month(self.year, self.months[1] + 1) - timedelta(days=1)

    @property
    def last(self) -> bool:
        return self.months[1] == 12

    @property
    def label(self) -> str:
        if self.number > 40:
            return f"{ROMAN[self.number - 41]}. Quartal {self.year}"
        return f"{MONTHS[self.number - 1]} {self.year}"

    def due(self, extension: bool) -> date:
        """Zehnter Tag nach Ablauf, mit Dauerfristverlängerung einen Monat später."""
        first = _month(self.year, self.months[1] + (2 if extension else 1))
        return workday(first + timedelta(days=9))


def _month(year: int, month: int) -> date:
    return date(year + (month - 1) // 12, (month - 1) % 12 + 1, 1)


def periods(year: int, interval: str) -> list[Period]:
    numbers = {"month": range(1, 13), "quarter": range(41, 45), "none": ()}[interval]
    return [Period(year, n) for n in numbers]


def easter(year: int) -> date:
    """Ostersonntag (Gaußsche Osterformel in der Fassung von Meeus/Jones/Butcher)."""
    a, (b, c) = year % 19, divmod(year, 100)
    d, e = divmod(b, 4)
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    month, day = divmod(h + m - 7 * n + 114, 31)
    return date(year, month, day + 1)


def workday(day: date) -> date:
    """Nächster Werktag, wenn der Tag auf ein Wochenende oder einen bundesweiten Feiertag fällt."""
    sunday = easter(day.year)
    free = {sunday + timedelta(days=n) for n in (-2, 1, 39, 50)} | {
        date(day.year, m, d) for m, d in ((1, 1), (5, 1), (10, 3), (12, 25), (12, 26))
    }
    while day.weekday() >= 5 or day in free:
        day += timedelta(days=1)
    return day
