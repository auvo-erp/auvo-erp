"""Übersicht für Kunden (seit 0.87): Freischaltung, Anmeldung mit Einmalcode, Einträge.

Freigeschaltet wird die allgemeine Adresse eines Kunden oder ein Ansprechpartner, nie eine
E-Mail-Adresse für sich. Welche Kunden jemand sieht, ergibt sich bei jeder Anfrage neu aus dem
Kundenstamm: Wird die Adresse geändert, der Ansprechpartner gelöscht oder der Zugang entzogen,
endet der Zugriff sofort, auch bei offener Anmeldung.
"""

import hashlib
import hmac
import logging
import secrets
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta

from auvo_erp import core_api
from sqlalchemy import delete, select

from . import links
from .models import PortalAccess, PortalCode, PortalSession
from .public import KINDS, OVERVIEW_GROUPS, OVERVIEW_LIMIT, PortalEntry, PortalHandler

log = logging.getLogger(__name__)
CODE_MINUTES = 10
MAX_ATTEMPTS = 5
SESSION_HOURS = 12


@dataclass(frozen=True)
class Person:
    """Wer angemeldet ist und welche Kunden er sehen darf (ID → Name)."""

    email: str
    parties: dict[uuid.UUID, str]
    access_ids: tuple[uuid.UUID, ...]


def _same(a: str | None, b: str) -> bool:
    return (a or "").strip().lower() == b.strip().lower()


def address_of(access: PortalAccess, party: core_api.PartyInfo) -> str | None:
    """Heutige Adresse zu einer Freischaltung."""
    if access.contact_id is None:
        return party.email
    return next((c.email for c in party.contacts if c.id == access.contact_id), None)


async def person_for(session, email: str) -> Person | None:
    """Freigeschaltete Kunden zu einer Adresse; None ohne Zugang."""
    parties = {m.party.id: m.party for m in await core_api.party_by_email(session, email)}
    rows = await session.scalars(select(PortalAccess).where(PortalAccess.party_id.in_(parties)))
    found: dict[uuid.UUID, str] = {}
    ids = []
    for row in rows:
        party = parties[row.party_id]
        if not _same(address_of(row, party), email):
            continue
        if await core_api.party_locked(session, party.id):
            continue
        found[party.id] = party.display_name
        ids.append(row.id)
    return Person(email.strip().lower(), found, tuple(ids)) if found else None


async def anyone(session) -> bool:
    """Gibt es überhaupt Zugänge? Sonst zeigt die Startseite keine Anmeldung."""
    return await session.scalar(select(PortalAccess.id).limit(1)) is not None


# ---------- Anmeldung ----------


def _code_hash(request_token: str, code: str) -> str:
    # Mit dem Geheimnis aus dem Browser: aus der Datenbank allein ist der Code nicht zu erraten
    return hashlib.sha256(f"{request_token}:{code}".encode()).hexdigest()


async def send_code(session, request_token: str, email: str) -> None:
    """Code erzeugen und schicken, wenn die Adresse Zugang hat (mit Commit), sonst nichts."""
    if await person_for(session, email) is None:
        return
    code = f"{secrets.randbelow(1_000_000):06d}"
    # Es gilt nur der zuletzt angeforderte Code
    await session.execute(delete(PortalCode).where(PortalCode.email == email.strip().lower()))
    session.add(
        PortalCode(
            request_hash=links.token_hash(request_token),
            email=email.strip().lower(),
            code_hash=_code_hash(request_token, code),
            expires_at=links.now() + timedelta(minutes=CODE_MINUTES),
        )
    )
    company = await core_api.company(session)
    name = company.name if company else ""
    try:
        await core_api.enqueue_mail(
            session,
            purpose="offer",
            kind="internal",  # kein Schriftverkehr, nach kurzer Frist weg
            to=[email.strip()],
            subject=f"{code} ist Ihr Code für das Kundenportal",
            body="\n".join(
                [
                    "Guten Tag,",
                    "",
                    f"Ihr Code für die Anmeldung im Kundenportal: {code}",
                    "",
                    f"Er gilt {CODE_MINUTES} Minuten. Bitte geben Sie ihn nicht weiter.",
                    "Haben Sie keinen Code angefordert, können Sie diese Mail löschen.",
                    "",
                    name,
                ]
            ),
        )
    except core_api.MailNotConfigured:
        await session.rollback()
        log.error("Kundenportal: Kein Mailkonto, Anmeldecode nicht verschickt")
        return
    await session.commit()


async def log_in(session, request_token: str, code: str) -> str | None:
    """Code einlösen (mit Commit). Rückgabe: Token der Anmeldung, None bei falschem Code."""
    row = await session.scalar(
        select(PortalCode)
        .where(PortalCode.request_hash == links.token_hash(request_token))
        .with_for_update()
    )
    if row is None or row.expires_at <= links.now() or row.attempts >= MAX_ATTEMPTS:
        return None
    if not hmac.compare_digest(row.code_hash, _code_hash(request_token, code)):
        row.attempts += 1
        await session.commit()
        return None
    email = row.email
    await session.delete(row)
    person = await person_for(session, email)
    if person is None:
        await session.commit()
        return None
    token = links.new_token(session.info["tenant_id"])
    now = links.now()
    session.add(
        PortalSession(
            token_hash=links.token_hash(token),
            email=person.email,
            expires_at=now + timedelta(hours=SESSION_HOURS),
        )
    )
    for access in await session.scalars(
        select(PortalAccess).where(PortalAccess.id.in_(person.access_ids))
    ):
        access.last_login_at = now
        core_api.record_event(
            session,
            action="portal.account.login",
            summary=f"Kundenportal: {person.email} hat sich angemeldet",
            entity_type="party",
            entity_id=access.party_id,
        )
    await session.commit()
    return token


async def current(session, token: str) -> Person | None:
    row = await session.scalar(
        select(PortalSession).where(PortalSession.token_hash == links.token_hash(token))
    )
    if row is None or row.expires_at <= links.now():
        return None
    return await person_for(session, row.email)


async def log_out(session, token: str) -> None:
    await session.execute(
        delete(PortalSession).where(PortalSession.token_hash == links.token_hash(token))
    )
    await session.commit()


async def purge(session, _settings) -> int:
    """Abgelaufene Codes und Anmeldungen."""
    count = 0
    for model in (PortalCode, PortalSession):
        gone = delete(model).where(model.expires_at < links.now()).returning(model.id)
        count += len((await session.scalars(gone)).all())
    return count


# ---------- Einträge ----------


async def entries(session, person: Person) -> tuple[list[tuple[str, PortalEntry]], bool]:
    """Einträge aller Module mit ihrer Art, dazu, ob ältere fehlen."""
    found: list[tuple[str, PortalEntry]] = []
    more = False
    for kind, handler in KINDS.items():
        overview = getattr(handler, "overview", None)
        if overview is None or not await core_api.module_active(session, kind.split(".")[0]):
            continue
        rows = await overview(session, list(person.parties))
        more = more or len(rows) >= OVERVIEW_LIMIT
        found += [(kind, row) for row in rows]
    order = {name: i for i, name in enumerate(OVERVIEW_GROUPS)}
    found.sort(key=lambda x: order.get(x[1].group, len(order)))  # stabil: Reihenfolge der Module
    return found, more


async def visible(
    session, person: Person, kind: str, target_id: uuid.UUID
) -> tuple[PortalHandler, PortalEntry] | None:
    """Handler, wenn der Vorgang in der Übersicht dieser Person steht: eine Regel für beides."""
    handler = KINDS.get(kind)
    overview = getattr(handler, "overview", None)
    if overview is None or not await core_api.module_active(session, kind.split(".")[0]):
        return None
    rows = await overview(session, list(person.parties), target_id=target_id)
    entry = next((r for r in rows if r.id == target_id and r.party_id in person.parties), None)
    return (handler, entry) if entry else None


# ---------- Auskunft und Löschung ----------


async def collect(session, party_id: uuid.UUID) -> list[core_api.PrivacyItem]:
    party = await core_api.get_party(session, party_id)
    rows = await session.scalars(
        select(PortalAccess)
        .where(PortalAccess.party_id == party_id)
        .order_by(PortalAccess.created_at)
    )
    return [
        core_api.PrivacyItem(
            a.id,
            "Zugang zum Kundenportal",
            a.created_at.astimezone().date(),
            fields={
                "E-Mail": address_of(a, party) if party else None,
                "Zuletzt angemeldet": a.last_login_at,
            },
        )
        for a in rows
    ]


async def erase(session, party_id: uuid.UUID, items: Sequence[core_api.PrivacyItem]) -> None:
    party = await core_api.get_party(session, party_id)
    rows = await session.scalars(
        select(PortalAccess).where(PortalAccess.id.in_([i.id for i in items]))
    )
    for row in rows.all():
        if party is not None and (email := address_of(row, party)):
            await forget_logins(session, email)
        await session.delete(row)


async def forget_logins(session, email: str) -> None:
    """Offene Codes und Anmeldungen einer Adresse beenden (ohne Commit)."""
    addr = email.strip().lower()
    for model in (PortalCode, PortalSession):
        await session.execute(delete(model).where(model.email == addr))
