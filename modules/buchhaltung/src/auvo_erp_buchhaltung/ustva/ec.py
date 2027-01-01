"""Zusammenfassende Meldung (§ 18a UStG, seit 0.98): Umsätze mit Unternehmen in der EU je
USt-IdNr. für das Bundeszentralamt für Steuern. AuVo übermittelt nichts.

- Zeitraum: Vierteljahr. Liegen die Lieferungen von Waren im Vierteljahr oder in einem der vier
  davor über 50.000 €, gilt der Monat (Abs. 1). Das ergibt sich aus den Belegen, eine schon
  festgehaltene Abgabe lässt den Zeitraum stehen.
- Leistungen gehören bei monatlicher Abgabe in den letzten Monat des Vierteljahrs (Abs. 2).
- Frist: der 25. nach Ablauf, die Dauerfristverlängerung gilt nicht. Wird die Grenze erst im
  Vierteljahr überschritten, zählt für die Monate davor derselbe Tag wie für diesen Monat.
- Ohne Umsätze ist nichts zu melden, Kleinunternehmer melden nie (Abs. 4).
- Berichtigung binnen eines Monats (Abs. 10).
"""

import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from auvo_erp import core_api
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..eur import links
from ..eur.compute import money
from . import compute
from .models import EcFiling
from .periods import Period, workday

LIMIT = Decimal(50_000)
KINDS = {"L": "Lieferung von Waren", "S": "sonstige Leistung"}


@dataclass(frozen=True)
class Item:
    day: date
    vat_id: str
    kind: str  # L | S
    net: Decimal
    invoice_id: uuid.UUID
    ref: str
    party_name: str


@dataclass(frozen=True)
class Row:
    """Eine Zeile der Meldung."""

    vat_id: str
    kind: str
    amount: int
    party_name: str
    items: tuple[Item, ...] = ()

    @property
    def key(self) -> str:
        return f"{self.vat_id} {self.kind}"


@dataclass(frozen=True)
class PeriodState:
    period: Period
    due: date
    state: str
    total: int
    filed_on: date | None

    def out(self) -> dict:
        return {
            "number": self.period.number,
            "label": self.period.label,
            "due": self.due,
            "state": self.state,
            "total": self.total,
            "filed_on": self.filed_on,
        }


def _quarter(day: date) -> tuple[int, int]:
    return day.year, (day.month - 1) // 3


@dataclass
class EcData:
    year: int
    small_business: bool
    items: list[Item] = field(default_factory=list)
    filings: dict[int, list[EcFiling]] = field(default_factory=dict)  # neueste zuerst

    def goods(self, year: int, quarter: int, until: int = 3) -> Decimal:
        """Lieferungen von Waren im Vierteljahr, bei `until` nur bis zu diesem Monat."""
        return sum(
            (
                i.net
                for i in self.items
                if i.kind == "L"
                and _quarter(i.day) == (year, quarter)
                and (i.day.month - 1) % 3 < until
            ),
            Decimal(0),
        )

    def monthly(self, quarter: int) -> bool:
        months = range(quarter * 3 + 1, quarter * 3 + 4)
        if 41 + quarter in self.filings:
            return False
        if any(m in self.filings for m in months):
            return True
        before = [divmod(self.year * 4 + quarter - n, 4) for n in range(5)]
        return any(self.goods(y, q) > LIMIT for y, q in before)

    @property
    def periods(self) -> list[Period]:
        out = []
        for q in range(4):
            numbers = range(q * 3 + 1, q * 3 + 4) if self.monthly(q) else (41 + q,)
            out += [Period(self.year, n) for n in numbers]
        return out

    def of(self, p: Period) -> list[Item]:
        if p.number > 40:
            return [i for i in self.items if p.start <= i.day <= p.end]
        month = p.number
        out = [i for i in self.items if i.kind == "L" and p.start <= i.day <= p.end]
        if month % 3 == 0:
            quarter = (self.year, month // 3 - 1)
            out += [i for i in self.items if i.kind == "S" and _quarter(i.day) == quarter]
        return out

    def due(self, p: Period) -> date:
        end = p.end
        if p.number <= 40:
            quarter = (p.number - 1) // 3
            before = [divmod(self.year * 4 + quarter - n, 4) for n in range(1, 5)]
            if not any(self.goods(y, q) > LIMIT for y, q in before):
                for n in range(1, 4):  # Monat, in dem die Grenze überschritten wurde
                    if self.goods(self.year, quarter, n) > LIMIT:
                        end = max(end, Period(self.year, quarter * 3 + n).end)
                        break
        return workday(end + timedelta(days=25))


async def load(session: AsyncSession, year: int) -> EcData:
    small = (await compute._settings(session)).small_business
    data = EcData(year, small(year))
    for f in await session.scalars(
        select(EcFiling).where(EcFiling.year == year).order_by(EcFiling.created_at.desc())
    ):
        data.filings.setdefault(f.period, []).append(f)
    if data.small_business or not (api := await links.sales(session)):
        return data
    parties: dict[uuid.UUID, core_api.PartyInfo | None] = {}
    # ein Jahr mehr für die Grenze der vier Vierteljahre davor
    events = await api.vat_events(
        session, date(year - 1, 1, 1), date(year, 12, 31), lambda _year: True
    )
    for e in events:
        if e.tax_case != "eu" or e.small_business or small(e.day.year):
            continue
        if e.party_id not in parties:
            parties[e.party_id] = await core_api.get_party(session, e.party_id)
        p = parties[e.party_id]
        data.items.append(
            Item(
                day=e.day,
                vat_id=e.vat_id or (p.vat_id if p else None) or "",
                kind="S" if e.is_service else "L",
                net=e.net,
                invoice_id=e.invoice_id,
                ref=e.invoice_number,
                party_name=p.display_name if p else "",
            )
        )
    return data


def rows(data: EcData, p: Period) -> list[Row]:
    """Zeilen der Meldung in vollen Euro; was sich im Zeitraum aufhebt, fehlt."""
    groups: dict[tuple[str, str], list[Item]] = {}
    for i in data.of(p):
        groups.setdefault((i.vat_id, i.kind), []).append(i)
    out = []
    for (vat_id, kind), items in sorted(groups.items()):
        amount = int(sum(i.net for i in items).quantize(Decimal(1), ROUND_HALF_UP))
        if amount:
            names = sorted({i.party_name for i in items if i.party_name})
            out.append(Row(vat_id, kind, amount, ", ".join(names), tuple(items)))
    return out


def snapshot(found: list[Row]) -> dict[str, str]:
    return {r.key: str(r.amount) for r in found}


def deviations(found: list[Row], filing: EcFiling) -> list[str]:
    """Zeilen, die heute anders sind als bei der letzten Abgabe."""
    now, out = snapshot(found), []
    for key in sorted({*now, *filing.values}):
        old, new = filing.values.get(key, "0"), now.get(key, "0")
        if old != new:
            vat_id, _, kind = key.rpartition(" ")
            out.append(
                f"{vat_id or 'ohne USt-IdNr.'}, {KINDS[kind]}: abgegeben {money(Decimal(old))}, "
                f"heute {money(Decimal(new))}"
            )
    return out


def checks(found: list[Row]) -> list[compute.Check]:
    bad = [r for r in found if not core_api.eu_vat_id(r.vat_id)]
    if not bad:
        return []
    return [
        compute.Check(
            "ustid",
            "error",
            "USt-IdNr. fehlt oder passt nicht: beim Kunden eintragen",
            tuple(f"{r.party_name}: {r.vat_id or 'keine'}" for r in bad),
        )
    ]


def state_of(data: EcData, p: Period, today: date) -> PeriodState:
    found, filed, due = rows(data, p), data.filings.get(p.number, []), data.due(p)
    if filed:
        state = "changed" if deviations(found, filed[0]) else "filed"
    elif not found:
        state = "none"
    elif today <= p.end:
        state = "running"
    else:
        state = "overdue" if today > due else "open"
    return PeriodState(
        p, due, state, sum(r.amount for r in found), filed[0].filed_on if filed else None
    )


def states(data: EcData, today: date) -> list[PeriodState]:
    return [state_of(data, p, today) for p in data.periods]
