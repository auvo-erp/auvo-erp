"""Rechtstexte und Widerrufe von Verbrauchern (seit 0.86).

Widerrufsfunktion nach § 356a BGB: Der Kunde nennt Namen, Vertrag und E-Mail-Adresse, bestätigt und
bekommt sofort eine Eingangsbestätigung mit Datum und Uhrzeit. Das Portal prüft nicht, ob ein
Widerrufsrecht besteht. Es meldet den Widerruf dem Betrieb, der entscheidet.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from zoneinfo import ZoneInfo

from auvo_erp import core_api
from sqlalchemy import delete, func, select

from . import links
from .models import PortalDocument, PortalWithdrawal
from .public import KINDS, PortalContract, PortalFile, PortalHandler
from .settings import PortalSettings

KIND = "portal.withdrawal"
PER_ADDRESS = 3  # Bestätigungen an dieselbe Adresse je Tag
PER_DAY = 100
RETENTION_YEARS = 6  # wie Handelsbriefe
TZ = ZoneInfo("Europe/Berlin")


@dataclass(frozen=True)
class Found:
    """Vorgang, zu dem der Widerruf gehört."""

    kind: str
    target_id: uuid.UUID
    handler: PortalHandler


# ---------- Rechtstexte ----------


async def documents(session) -> list[PortalDocument]:
    """Aktuelle Rechtstexte."""
    return list(
        await session.scalars(
            select(PortalDocument)
            .where(PortalDocument.replaced_at.is_(None))
            .order_by(PortalDocument.kind)
        )
    )


async def read_document(
    session, settings, document_id: uuid.UUID, kinds: Sequence[str]
) -> tuple[PortalFile, bytes] | None:
    doc = next((d for d in await documents(session) if d.id == document_id), None)
    if doc is None or doc.kind not in kinds:
        return None
    _, data = await core_api.read_file(session, settings, doc.file_id)
    return PortalFile(doc.id, doc.filename, doc.content_type, doc.size), data


# ---------- Eingang ----------


async def too_many(session, email: str) -> bool:
    since = PortalWithdrawal.received_at > links.now() - timedelta(days=1)
    total = select(func.count()).select_from(PortalWithdrawal).where(since)
    mine = total.where(func.lower(PortalWithdrawal.email) == email.lower())
    return (await session.scalar(mine) or 0) >= PER_ADDRESS or (
        await session.scalar(total) or 0
    ) >= PER_DAY


async def _find(session, reference: str) -> Found | None:
    """Vertrag nach der eingegebenen Nummer, über die Module, die danach suchen können."""
    for kind, handler in KINDS.items():
        find = getattr(handler, "find", None)
        if find is None or not await core_api.module_active(session, kind.split(".")[0]):
            continue
        target_id = await find(session, reference)
        if target_id is not None:
            return Found(kind, target_id, handler)
    return None


async def _contract(session, found: Found | None) -> PortalContract | None:
    item = await found.handler.load(session, found.target_id) if found else None
    return item.contract if item else None


async def receive(
    session, settings, *, name: str, contract: str, scope: str | None, email: str, found
) -> tuple[PortalWithdrawal, bool]:
    """Widerruf speichern, bestätigen und melden (mit Commit). Rückgabe: ob die Bestätigung per
    Mail hinausgeht."""
    found = found or await _find(session, contract)
    known = await _contract(session, found)
    party_id = known.party_id if known else None
    if party_id is None:
        matches = {m.party.id for m in await core_api.party_by_email(session, email)}
        party_id = matches.pop() if len(matches) == 1 else None
    row = PortalWithdrawal(
        name=name,
        contract=contract,
        scope=scope,
        email=email,
        received_at=links.now(),
        kind=found.kind if found and known else None,
        target_id=found.target_id if found and known else None,
        path=known.path if known else None,
        party_id=party_id,
    )
    session.add(row)
    await session.flush()
    core_api.record_event(
        session,
        action="portal.withdrawal.received",
        summary=f"Widerruf von {name}: {contract}",
        entity_type=KIND,
        entity_id=row.id,
    )
    await session.commit()  # der Widerruf zählt, auch wenn eine Mail scheitert
    mailed = await _mail(session, settings, row, known)
    return row, mailed


async def _mail(session, settings, row: PortalWithdrawal, known: PortalContract | None) -> bool:
    conf = await core_api.module_settings(session, settings, PortalSettings)
    company = await core_api.company(session)
    at = row.received_at.astimezone(TZ).strftime("%d.%m.%Y um %H:%M:%S Uhr")
    facts = [
        f"Name: {row.name}",
        f"Vertrag: {row.contract}",
        f"Umfang: {row.scope or 'gesamter Vertrag'}",
        f"E-Mail-Adresse: {row.email}",
        f"Eingegangen: {at}",
    ]
    report_to = [
        a
        for a in {conf.notify_email or (company and company.email), known and known.notify_email}
        if a
    ]
    try:
        await core_api.enqueue_mail(
            session,
            purpose="offer",
            to=[row.email],
            subject="Eingangsbestätigung für Ihren Widerruf",
            body="\n".join(
                [
                    "Guten Tag,",
                    "",
                    "Ihr Widerruf ist bei uns eingegangen:",
                    "",
                    *facts,
                    "",
                    "Wir prüfen ihn und melden uns bei Ihnen.",
                    "",
                    company.name if company else "",
                ]
            ),
            party_id=row.party_id,
        )
        if report_to:
            await core_api.enqueue_mail(
                session,
                purpose="offer",
                kind="internal",
                to=report_to,
                subject=f"Widerruf eingegangen: {row.contract}",
                body="\n".join(
                    [
                        "Ein Kunde hat im Kundenportal einen Vertrag widerrufen.",
                        "",
                        *facts,
                        "",
                        f"Zuordnung: {known.reference if known else 'nicht erkannt, bitte prüfen'}",
                        f"{settings.public_url.rstrip('/')}/portal",
                    ]
                ),
            )
    except core_api.MailNotConfigured:
        await session.rollback()
        await session.refresh(row)
        return False
    await session.commit()
    await session.refresh(row)
    return True


# ---------- Bearbeiten, Offene Enden, Fristen ----------


def _open():
    return PortalWithdrawal.handled_at.is_(None)


async def count_open(session) -> int:
    return await session.scalar(select(func.count()).select_from(PortalWithdrawal).where(_open()))


async def unhandled(session, scope: core_api.OpenEndScope):
    day = func.date(PortalWithdrawal.received_at)
    stmt = scope.filter(select(PortalWithdrawal).where(_open()), PortalWithdrawal.id, day)
    rows, total = await core_api.search_page(
        session, stmt.order_by(PortalWithdrawal.received_at, PortalWithdrawal.id), scope.limit
    )
    return [
        core_api.FlowDoc(
            kind=KIND,
            id=w.id,
            label="Widerruf",
            path="/portal",
            number=w.contract,
            subtitle=w.name,
            day=w.received_at.astimezone(TZ).date(),
            status="Offen",
            tone="warn",
            state="open",
        )
        for w in rows
    ], total


async def purge(session, _settings) -> int:
    edge = core_api.retention_cutoff(RETENTION_YEARS)
    ids = await session.scalars(
        delete(PortalWithdrawal)
        .where(func.date(PortalWithdrawal.received_at) < edge, ~_open())
        .returning(PortalWithdrawal.id)
    )
    return len(ids.all())


async def collect(session, party_id: uuid.UUID) -> list[core_api.PrivacyItem]:
    rows = await session.scalars(
        select(PortalWithdrawal)
        .where(PortalWithdrawal.party_id == party_id)
        .order_by(PortalWithdrawal.received_at)
    )
    return [
        core_api.PrivacyItem(
            w.id,
            f"Widerruf {w.contract}",
            w.received_at.astimezone(TZ).date(),
            "letter",
            fields={"Name": w.name, "Umfang": w.scope, "E-Mail": w.email, "Notiz": w.note},
            entity_type=KIND,
            blocker=None if w.handled_at else "Widerruf noch nicht bearbeitet",
        )
        for w in rows
    ]


async def erase(session, _party_id, items: Sequence[core_api.PrivacyItem]) -> None:
    await session.execute(
        delete(PortalWithdrawal).where(PortalWithdrawal.id.in_([i.id for i in items]))
    )
