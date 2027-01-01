"""Gesperrte Kunden (Einschränkung der Verarbeitung, Art. 18 DSGVO, § 35 Abs. 3 BDSG).

Gesperrt wird, wer gelöscht werden soll, aber noch Belege mit Aufbewahrungspflicht hat. Zwei
Schichten: `guard_party_routes` vor allen Routen der Kundenakte und eine Prüfung beim Speichern,
die in jedem Modul verhindert, dass etwas Neues zu einem gesperrten Kunden entsteht.
"""

import uuid

from fastapi import HTTPException, Request, status
from sqlalchemy import event, inspect, select
from sqlalchemy.orm import Session as SyncSession

from ..access.registry import has_permission
from ..auth.deps import Auth
from ..deps import Session
from ..parties.models import Party

VIEW = "privacy.locked"
MESSAGE = "Der Kunde ist gesperrt (Datenschutz)"


class PartyLocked(Exception):
    """Es sollte etwas zu einem gesperrten Kunden gespeichert werden."""

    def __init__(self) -> None:
        super().__init__(MESSAGE + ": keine neuen Vorgänge möglich")


async def guard_party_routes(request: Request, session: Session, auth: Auth) -> None:
    raw = request.path_params.get("party_id")
    if raw is None:
        return
    try:
        party_id = uuid.UUID(str(raw))
    except ValueError:
        return  # die Route meldet die ungültige ID selbst
    locked = await session.scalar(select(Party.locked_at).where(Party.id == party_id))
    if locked is None:
        return
    if not has_permission(auth.permissions, VIEW):
        raise HTTPException(status.HTTP_403_FORBIDDEN, MESSAGE)
    if request.method not in ("GET", "HEAD"):
        raise HTTPException(status.HTTP_409_CONFLICT, MESSAGE + " und lässt sich nicht ändern")


def visible_name(session, party_id_number: str, name: str, locked: bool) -> str:
    """Name für die Oberfläche: bei gesperrten Kunden nur mit eigenem Recht. Ohne angemeldeten
    Benutzer (Worker, Kommandozeile) immer der echte Name."""
    permissions = session.info.get("permissions")
    if not locked or permissions is None or has_permission(permissions, VIEW):
        return name
    return f"Gesperrt ({party_id_number})"


@event.listens_for(SyncSession, "before_flush")
def _no_new_data_for_locked(session: SyncSession, _context, _instances) -> None:
    ids = set()
    for obj in session.new:
        if not getattr(obj, "allow_locked_party", False):
            ids.add(getattr(obj, "party_id", None))
    for obj in session.dirty:
        attrs = inspect(obj).attrs
        if "party_id" in attrs and not getattr(obj, "allow_locked_party", False):
            ids.update(attrs["party_id"].history.added or ())
    ids.discard(None)
    if not ids:
        return
    locked = session.scalar(
        select(Party.id).where(Party.id.in_(ids), Party.locked_at.is_not(None)).limit(1)
    )
    if locked is not None:
        raise PartyLocked()
