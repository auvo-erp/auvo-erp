"""Aufräumen nach Fristen (seit 0.71): vorschlagen, freigeben, ausführen.

Drei Arten: `locked` – die Sperre ist abgelaufen, der Kunde kann ganz weg; `contact` – ein Kontakt
ohne Auftrag, von dem seit Jahren nichts kam; `documents` – alte Belege von Kunden, die bleiben.
Von selbst wird nichts gelöscht.
"""

import hashlib
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Literal

from sqlalchemy import Date, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import Settings
from ..parties.models import Party
from . import service
from .service import Conflict, Decision, Plan
from .sources import PrivacySource, ordered

Kind = Literal["locked", "contact", "documents"]
_DUTY = ("document", "letter", "offer")


@dataclass
class Suggestion:
    kind: Kind
    party: Party
    last_day: date | None
    sections: list[tuple[PrivacySource, list[Decision]]]
    plan: Plan

    @property
    def decisions(self) -> list[Decision]:
        return [d for _, ds in self.sections for d in ds]

    @property
    def fingerprint(self) -> str:
        parts = sorted(f"{s.key}:{d.item.id}" for s, ds in self.sections for d in ds)
        return hashlib.sha256("\n".join([self.kind, *parts]).encode()).hexdigest()[:32]


def _years_before(today: date, years: int) -> date:
    try:
        return today.replace(year=today.year - years)
    except ValueError:  # 29. Februar
        return today.replace(year=today.year - years, day=28)


def _last_contact(party: Party, last: date | None) -> date | None:
    """Letzter bekannter Vorgang, sonst der Tag der Anlage. Bei Kunden aus dem Import ist das nur
    der Tag des Imports und sagt nichts: None, wenn auch kein Vorgang bekannt ist."""
    if party.dolibarr_id is not None:
        return last
    return max(party.created_at.astimezone().date(), last or date.min)


async def _activity(session: AsyncSession) -> dict[uuid.UUID, tuple[date, date]]:
    """Je Kunde der erste und der letzte Tag, an dem etwas war."""
    found: dict[uuid.UUID, tuple[date, date]] = {}
    for source in ordered():
        if not source.activity:
            continue
        party, column = source.activity
        day = cast(column, Date)
        for party_id, first, last in await session.execute(
            select(party, func.min(day), func.max(day))
            .where(party.is_not(None), column.is_not(None))
            .group_by(party)
        ):
            old = found.get(party_id, (first, last))
            found[party_id] = min(old[0], first), max(old[1], last)
    return found


def _expired(plan: Plan, day_limit: date) -> list[tuple[PrivacySource, list[Decision]]]:
    """Belege eines Kunden, der bleibt. Alle warten die längste Frist ab, damit ein Auftrag nicht
    vor seiner Rechnung verschwindet; Offenes bleibt."""
    result = []
    for source, decisions in plan.sections:
        old = [
            d
            for d in decisions
            if d.item.retention in _DUTY
            and not d.keep
            and not d.item.blocker
            and d.item.day is not None
            and (d.item.counts_from or d.item.day) < day_limit
        ]
        if old and source.erase is not None:
            result.append((source, old))
    return result


async def _check(
    session: AsyncSession,
    settings: Settings,
    party: Party,
    kind: Kind,
    *,
    keep_offers: bool,
    today: date,
    activity: tuple[date, date] | None,
) -> Suggestion | None:
    """Trifft die Art auf diesen Kunden zu? Vorschlag und Ausführung prüfen dasselbe."""
    if (kind == "locked") != (party.locked_at is not None):
        return None
    limits = await service.years_of(session, settings)
    # Bei `documents` entscheidet die Frist, nicht der Schalter für Angebote
    offers = keep_offers if kind == "contact" else True
    plan = await service.plan(session, settings, party, keep_offers=offers, today=today)
    if kind == "documents":
        # Belege vor dem 1.1. dieses Jahres sind abgelaufen
        old = _expired(plan, date(today.year - max(limits.document, limits.letter), 1, 1))
        if not old:
            return None
        last = max(d.item.day for _, ds in old for d in ds if d.item.day)
        return Suggestion(kind, party, last, old, plan)
    if plan.result != "delete" or plan.blockers:
        return None
    if kind == "locked":
        last = party.locked_until
    else:
        last = _last_contact(party, activity[1] if activity else None)
        if party.is_supplier or (last or date.min) >= _years_before(today, limits.contact):
            return None
        # wer je etwas gekauft hat, ist kein bloßer Kontakt
        if any(d.item.retention in ("document", "letter") for d in plan.decisions):
            return None
    return Suggestion(kind, party, last, plan.sections, plan)


async def suggest(
    session: AsyncSession,
    settings: Settings,
    *,
    keep_offers: bool = True,
    today: date | None = None,
) -> list[Suggestion]:
    today = today or date.today()
    limits = await service.years_of(session, settings)
    activity = await _activity(session)
    contact_limit = _years_before(today, limits.contact)
    document_limit = date(today.year - max(limits.document, limits.letter), 1, 1)
    wanted: list[tuple[Kind, Party]] = []
    for party in await session.scalars(select(Party).order_by(Party.display_name)):
        first, last = activity.get(party.id, (date.max, None))
        if party.locked_at is not None:
            if party.locked_until is None or party.locked_until < today:
                wanted.append(("locked", party))
            continue
        if not party.is_supplier and (_last_contact(party, last) or date.min) < contact_limit:
            wanted.append(("contact", party))
        if first < document_limit:
            wanted.append(("documents", party))
    found: list[Suggestion] = []
    for kind, party in wanted:
        # ganz löschen geht vor
        if kind == "documents" and found and found[-1].party.id == party.id:
            continue
        s = await _check(
            session,
            settings,
            party,
            kind,
            keep_offers=keep_offers,
            today=today,
            activity=activity.get(party.id),
        )
        if s is not None:
            found.append(s)
    order: Sequence[Kind] = ("locked", "contact", "documents")
    return sorted(found, key=lambda s: order.index(s.kind))


async def run(
    session: AsyncSession,
    settings: Settings,
    party: Party,
    kind: Kind,
    fingerprint: str,
    *,
    keep_offers: bool,
    user_id: uuid.UUID | None,
) -> None:
    """Einen freigegebenen Vorschlag ausführen (ohne Commit), wenn er noch genauso gilt."""
    activity = (await _activity(session)).get(party.id) if kind == "contact" else None
    s = await _check(
        session,
        settings,
        party,
        kind,
        keep_offers=keep_offers,
        today=date.today(),
        activity=activity,
    )
    if s is None or s.fingerprint != fingerprint:
        raise Conflict("Inzwischen hat sich etwas geändert. Bitte die Liste neu laden.")
    if kind == "documents":
        await service.erase_documents(session, party, s.sections, user_id=user_id)
    else:
        await service.erase(session, s.plan, user_id=user_id)
