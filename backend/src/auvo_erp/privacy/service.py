"""Auskunft zusammenstellen, Löschung planen und ausführen.

Löschen heißt: Was keiner Aufbewahrungspflicht unterliegt, verschwindet, auch aus dem Audit-Log.
Bleibt nichts übrig, geht der Kunde ganz; sonst wird er gesperrt, bis die letzte Frist endet
(Art. 17 Abs. 3 Buchst. b DSGVO, § 35 Abs. 3 BDSG).
"""

import calendar
import hashlib
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from typing import Literal

from sqlalchemy import bindparam, func, select, update
from sqlalchemy import text as sql
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.types import Text

from ..audit.models import AuditEntry
from ..audit.service import record
from ..config import Settings
from ..parties.models import Contact, Party
from .core_sources import load_party
from .models import PrivacyErasure, PrivacyRequest, PrivacySettings
from .sources import HOLDS, PrivacyItem, PrivacySource, ordered

# Bei einer Sperre geleert; Name, Anschrift und Steuernummern gehören zu den Belegen
REDUCED: dict[str, object] = {
    "email": None,
    "phone": None,
    "website": None,
    "invoice_email": None,
    "notes": None,
    "tags": [],
    "custom": {},
}

DEFAULT_RECIPIENTS = (
    "Finanzamt, Bundeszentralamt für Steuern (Prüfung der USt-IdNr.), Banken bei Zahlungen, "
    "Versanddienstleister bei Lieferungen sowie technische Dienstleister für Server, E-Mail und "
    "Shop."
)
DEFAULT_AUTHORITY = (
    "die Datenschutz-Aufsichtsbehörde des Bundeslandes, in dem wir unseren Sitz haben"
)
DEFAULT_PLACES = (
    "Netzlaufwerk (Kundendateien, Fotos)",
    "Postfach beim Mailanbieter",
    "Kundenkonto im Shop",
    "Adressbuch im Telefon",
)


class Conflict(Exception):
    """Löschung zurzeit nicht möglich; der Text ist für die Oberfläche."""


@dataclass(frozen=True)
class Years:
    document: int = 8
    letter: int = 6
    contact: int = 3


LINKED = "Hängt mit Belegen zusammen, die noch bleiben müssen"

Section = tuple[PrivacySource, list[PrivacyItem]]


def one_month_after(day: date) -> date:
    """Frist für die Antwort (Art. 12 Abs. 3 DSGVO): ein Monat ab Eingang. Gibt es den Tag im
    nächsten Monat nicht, endet sie mit dessen letztem Tag (§ 188 Abs. 3 BGB)."""
    year, month = (day.year + 1, 1) if day.month == 12 else (day.year, day.month + 1)
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


async def settings_of(session: AsyncSession) -> tuple[PrivacySettings, bool]:
    """Angaben des Mandanten und ob sie schon einmal gespeichert wurden."""
    row = await session.scalar(select(PrivacySettings))
    if row is not None:
        return row, True
    return PrivacySettings(
        recipients=DEFAULT_RECIPIENTS,
        authority=DEFAULT_AUTHORITY,
        places=list(DEFAULT_PLACES),
        document_years=8,
        letter_years=6,
        contact_years=3,
    ), False


async def letter_years(session: AsyncSession, minimum: int) -> int:
    """Frist für Mails und Briefe im Mandanten der Sitzung, für das tägliche Aufräumen."""
    conf, _ = await settings_of(session)
    return max(conf.letter_years, minimum)


async def years_of(session: AsyncSession, settings: Settings) -> Years:
    """Fristen des Mandanten; die Servereinstellung kann sie nur verlängern."""
    conf, _ = await settings_of(session)
    return Years(
        max(conf.document_years, settings.document_years),
        max(conf.letter_years, settings.letter_years),
        conf.contact_years,
    )


async def collect(session: AsyncSession, party_id: uuid.UUID) -> list[Section]:
    """Alles, was zu einem Kunden gespeichert ist, je Quelle."""
    sections = [(s, list(await s.collect(session, party_id))) for s in ordered()]
    everything = [i for _, items in sections for i in items]
    for hold in HOLDS.values():
        for item_id, (day, reason) in (await hold(session, everything)).items():
            for _, items in sections:
                for n, i in enumerate(items):
                    if i.id == item_id and day > (i.counts_from or i.day or date.min):
                        items[n] = replace(i, counts_from=day, hold=reason)
    return sections


# ---------- Planen ----------


@dataclass(frozen=True)
class Decision:
    item: PrivacyItem
    keep: bool
    until: date | None = None  # Ende der Aufbewahrungsfrist
    reason: str = ""


@dataclass
class Plan:
    party: Party
    sections: list[tuple[PrivacySource, list[Decision]]] = field(default_factory=list)
    keep_offers: bool = True
    has_offers: bool = False

    @property
    def decisions(self) -> list[Decision]:
        return [d for _, ds in self.sections for d in ds]

    @property
    def result(self) -> Literal["delete", "lock"]:
        return "lock" if any(d.until and d.keep for d in self.decisions) else "delete"

    @property
    def locked_until(self) -> date | None:
        return max((d.until for d in self.decisions if d.keep and d.until), default=None)

    @property
    def blockers(self) -> list[str]:
        return [f"{d.item.title}: {d.item.blocker}" for d in self.decisions if d.item.blocker]

    @property
    def fingerprint(self) -> str:
        """Ändert sich, sobald etwas dazukommt oder anders entschieden wird."""
        parts = [f"{s.key}:{d.item.id}:{d.keep}:{d.until}" for s, ds in self.sections for d in ds]
        return hashlib.sha256("\n".join(sorted(parts)).encode()).hexdigest()[:32]


def _until(item: PrivacyItem, years: int, today: date) -> date:
    """Die Frist beginnt mit dem Ende des Kalenderjahres (§ 147 Abs. 4 AO, § 257 Abs. 5 HGB)."""
    return date((item.counts_from or item.day or today).year + years, 12, 31)


def decide(
    sections: Sequence[Section], limits: Years, *, keep_offers: bool, today: date
) -> list[tuple[PrivacySource, list[Decision]]]:
    years = {
        "document": limits.document,
        "letter": limits.letter,
        "offer": limits.letter,
        "correspondence": limits.letter,
    }
    reasons = {
        "document": f"Buchungsbeleg, {limits.document} Jahre",
        "letter": f"Geschäftsbrief, {limits.letter} Jahre",
        "offer": f"Angebot ohne Auftrag, {limits.letter} Jahre",
        "correspondence": f"Geschäftsbrief, {limits.letter} Jahre",
    }

    def fixed_duty(i: PrivacyItem) -> bool:
        if i.retention == "offer" and not keep_offers:
            return False
        return i.retention in ("document", "letter", "offer") and (
            _until(i, years[i.retention], today) >= today
        )

    business = any(fixed_duty(i) for _, items in sections for i in items)

    def one(i: PrivacyItem) -> Decision:
        if i.retention == "none":
            return Decision(i, False)
        if i.retention == "attached":
            return Decision(i, business, reason="gehört zu den Belegen" if business else "")
        until = _until(i, years[i.retention], today)
        if i.retention == "correspondence":
            keep = business and until >= today
        else:
            keep = fixed_duty(i)
        if not keep:
            return Decision(i, False)
        reason = reasons[i.retention] + (f", {i.hold}" if i.hold else "")
        return Decision(i, True, until, reason)

    return [(s, [one(i) for i in items]) for s, items in sections]


async def plan(
    session: AsyncSession,
    settings: Settings,
    party: Party,
    *,
    keep_offers: bool = True,
    today: date | None = None,
) -> Plan:
    sections = await collect(session, party.id)
    limits = await years_of(session, settings)
    return Plan(
        party,
        decide(sections, limits, keep_offers=keep_offers, today=today or date.today()),
        keep_offers,
        any(i.retention == "offer" for _, items in sections for i in items),
    )


# ---------- Audit-Log ----------


async def _redact(
    session: AsyncSession,
    erasure: PrivacyErasure,
    entries: Sequence[uuid.UUID],
    fields: Sequence[str] | None = None,
) -> None:
    """Werte aus Protokolleinträgen entfernen (Migration 0031); ohne `fields` ganz."""
    if not entries:
        return
    await session.execute(
        sql("SELECT auvo_audit_redact(:erasure, :ids, :fields)").bindparams(
            bindparam("erasure", erasure.id, UUID(as_uuid=True)),
            bindparam("ids", list(entries), ARRAY(UUID(as_uuid=True))),
            bindparam("fields", list(fields) if fields is not None else None, ARRAY(Text)),
        )
    )


async def _entries(session: AsyncSession, entity_type: str, ids: Sequence[uuid.UUID]) -> list:
    return list(
        await session.scalars(
            select(AuditEntry.id).where(
                AuditEntry.entity_type == entity_type,
                AuditEntry.entity_id.in_([str(i) for i in ids]),
            )
        )
    )


async def _redact_items(
    session: AsyncSession, erasure: PrivacyErasure, items: Sequence[PrivacyItem]
) -> None:
    by_type: dict[str, list[uuid.UUID]] = {}
    for i in items:
        if i.entity_type:
            by_type.setdefault(i.entity_type, []).append(i.id)
    for entity_type, ids in by_type.items():
        await _redact(session, erasure, await _entries(session, entity_type, ids))


# ---------- Kunde löschen oder sperren ----------


async def erase(session: AsyncSession, p: Plan, *, user_id: uuid.UUID | None) -> PrivacyErasure:
    """Plan ausführen (ohne Commit). `Conflict`, wenn noch etwas offen ist."""
    if p.blockers:
        raise Conflict("Erst abschließen: " + "; ".join(p.blockers))
    party, locking = p.party, p.result == "lock"
    party_id, number = party.id, party.number
    conf, _ = await settings_of(session)
    erasure = PrivacyErasure(
        kind="locked" if locking else "deleted",
        party_id=party_id,
        party_number=number,
        dolibarr_id=party.dolibarr_id,
        counts={s.label: n for s, ds in p.sections if (n := sum(1 for d in ds if not d.keep))},
        places={place: False for place in conf.places},
        created_by=user_id,
    )
    # Die automatischen Einträge würden die gelöschten Namen gleich wieder festhalten
    session.info["audit_off"] = True
    try:
        session.add(erasure)
        await session.flush()
        gone: list[PrivacyItem] = []
        letters_kept = False
        for source, decisions in p.sections:
            items = [d.item for d in decisions if not d.keep]
            letters_kept |= any(d.keep and d.item.retention == "correspondence" for d in decisions)
            if items and source.erase is not None:
                await source.erase(session, party_id, items)
                await session.flush()
            gone += items
            if source.detach is not None:
                await source.detach(session, party_id)
                await session.flush()
        await _redact_items(session, erasure, gone)
        if locking:
            await _lock(session, erasure, p, letters_kept)
        else:
            await _delete(session, erasure, party_id)
    finally:
        session.info["audit_off"] = False
    until = f" bis {p.locked_until:%d.%m.%Y}" if locking and p.locked_until else ""
    _log(
        session,
        "privacy.locked" if locking else "privacy.deleted",
        f"Kunde {number} {'gesperrt' + until if locking else 'gelöscht'} (Datenschutz)",
        party_id if locking else None,
    )
    return erasure


async def erase_documents(
    session: AsyncSession,
    party: Party,
    sections: Sequence[tuple[PrivacySource, list[Decision]]],
    *,
    user_id: uuid.UUID | None,
) -> PrivacyErasure:
    """Belege mit abgelaufener Frist löschen, der Kunde bleibt (seit 0.71, ohne Commit)."""
    items = [d.item for _, ds in sections for d in ds]
    erasure = PrivacyErasure(
        kind="documents",
        party_id=party.id,
        party_number=party.number,
        counts={s.label: len(ds) for s, ds in sections if ds},
        places={},
        created_by=user_id,
    )
    session.info["audit_off"] = True
    try:
        session.add(erasure)
        await session.flush()
        for source, decisions in sections:
            if decisions and source.erase is not None:
                await source.erase(session, party.id, [d.item for d in decisions])
                await session.flush()
        await _redact_items(session, erasure, items)
    finally:
        session.info["audit_off"] = False
    what = "1 alter Beleg" if len(items) == 1 else f"{len(items)} alte Belege"
    _log(
        session,
        "privacy.documents",
        f"{what} von Kunde {party.number} nach Ablauf der Frist gelöscht",
        party.id,
    )
    return erasure


def _log(session: AsyncSession, action: str, summary: str, party_id: uuid.UUID | None) -> None:
    record(
        session,
        tenant_id=session.info.get("audit_tenant") or session.info.get("tenant_id"),
        category="data",
        action=action,
        summary=summary,
        entity_type="party" if party_id else "privacy",
        entity_id=party_id,
    )


async def _delete(session: AsyncSession, erasure: PrivacyErasure, party_id: uuid.UUID) -> None:
    from ..core_api import delete_unused_party

    await session.execute(
        update(PrivacyRequest)
        .where(PrivacyRequest.party_id == party_id)
        .values(party_id=None, requester=None, note=None)
    )
    entries = await _entries(session, "party", [party_id])
    session.expire_all()
    await session.refresh(erasure)
    # prüft alle Fremdschlüssel: Daten eines Moduls, das gerade nicht installiert ist, fallen auf
    if reasons := await delete_unused_party(session, party_id):
        raise Conflict("Es gibt noch Daten, die kein Modul gemeldet hat: " + ", ".join(reasons))
    await _redact(session, erasure, entries)


async def _lock(
    session: AsyncSession, erasure: PrivacyErasure, p: Plan, letters_kept: bool
) -> None:
    party = await load_party(session, p.party.id)
    assert party is not None
    for name, value in REDUCED.items():
        setattr(party, name, value)
    party.contacts.clear()
    party.bank_accounts.clear()
    now = datetime.now(UTC)
    party.archived_at = party.archived_at or now
    party.locked_at = now
    party.locked_until = p.locked_until
    await session.flush()

    rows = (
        await session.execute(
            select(AuditEntry.id, AuditEntry.action).where(
                AuditEntry.entity_type == "party", AuditEntry.entity_id == str(party.id)
            )
        )
    ).all()
    removed = ["contact.", "bank_account."]
    if not letters_kept:
        removed += ["party.mail_sent", "party.letter_created"]
    full = [i for i, action in rows if action.startswith(tuple(removed))]
    await _redact(session, erasure, full)
    rest = [i for i, _ in rows if i not in set(full)]
    await _redact(session, erasure, rest, list(REDUCED))


async def unlock(session: AsyncSession, party: Party) -> None:
    """Sperre aufheben, z. B. wenn der Kunde wieder bestellt. Entferntes kommt nicht zurück."""
    if party.locked_at is None:
        raise Conflict("Der Kunde ist nicht gesperrt")
    session.info["audit_off"] = True
    try:
        party.locked_at = None
        party.locked_until = None
        party.archived_at = None
        await session.flush()
    finally:
        session.info["audit_off"] = False
    _log(session, "privacy.unlocked", f"Sperre von Kunde {party.number} aufgehoben", party.id)


# ---------- Einzelner Ansprechpartner ----------


def _contact_label(first: str | None, last: str | None) -> str:
    return " ".join(x for x in (first, last) if x)


async def _contact_entries(session: AsyncSession, contact: Contact) -> list[uuid.UUID]:
    """Einträge zu diesem Ansprechpartner. Sie hängen am Kunden, erkennbar nur am Namen; frühere
    Namen ergeben sich rückwärts aus den Änderungen. Bei zwei Personen mit genau gleichem Namen
    in einer Firma trifft es beide."""
    first, last = contact.first_name, contact.last_name
    rows = await session.scalars(
        select(AuditEntry)
        .where(
            AuditEntry.entity_type == "party",
            AuditEntry.entity_id == str(contact.party_id),
            AuditEntry.action.startswith("contact."),
        )
        .order_by(AuditEntry.occurred_at.desc())
    )
    found = []
    for e in rows:
        if f"„{_contact_label(first, last)}“" not in e.summary:
            continue
        found.append(e.id)
        if e.action == "contact.updated" and e.changes:
            first = e.changes["first_name"][0] if "first_name" in e.changes else first
            last = e.changes["last_name"][0] if "last_name" in e.changes else last
    return found


async def erase_contact(
    session: AsyncSession, party: Party, contact: Contact, *, user_id: uuid.UUID | None
) -> PrivacyErasure:
    """Ansprechpartner samt Protokollwerten löschen (ohne Commit). Belege und Schriftwechsel
    gehören zur Firma und bleiben für deren Fristen."""
    conf, _ = await settings_of(session)
    erasure = PrivacyErasure(
        kind="contact",
        party_id=party.id,
        contact_id=contact.id,
        party_number=party.number,
        counts={"Ansprechpartner": 1},
        places={place: False for place in conf.places},
        created_by=user_id,
    )
    entries = await _contact_entries(session, contact)
    was_primary = contact.is_primary
    session.info["audit_off"] = True
    try:
        session.add(erasure)
        await session.flush()
        await session.delete(contact)
        await session.flush()
        if was_primary:
            following = await session.scalar(
                select(Contact)
                .where(Contact.party_id == party.id)
                .order_by(Contact.last_name)
                .limit(1)
            )
            if following is not None:
                following.is_primary = True
                await session.flush()
        await _redact(session, erasure, entries)
    finally:
        session.info["audit_off"] = False
    _log(
        session,
        "privacy.contact_deleted",
        f"Ein Ansprechpartner von Kunde {party.number} gelöscht (Datenschutz)",
        party.id,
    )
    return erasure


async def due_count(session: AsyncSession) -> int:
    """Offene Anfragen für die Zahl im Menü."""
    return (
        await session.scalar(
            select(func.count()).select_from(PrivacyRequest).where(PrivacyRequest.done_on.is_(None))
        )
    ) or 0


def log_access(session: AsyncSession, party: Party) -> None:
    _log(session, "privacy.access", f"Auskunft zu Kunde {party.number} erstellt", party.id)
