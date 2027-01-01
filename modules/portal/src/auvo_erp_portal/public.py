"""Schnittstelle für Module, die Vorgänge ins Kundenportal stellen.

In `register()` meldet ein Modul je Art von Vorgang einen `PortalHandler` an
(`register_kind("auftraege.approval", handler)`). `create_link` liefert die Adresse für die Mail
an den Kunden; sie öffnet genau diesen einen Vorgang. Der Handler prüft bei jeder Antwort selbst,
ob sie noch möglich ist: Zwischen Anzeigen und Antworten kann sich alles geändert haben.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Literal, Protocol

from auvo_erp import core_api
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from . import links
from .models import PortalDocument, PortalLink
from .settings import PortalSettings

__all__ = [
    "LegalDocument",
    "PortalAction",
    "PortalContract",
    "PortalEntry",
    "PortalFile",
    "PortalHandler",
    "PortalItem",
    "PortalLine",
    "PortalResult",
    "PortalShipping",
    "available",
    "consumer_gaps",
    "create_link",
    "delete_links",
    "legal_documents",
    "opened_at",
    "register_kind",
    "revoke_links",
]

# Was das Portal im Browser anzeigt; alles andere könnte dort Skripte ausführen
SHOWABLE = ("application/pdf", "image/png", "image/jpeg")


DOCUMENT_LABEL = {
    "terms": "AGB",
    "withdrawal": "Widerrufsbelehrung",
    "warranty": "Mitteilung zur Gewährleistung",
}


@dataclass(frozen=True)
class PortalFile:
    id: uuid.UUID
    filename: str
    content_type: str  # eine aus SHOWABLE
    size: int


@dataclass(frozen=True)
class PortalAction:
    """Knopf für den Kunden. Er öffnet ein kleines Formular mit Namen und Bemerkung."""

    key: str
    label: str  # steht auf dem Knopf, der absendet
    primary: bool = False
    comment: Literal["optional", "required"] = "optional"
    open_label: str | None = None  # Knopf zum Formular, falls er anders heißen soll
    # Übersicht mit Positionen und Preis direkt über dem Knopf wiederholen
    summary: bool = False
    # muss der Kunde ankreuzen: Schlüssel und Text
    checks: Sequence[tuple[str, str]] = field(default_factory=tuple)


@dataclass(frozen=True)
class PortalLine:
    """Position, fertig formatiert."""

    title: str
    text: str | None = None
    quantity: str = ""
    total: str = ""
    note: str | None = None


@dataclass(frozen=True)
class PortalShipping:
    """Sendung zu einem Auftrag (seit 0.89), `url` zur Verfolgung beim Paketdienst (https)."""

    text: str  # z. B. „Verschickt am 04.01.2027 · DHL“
    number: str | None = None
    url: str | None = None


@dataclass(frozen=True)
class PortalContract:
    """Online geschlossener Vertrag mit einem Verbraucher: Der Kunde kann ihn widerrufen."""

    reference: str  # z. B. „Angebot A202600012“
    path: str  # Seite im ERP
    party_id: uuid.UUID
    notify_email: str | None = None


# Reihenfolge der Abschnitte in der Übersicht (seit 0.87)
OVERVIEW_GROUPS = ("Freigaben", "Angebote", "Aufträge", "Rechnungen")
OVERVIEW_LIMIT = 200  # je Art, neueste zuerst


@dataclass(frozen=True)
class PortalEntry:
    """Zeile in der Übersicht eines angemeldeten Kunden (seit 0.87), fertig formatiert."""

    id: uuid.UUID
    party_id: uuid.UUID
    group: str  # eine aus OVERVIEW_GROUPS
    title: str  # z. B. „Rechnung R202600012“
    text: str | None = None
    day: date | None = None
    amount: str = ""
    status: str = ""
    tone: Literal["neutral", "good", "warn"] = "neutral"
    todo: bool = False  # wartet auf eine Antwort des Kunden


@dataclass(frozen=True)
class LegalDocument:
    id: uuid.UUID
    kind: str  # terms | withdrawal | warranty
    file_id: uuid.UUID
    filename: str
    sha256: str


@dataclass(frozen=True)
class PortalResult:
    """Schon gegebene Antwort."""

    label: str
    good: bool
    name: str
    at: datetime
    comment: str | None = None


@dataclass(frozen=True)
class PortalItem:
    title: str  # z. B. „Freigabe“
    reference: str  # z. B. „Auftrag AT202600012 · Fassung 2“
    message: str | None = None
    files: Sequence[PortalFile] = field(default_factory=tuple)
    actions: Sequence[PortalAction] = field(default_factory=tuple)  # leer: nur ansehen
    result: PortalResult | None = None
    notice: str | None = None  # z. B. „Es gibt eine neuere Fassung“
    # seit 0.86
    lines: Sequence[PortalLine] = field(default_factory=tuple)
    total: str | None = None
    total_note: str | None = None
    hints: Sequence[str] = field(default_factory=tuple)  # wichtige Hinweise vor den Knöpfen
    legal: Sequence[str] = field(default_factory=tuple)  # Rechtstexte: Arten aus LegalDocument
    files_as_list: bool = False  # Dateien nur auflisten, ohne Vorschau (seit 0.87)
    order_info: bool = False  # Text „Zahlung und Lieferung“ zeigen
    contract: PortalContract | None = None
    shipping: Sequence[PortalShipping] = field(default_factory=tuple)  # seit 0.89


class PortalHandler(Protocol):
    async def load(self, session: AsyncSession, target_id: uuid.UUID) -> PortalItem | None: ...

    async def read_file(
        self, session: AsyncSession, settings, target_id: uuid.UUID, file_id: uuid.UUID
    ) -> tuple[PortalFile, bytes] | None: ...

    async def answer(
        self,
        session: AsyncSession,
        settings,
        target_id: uuid.UUID,
        *,
        action: str,
        name: str,
        comment: str | None,
        email: str | None = None,
    ) -> None:
        """Antwort speichern, ohne Commit. ValueError mit Meldung für den Kunden, wenn sie nicht
        mehr möglich ist. email: Adresse eines angemeldeten Kunden, None über einen Link."""

    # Optional (seit 0.87): `async def overview(self, session, party_ids, *, target_id=None) ->
    # list[PortalEntry]` liefert die Zeilen der Übersicht, neueste zuerst, höchstens
    # OVERVIEW_LIMIT. Mit target_id nur diesen Vorgang. Was hier fehlt, kann ein angemeldeter
    # Kunde auch nicht öffnen: nichts melden, was er noch nicht kennen soll (Entwürfe).
    #
    # Optional (seit 0.86): `async def find(self, session, reference: str) -> uuid.UUID | None`
    # sucht einen Vorgang nach seiner Nummer, für Widerrufe ohne Link.


KINDS: dict[str, PortalHandler] = {}


def register_kind(kind: str, handler: PortalHandler) -> None:
    KINDS[kind] = handler


async def available(session: AsyncSession, settings) -> bool:
    """Lässt sich etwas über das Portal verschicken (Modul aktiv, Adresse eingerichtet)?"""
    return bool(settings.portal_url) and await core_api.module_active(session, "portal")


async def legal_documents(session: AsyncSession) -> list[LegalDocument]:
    """Aktuelle Rechtstexte (seit 0.86)."""
    rows = await session.scalars(
        select(PortalDocument)
        .where(PortalDocument.replaced_at.is_(None))
        .order_by(PortalDocument.kind)
    )
    return [LegalDocument(d.id, d.kind, d.file_id, d.filename, d.sha256) for d in rows]


async def consumer_gaps(session: AsyncSession, settings) -> list[str]:
    """Was noch fehlt, damit Privatkunden online bestellen können (seit 0.86); leer: bereit."""
    conf = await core_api.module_settings(session, settings, PortalSettings)
    company = await core_api.company(session)
    stored = {d.kind for d in await legal_documents(session)}
    gaps = [label for kind, label in DOCUMENT_LABEL.items() if kind not in stored]
    if not conf.order_info:
        gaps.append("Text „Zahlung und Lieferung“")
    if not conf.imprint_url:
        gaps.append("Adresse des Impressums")
    if not conf.privacy_url:
        gaps.append("Adresse der Datenschutzerklärung")
    if not (conf.notify_email or (company and company.email)):
        gaps.append("E-Mail-Adresse für Widerrufe")
    if not conf.consumers:
        gaps.append("Freischaltung für Privatkunden in den Einstellungen")
    return gaps


async def create_link(
    session: AsyncSession,
    settings,
    *,
    kind: str,
    target_id: uuid.UUID,
    party_id: uuid.UUID,
    sent_to: str,
) -> str:
    """Neuer Link zu einem Vorgang (ohne Commit), Rückgabe: Adresse für die Mail. Sie lässt sich
    später nicht wieder anzeigen."""
    if not await available(session, settings):
        raise ValueError("Das Kundenportal ist nicht eingerichtet")
    return await links.create(
        session, settings, kind=kind, target_id=target_id, party_id=party_id, sent_to=sent_to
    )


async def revoke_links(session: AsyncSession, kind: str, target_id: uuid.UUID) -> None:
    """Links zu einem Vorgang sperren (ohne Commit)."""
    await session.execute(
        update(PortalLink)
        .where(
            PortalLink.kind == kind,
            PortalLink.target_id == target_id,
            PortalLink.revoked_at.is_(None),
        )
        .values(revoked_at=links.now())
    )


async def delete_links(session: AsyncSession, kind: str, target_ids: Sequence[uuid.UUID]) -> None:
    """Links entfernen, bevor ihre Vorgänge gelöscht werden (ohne Commit)."""
    await session.execute(
        delete(PortalLink).where(PortalLink.kind == kind, PortalLink.target_id.in_(target_ids))
    )


async def opened_at(
    session: AsyncSession, kind: str, target_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, datetime]:
    """Wann der Kunde einen Vorgang zuletzt geöffnet hat."""
    rows = await session.execute(
        select(PortalLink.target_id, PortalLink.last_opened_at).where(
            PortalLink.kind == kind,
            PortalLink.target_id.in_(target_ids),
            PortalLink.last_opened_at.is_not(None),
        )
    )
    found: dict[uuid.UUID, datetime] = {}
    for target_id, at in rows.all():
        found[target_id] = max(at, found.get(target_id, at))
    return found
