"""Bezug einer Aufgabe auf Belege und Mails anderer Module.

Jedes Modul ist optional. Gelesen wird nur über `public` und nur mit dem Leserecht des
Benutzers, damit eine Aufgabe nichts verrät, was er sonst nicht sieht.
"""

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from auvo_erp import core_api
from sqlalchemy.ext.asyncio import AsyncSession

DRAFT = "(Entwurf)"


@dataclass(frozen=True)
class RefInfo:
    label: str
    party_id: uuid.UUID | None


@dataclass(frozen=True)
class RefType:
    module: str
    permission: str
    path: str  # Seite im Frontend, davor `/`, dahinter die ID
    load: Callable[[AsyncSession, uuid.UUID, uuid.UUID], Awaitable[RefInfo | None]]


def _document(noun: str, number: str | None, party_id: uuid.UUID | None) -> RefInfo:
    return RefInfo(f"{noun} {number or DRAFT}", party_id)


async def _quote(session, user_id, ref_id):
    from auvo_erp_angebote.public import get_quote

    x = await get_quote(session, ref_id)
    return _document("Angebot", x.number, x.party_id) if x else None


async def _order(session, user_id, ref_id):
    from auvo_erp_auftraege.public import get_order

    x = await get_order(session, ref_id)
    return _document("Auftrag", x.number, x.party_id) if x else None


async def _invoice(session, user_id, ref_id):
    from auvo_erp_rechnungen.public import get_invoice

    x = await get_invoice(session, ref_id)
    return _document("Rechnung", x.number, x.party_id) if x else None


async def _message(session, user_id, ref_id):
    from auvo_erp_posteingang.public import get_message

    x = await get_message(session, user_id, ref_id)
    return RefInfo(f"Mail: {x.subject or '(ohne Betreff)'}"[:200], x.party_id) if x else None


REF_TYPES: dict[str, RefType] = {
    "angebote.quote": RefType("angebote", "angebote.read", "angebote", _quote),
    "auftraege.order": RefType("auftraege", "auftraege.read", "auftraege", _order),
    "rechnungen.invoice": RefType("rechnungen", "rechnungen.read", "rechnungen", _invoice),
    "posteingang.message": RefType("posteingang", "posteingang.read", "posteingang", _message),
}


async def lookup(session, auth, ref_type: str, ref_id: uuid.UUID) -> RefInfo | None:
    """Bezeichnung und Kunde des Bezugs; None: unbekannt, Modul nicht aktiv oder kein Recht."""
    t = REF_TYPES.get(ref_type)
    if (
        t is None
        or not core_api.has_permission(auth, t.permission)
        or not await core_api.module_active(session, t.module)
    ):
        return None
    return await t.load(session, auth.user_id, ref_id)


def path(ref_type: str | None, ref_id: uuid.UUID | None) -> str | None:
    t = REF_TYPES.get(ref_type or "")
    return f"/{t.path}/{ref_id}" if t else None
