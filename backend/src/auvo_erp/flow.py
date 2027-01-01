"""Belegfluss (seit 0.75): welche Belege zusammengehören, vom Angebot bis zur Zahlung.

Module melden an:
- `ctx.add_flow_kind(…)`: eine Belegart mit einer Funktion, die Belege zu IDs lädt;
- `ctx.add_flow_links(up=…, down=…)`: welche Belege vor (`up`) oder nach (`down`) anderen liegen;
- `ctx.add_open_end(…)`: was zu Ende gebracht werden sollte, z. B. „Auftrag erledigt, noch keine
  Rechnung“.

Ein Beleg zeigt alles, woraus er entstanden ist, und alles, was daraus entstanden ist. Führt der
Weg zurück in einen anderen Bereich (Bestellung → Auftrag), endet er dort: Eine Sammelbestellung
zeigt die Aufträge, aber nicht deren Rechnungen; ein Auftrag zeigt die Sammelbestellung, aber
nicht die anderen Aufträge darin. Hier wird nur gelesen.
"""

import uuid
from collections.abc import Awaitable, Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from sqlalchemy import Select
from sqlalchemy.ext.asyncio import AsyncSession

GROUPS = {"sales": "Verkauf", "purchase": "Einkauf", "production": "Fertigung"}
MAX_DOCS = 300
STALE_DAYS = 7  # Entwürfe und abgelaufene Angebote gelten danach als liegen geblieben

Ref = tuple[str, uuid.UUID]  # (Belegart, ID), z. B. ("rechnungen.invoice", …)


@dataclass(frozen=True)
class FlowDoc:
    """Ein Beleg. `status` steht als Text in der Zeile, `tone` ist die Farbe des Badges
    (neutral, info, good, warn, cancelled)."""

    kind: str
    id: uuid.UUID
    label: str  # „Rechnung“, „Abschlagsrechnung“ …
    path: str
    number: str | None = None
    subtitle: str | None = None
    day: date | None = None
    amount: Decimal | None = None
    net: bool = False  # Betrag ist netto
    status: str = ""
    tone: str = "neutral"
    hint: str | None = None
    state: str = ""  # Status als Schlüssel, für die Regeln der Module
    step_state: str | None = None  # Text in der Leiste, wenn er vom Status abweicht
    void: bool = False  # storniert oder ersetzt: zählt in der Leiste nicht
    open: Decimal | None = None  # noch zu zahlen (nur Rechnungen)
    due: date | None = None


@dataclass(frozen=True)
class FlowAction:
    label: str
    path: str


@dataclass
class Flow:
    start: Ref
    docs: list[FlowDoc] = field(default_factory=list)

    def of(self, kind: str) -> list[FlowDoc]:
        """Gültige Belege einer Art."""
        return [d for d in self.docs if d.kind == kind and not d.void]


LoadFn = Callable[[AsyncSession, Collection[uuid.UUID]], Awaitable[Iterable[FlowDoc]]]
LinkFn = Callable[[AsyncSession, Mapping[str, set[uuid.UUID]]], Awaitable[Iterable[Ref]]]


@dataclass(frozen=True)
class FlowKind:
    key: str  # <modul>.<name>
    module: str
    permission: str
    group: str  # Schlüssel aus GROUPS
    load: LoadFn
    order: int = 100
    step: str | None = None  # Name in der Leiste; leer = kommt dort nicht vor
    # Nächster Schritt, solange es ihn nicht gibt, z. B. „Rechnung erstellen“
    action: Callable[[Flow], FlowAction | None] | None = None
    action_permission: str = ""
    # Fehlenden Schritt überhaupt zeigen? (Standard: ja, blass)
    expected: Callable[[Flow], bool] | None = None
    pays: str | None = None  # Zahlungen: Belegart, die sie begleichen


@dataclass(frozen=True)
class FlowLinks:
    module: str
    up: LinkFn | None = None
    down: LinkFn | None = None


@dataclass(frozen=True)
class OpenEndScope:
    """Wonach eine Regel sucht: Belege ab einem Tag oder genau diese Belege; `skip` sind
    ausgeblendete („Passt so“, seit 0.78)."""

    since: date | None = None
    ids: Collection[uuid.UUID] | None = None
    limit: int = 5
    skip: Collection[uuid.UUID] = ()

    def filter(self, stmt: Select, id_column, day) -> Select:
        """Abfrage auf diese Belege eingrenzen; `day` ist der Tag, für den `since` gilt."""
        if self.since is not None:
            stmt = stmt.where(day >= self.since)
        if self.ids is not None:
            stmt = stmt.where(id_column.in_(self.ids))
        if self.skip:
            stmt = stmt.where(id_column.not_in(self.skip))
        return stmt


OpenEndFn = Callable[[AsyncSession, OpenEndScope], Awaitable[tuple[list[FlowDoc], int]]]


@dataclass(frozen=True)
class OpenEnd:
    key: str
    module: str
    label: str
    kind: str  # Belegart, zu der die Regel gehört
    permission: str
    fn: OpenEndFn
    order: int = 100
    write: str = ""  # Recht für „Passt so“


KINDS: dict[str, FlowKind] = {}
LINKS: dict[str, FlowLinks] = {}
OPEN_ENDS: dict[str, OpenEnd] = {}


def short_date(day: date, today: date) -> str:
    return f"{day:%d.%m.}" if day.year == today.year else f"{day:%d.%m.%Y}"


async def walk(session: AsyncSession, start: Ref, modules: Collection[str]) -> set[Ref]:
    """Alle Belege, aus denen `start` entstanden ist oder die daraus entstanden sind."""
    links = [x for x in LINKS.values() if x.module in modules]

    async def ask(direction: str, refs: set[Ref]) -> set[Ref]:
        by_kind: dict[str, set[uuid.UUID]] = {}
        for kind, id_ in refs:
            by_kind.setdefault(kind, set()).add(id_)
        found: set[Ref] = set()
        for link in links:
            fn = getattr(link, direction)
            if fn is not None:
                found.update(await fn(session, by_kind))
        return {r for r in found if r[0] in KINDS and KINDS[r[0]].module in modules}

    group = KINDS[start[0]].group
    seen, frontier = {start}, {start}
    while frontier and len(seen) < MAX_DOCS:
        found = await ask("up", frontier) - seen
        seen |= found
        frontier = {r for r in found if KINDS[r[0]].group == group}
    frontier = {r for r in seen if KINDS[r[0]].group == group}
    while frontier and len(seen) < MAX_DOCS:
        frontier = await ask("down", frontier) - seen
        seen |= frontier
    return seen


async def load(
    session: AsyncSession, refs: Iterable[Ref], allowed: Callable[[str], bool]
) -> list[FlowDoc]:
    """Belege laden, nur Arten mit Leserecht; sortiert nach Art und Datum."""
    by_kind: dict[str, set[uuid.UUID]] = {}
    for kind, id_ in refs:
        by_kind.setdefault(kind, set()).add(id_)
    docs: list[FlowDoc] = []
    for kind in sorted(by_kind, key=lambda k: (list(GROUPS).index(KINDS[k].group), KINDS[k].order)):
        if not allowed(KINDS[kind].permission):
            continue
        found = list(await KINDS[kind].load(session, by_kind[kind]))
        docs += sorted(found, key=lambda d: (d.day or date.max, d.number or "\uffff"))
    return docs
