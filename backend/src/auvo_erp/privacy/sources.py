"""Quellen mit Kundendaten für Auskunft und Löschung (seit 0.70).

Der Kern und jedes Modul melden an, was sie zu einem Kunden speichern (`ctx.add_privacy`).
`collect` liefert die Einträge samt Aufbewahrungspflicht, `erase` löscht die, die der Kern
freigegeben hat. Vorschau und Löschung nutzen so dieselben Daten.
"""

import uuid
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

# none:           ohne Pflicht, wird gelöscht
# document:       Buchungsbeleg (§ 147 Abs. 1 Nr. 4 AO, § 257 Abs. 1 Nr. 4 HGB)
# letter:         Handels- oder Geschäftsbrief (Nr. 2 und 3)
# offer:          Angebot, aus dem kein Auftrag wurde; Pflicht umstritten, wer löscht entscheidet
# correspondence: Geschäftsbrief nur, wenn es sonst etwas Aufzubewahrendes gibt
# attached:       hängt am Kunden, geht mit ihm und bleibt bei einer Sperre
Retention = Literal["none", "document", "letter", "offer", "correspondence", "attached"]


@dataclass(frozen=True)
class PrivacyFile:
    """Datei der Dateiablage, die zur Auskunft gehört."""

    id: uuid.UUID
    filename: str


@dataclass(frozen=True)
class PrivacyItem:
    id: uuid.UUID
    title: str  # z. B. „Rechnung R2026-0012“
    day: date | None = None  # maßgeblich für die Frist, wenn `counts_from` fehlt
    retention: Retention = "none"
    # Bezeichnung → Wert, für die Auskunft; leere Angaben entfallen
    fields: Mapping[str, object] = field(default_factory=dict)
    # langer Inhalt (Mailtext): nur in der Datei, nicht im PDF
    content: str | None = None
    files: tuple[PrivacyFile, ...] = ()
    # Bezug im Audit-Log, dessen Einträge beim Löschen geschwärzt werden
    entity_type: str | None = None
    # Grund, warum jetzt weder gelöscht noch gesperrt werden soll, z. B. „noch offen: 50,00 €“
    blocker: str | None = None
    # Frist zählt erst ab hier, z. B. bei verketteten Belegen (seit 0.71, `linked_days`)
    counts_from: date | None = None
    hold: str = ""  # Grund dafür, setzt der Kern (`ctx.add_privacy_hold`)

    def __post_init__(self) -> None:
        kept = {k: str(v) for k, v in self.fields.items() if v not in (None, "", [], {})}
        object.__setattr__(self, "fields", kept)


CollectFn = Callable[[AsyncSession, uuid.UUID], Awaitable[Sequence[PrivacyItem]]]
EraseFn = Callable[[AsyncSession, uuid.UUID, Sequence[PrivacyItem]], Awaitable[None]]
# Läuft bei jeder Löschung und Sperre, z. B. um Zuordnungen zu lösen
DetachFn = Callable[[AsyncSession, uuid.UUID], Awaitable[None]]


@dataclass(frozen=True)
class PrivacySource:
    key: str  # Kern: core.<name>, Module: <modul>.<name>
    label: str
    collect: CollectFn
    erase: EraseFn | None = None
    detach: DetachFn | None = None
    order: int = 50
    # Spalten (party_id, Datum): danach findet das Aufräumen, wer infrage kommt (seit 0.71)
    activity: tuple = ()


# Verlängert Fristen aus einem anderen Modul heraus, z. B. Belege zu Anlagegütern:
# (Sitzung, Einträge) → Eintrag → (Frist zählt ab, Grund)
HoldFn = Callable[
    [AsyncSession, Sequence[PrivacyItem]], Awaitable[Mapping[uuid.UUID, tuple[date, str]]]
]


@dataclass(frozen=True)
class Processing:
    """Eintrag im Verarbeitungsverzeichnis (Art. 30 DSGVO, seit 0.71)."""

    key: str
    title: str
    purpose: str
    persons: str
    data: str
    legal: str
    recipients: str
    retention: str
    order: int = 50
    module: str | None = None  # None: Kern


HOLDS: dict[str, HoldFn] = {}
PROCESSINGS: dict[str, Processing] = {}


SOURCES: dict[str, PrivacySource] = {}


def register_source(source: PrivacySource) -> None:
    SOURCES[source.key] = source


def forget_modules() -> None:
    """Anmeldungen der Module vergessen (vor dem erneuten Aktivieren)."""
    HOLDS.clear()
    for registry in (SOURCES, PROCESSINGS):
        for key in [k for k in registry if not k.startswith("core.")]:
            del registry[key]


def linked_days(
    days: Mapping[uuid.UUID, date], links: Iterable[tuple[uuid.UUID, uuid.UUID | None]]
) -> dict[uuid.UUID, date]:
    """Verkettete Belege (Storno, Schlussrechnung, Verrechnung) laufen gemeinsam ab: je Beleg der
    späteste Tag seiner Kette. Verknüpfungen zu unbekannten Belegen zählen nicht."""
    parent = {i: i for i in days}

    def root(i: uuid.UUID) -> uuid.UUID:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for a, b in links:
        if a in parent and b in parent:
            parent[root(a)] = root(b)
    latest: dict[uuid.UUID, date] = {}
    for i, day in days.items():
        r = root(i)
        latest[r] = max(day, latest.get(r, day))
    return {i: latest[root(i)] for i in days}


def ordered() -> list[PrivacySource]:
    return sorted(SOURCES.values(), key=lambda s: (s.order, s.key))
