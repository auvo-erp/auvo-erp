"""REST-API Datenschutz: /api/privacy"""

import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

from ..access.deps import require
from ..auth.deps import Auth
from ..deps import Session
from ..documents.pdf import PdfError
from ..documents.service import DocumentError
from ..mail.models import OutboxMail
from ..parties.models import Contact, Party
from . import cleanup, register, report, service
from .models import PrivacyErasure, PrivacyRequest, PrivacySettings

router = APIRouter(
    prefix="/privacy", tags=["Datenschutz"], dependencies=[require("privacy.manage")]
)

Text200 = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
Kind = Literal["access", "erasure", "rectification", "objection", "other"]


def _not_found(what: str) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, f"{what} nicht gefunden")


def _conflict(text: str) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, text)


async def _party(session, party_id: uuid.UUID) -> Party:
    party = await session.get(Party, party_id)
    if party is None:
        raise _not_found("Kunde")
    return party


# ---------- Anfragen ----------


class RequestIn(BaseModel):
    kind: Kind
    party_id: uuid.UUID | None = None
    requester: Text200 | None = None
    received_on: date
    due_on: date | None = None  # leer = ein Monat nach Eingang
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=5000)] | None = None

    @model_validator(mode="after")
    def _check(self):
        if self.party_id is None and not self.requester:
            raise ValueError("Kunde wählen oder angeben, wer gefragt hat")
        if self.due_on is not None and self.due_on < self.received_on:
            raise ValueError("Die Frist liegt vor dem Eingang")
        return self


class RequestPatch(BaseModel):
    due_on: date | None = None
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=5000)] | None = None
    done: bool | None = None
    result: Text200 | None = None


class RequestOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    kind: Kind
    party_id: uuid.UUID | None
    party_name: str | None = None
    requester: str | None
    received_on: date
    due_on: date
    note: str | None
    done_on: date | None
    result: str | None


async def _requests(session, *where) -> list[RequestOut]:
    rows = await session.execute(
        select(PrivacyRequest, Party.display_name)
        .outerjoin(Party, Party.id == PrivacyRequest.party_id)
        .where(*where)
        .order_by(PrivacyRequest.done_on.desc().nulls_first(), PrivacyRequest.due_on)
        .limit(500)
    )
    return [
        RequestOut.model_validate(r).model_copy(update={"party_name": name})
        for r, name in rows.all()
    ]


async def _request(session, request_id: uuid.UUID) -> PrivacyRequest:
    row = await session.get(PrivacyRequest, request_id)
    if row is None:
        raise _not_found("Anfrage")
    return row


@router.get("/requests", response_model=list[RequestOut])
async def list_requests(session: Session) -> list[RequestOut]:
    return await _requests(session)


@router.post("/requests", response_model=RequestOut, status_code=status.HTTP_201_CREATED)
async def create_request(data: RequestIn, session: Session, auth: Auth) -> RequestOut:
    if data.party_id is not None:
        await _party(session, data.party_id)
    row = PrivacyRequest(
        **data.model_dump(exclude={"due_on"}),
        due_on=data.due_on or service.one_month_after(data.received_on),
        created_by=auth.user_id,
    )
    session.add(row)
    await session.commit()
    return (await _requests(session, PrivacyRequest.id == row.id))[0]


@router.patch("/requests/{request_id}", response_model=RequestOut)
async def update_request(request_id: uuid.UUID, data: RequestPatch, session: Session) -> RequestOut:
    row = await _request(session, request_id)
    changes = data.model_dump(exclude_unset=True)
    if (due := changes.get("due_on")) is not None:
        if due < row.received_on:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "Die Frist liegt vor dem Eingang"
            )
        row.due_on = due
    if "note" in changes:
        row.note = changes["note"] or None
    if "result" in changes:
        row.result = changes["result"] or None
    if (done := changes.get("done")) is not None:
        row.done_on = date.today() if done else None
    await session.commit()
    return (await _requests(session, PrivacyRequest.id == request_id))[0]


@router.delete("/requests/{request_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_request(request_id: uuid.UUID, session: Session) -> Response:
    await session.delete(await _request(session, request_id))
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------- Einstellungen ----------


class SettingsIn(BaseModel):
    recipients: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
    ]
    authority: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
    ]
    places: list[
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    ] = Field(max_length=20)
    document_years: int = Field(8, ge=8, le=30)
    letter_years: int = Field(6, ge=6, le=30)
    contact_years: int = Field(3, ge=1, le=30)
    register_notes: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=5000)] | None
    ) = None


class SettingsOut(SettingsIn):
    saved: bool  # False: noch die Vorschläge, vor der ersten Auskunft prüfen


async def _settings_out(session) -> SettingsOut:
    row, saved = await service.settings_of(session)
    return SettingsOut(
        recipients=row.recipients,
        authority=row.authority,
        places=row.places,
        document_years=row.document_years,
        letter_years=row.letter_years,
        contact_years=row.contact_years,
        register_notes=row.register_notes,
        saved=saved,
    )


@router.get("/settings", response_model=SettingsOut)
async def get_settings(session: Session) -> SettingsOut:
    return await _settings_out(session)


@router.put("/settings", response_model=SettingsOut)
async def put_settings(data: SettingsIn, session: Session) -> SettingsOut:
    row = await session.scalar(select(PrivacySettings))
    # nur, was mitkam: Fristen und Angaben haben eigene Formulare
    values = data.model_dump(exclude_unset=row is not None) | {
        "places": list(dict.fromkeys(data.places))
    }
    if row is None:
        session.add(PrivacySettings(**values))
    else:
        for key, value in values.items():
            setattr(row, key, value)
    await session.commit()
    return await _settings_out(session)


# ---------- Auskunft ----------


class AccessItem(BaseModel):
    key: str  # „quelle:id“, zum Abwählen
    title: str
    day: date | None
    fields: dict[str, str]
    content: str | None
    files: list[str]


class AccessSection(BaseModel):
    label: str
    items: list[AccessItem]


class AccessOut(BaseModel):
    party_id: uuid.UUID
    number: str
    name: str
    locked_until: date | None
    places: list[str]
    settings_saved: bool
    sections: list[AccessSection]


class AccessExport(BaseModel):
    exclude: list[str] = Field(default_factory=list, max_length=20000)


@router.get("/parties/{party_id}/access", response_model=AccessOut)
async def access_preview(party_id: uuid.UUID, session: Session) -> AccessOut:
    """Alles, was zum Kunden gespeichert ist."""
    party = await _party(session, party_id)
    conf, saved = await service.settings_of(session)
    return AccessOut(
        party_id=party.id,
        number=party.number,
        name=party.display_name,
        locked_until=party.locked_until,
        places=conf.places,
        settings_saved=saved,
        sections=[
            AccessSection(
                label=source.label,
                items=[
                    AccessItem(
                        key=f"{source.key}:{i.id}",
                        title=i.title,
                        day=i.day,
                        fields=i.fields,
                        content=i.content,
                        files=[f.filename for f in i.files],
                    )
                    for i in items
                ],
            )
            for source, items in await service.collect(session, party_id)
            if items
        ],
    )


async def _export(
    party_id: uuid.UUID, data: AccessExport, request: Request, session, *, everything: bool
) -> Response:
    party = await _party(session, party_id)
    settings = request.app.state.settings
    conf, _ = await service.settings_of(session)
    sections = report.without(await service.collect(session, party_id), set(data.exclude))
    try:
        content = await report.pdf(session, settings, party, sections, conf)
    except PdfError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    except DocumentError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    if everything:
        content = await report.archive(session, settings, party, sections, content)
    service.log_access(session, party)
    await session.commit()
    suffix, media = ("zip", "application/zip") if everything else ("pdf", "application/pdf")
    return Response(
        content,
        media_type=media,
        headers={
            "Content-Disposition": f'attachment; filename="Auskunft_{party_id}.{suffix}"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/parties/{party_id}/access/pdf")
async def access_pdf(
    party_id: uuid.UUID, data: AccessExport, request: Request, session: Session
) -> Response:
    """Schreiben mit allen Angaben (ohne Dateien und Mailtexte)."""
    return await _export(party_id, data, request, session, everything=False)


@router.post("/parties/{party_id}/access/zip")
async def access_zip(
    party_id: uuid.UUID, data: AccessExport, request: Request, session: Session
) -> Response:
    """Schreiben, maschinenlesbare Datei (JSON) und alle Belege und Anhänge."""
    return await _export(party_id, data, request, session, everything=True)


# ---------- Löschung ----------


class ErasureItem(BaseModel):
    title: str
    day: date | None
    keep: bool
    until: date | None
    reason: str


class ErasureSection(BaseModel):
    label: str
    items: list[ErasureItem]


class ErasurePreview(BaseModel):
    number: str
    name: str
    result: Literal["delete", "lock"]
    locked_until: date | None
    has_offers: bool
    keep_offers: bool
    blockers: list[str]
    places: list[str]
    fingerprint: str
    sections: list[ErasureSection]


class ErasureIn(BaseModel):
    keep_offers: bool = True
    # aus der Vorschau: gelöscht wird nur, was dort stand
    fingerprint: str
    number: str  # Kundennummer zur Bestätigung


class ErasureOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    kind: Literal["deleted", "locked", "contact", "documents"]
    party_id: uuid.UUID
    contact_id: uuid.UUID | None
    party_number: str
    counts: dict[str, int]
    places: dict[str, bool]
    created_at: datetime


@router.get("/parties/{party_id}/erasure", response_model=ErasurePreview)
async def erasure_preview(
    party_id: uuid.UUID, request: Request, session: Session, keep_offers: bool = Query(True)
) -> ErasurePreview:
    """Was gelöscht wird und was wegen einer Aufbewahrungspflicht bleibt. Ändert nichts."""
    party = await _party(session, party_id)
    p = await service.plan(session, request.app.state.settings, party, keep_offers=keep_offers)
    conf, _ = await service.settings_of(session)
    return ErasurePreview(
        number=party.number,
        name=party.display_name,
        result=p.result,
        locked_until=p.locked_until,
        has_offers=p.has_offers,
        keep_offers=keep_offers,
        blockers=p.blockers,
        places=conf.places,
        fingerprint=p.fingerprint,
        sections=[
            ErasureSection(
                label=source.label,
                items=[
                    ErasureItem(
                        title=d.item.title,
                        day=d.item.day,
                        keep=d.keep,
                        until=d.until,
                        reason=d.reason,
                    )
                    for d in decisions
                ],
            )
            for source, decisions in p.sections
            if decisions
        ],
    )


@router.post("/parties/{party_id}/erasure", response_model=ErasureOut)
async def erase_party(
    party_id: uuid.UUID, data: ErasureIn, request: Request, session: Session, auth: Auth
) -> PrivacyErasure:
    # Zeile sperren: Zwei gleichzeitige Löschungen laufen nacheinander
    party = await session.scalar(select(Party).where(Party.id == party_id).with_for_update())
    if party is None:
        raise _not_found("Kunde")
    if data.number.strip() != party.number:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Die Kundennummer stimmt nicht")
    p = await service.plan(session, request.app.state.settings, party, keep_offers=data.keep_offers)
    if p.fingerprint != data.fingerprint:
        raise _conflict("Inzwischen hat sich etwas geändert. Bitte die Vorschau neu laden.")
    try:
        erasure = await service.erase(session, p, user_id=auth.user_id)
    except service.Conflict as exc:
        await session.rollback()
        raise _conflict(str(exc)) from exc
    except IntegrityError as exc:
        await session.rollback()
        raise _conflict(service.LINKED) from exc
    await session.commit()
    await session.refresh(erasure)
    return erasure


@router.post("/parties/{party_id}/unlock", status_code=status.HTTP_204_NO_CONTENT)
async def unlock_party(party_id: uuid.UUID, session: Session) -> Response:
    try:
        await service.unlock(session, await _party(session, party_id))
    except service.Conflict as exc:
        raise _conflict(str(exc)) from exc
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


class ContactPreview(BaseModel):
    name: str
    party_name: str
    mails: int  # gesendete Mails an ihn, bleiben bei der Firma
    places: list[str]


async def _contact(session, party_id: uuid.UUID, contact_id: uuid.UUID) -> Contact:
    contact = await session.get(Contact, contact_id)
    if contact is None or contact.party_id != party_id:
        raise _not_found("Ansprechpartner")
    return contact


@router.get("/parties/{party_id}/contacts/{contact_id}/erasure", response_model=ContactPreview)
async def contact_preview(
    party_id: uuid.UUID, contact_id: uuid.UUID, session: Session
) -> ContactPreview:
    party = await _party(session, party_id)
    contact = await _contact(session, party_id, contact_id)
    conf, _ = await service.settings_of(session)
    mine = [OutboxMail.contact_id == contact_id]
    if contact.email:
        mine.append(
            func.lower(func.array_to_string(OutboxMail.to_addrs, "\n")).contains(
                contact.email.lower(), autoescape=True
            )
        )
    mails = await session.scalar(select(func.count()).select_from(OutboxMail).where(or_(*mine)))
    return ContactPreview(
        name=" ".join(x for x in (contact.first_name, contact.last_name) if x),
        party_name=party.display_name,
        mails=mails or 0,
        places=conf.places,
    )


@router.post("/parties/{party_id}/contacts/{contact_id}/erasure", response_model=ErasureOut)
async def erase_contact(
    party_id: uuid.UUID, contact_id: uuid.UUID, session: Session, auth: Auth
) -> PrivacyErasure:
    party = await _party(session, party_id)
    contact = await _contact(session, party_id, contact_id)
    erasure = await service.erase_contact(session, party, contact, user_id=auth.user_id)
    await session.commit()
    await session.refresh(erasure)
    return erasure


# ---------- Gesperrte Kunden und Löschliste ----------


class LockedParty(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    number: str
    display_name: str
    locked_at: datetime
    locked_until: date | None


@router.get("/locked", response_model=list[LockedParty])
async def locked_parties(session: Session) -> list[Party]:
    return list(
        await session.scalars(
            select(Party).where(Party.locked_at.is_not(None)).order_by(Party.locked_until)
        )
    )


@router.get("/erasures", response_model=list[ErasureOut])
async def list_erasures(session: Session) -> list[PrivacyErasure]:
    """Löschliste ohne Namen."""
    return list(
        await session.scalars(select(PrivacyErasure).order_by(PrivacyErasure.created_at.desc()))
    )


class PlacesIn(BaseModel):
    places: dict[str, bool] = Field(max_length=20)


@router.patch("/erasures/{erasure_id}", response_model=ErasureOut)
async def update_places(erasure_id: uuid.UUID, data: PlacesIn, session: Session) -> PrivacyErasure:
    """An weiteren Speicherorten erledigt (nur die Orte aus der Löschung)."""
    row = await session.get(PrivacyErasure, erasure_id)
    if row is None:
        raise _not_found("Eintrag")
    row.places = row.places | {k: v for k, v in data.places.items() if k in row.places}
    await session.commit()
    return row


class CheckEntry(BaseModel):
    # „documents“ schlägt das Aufräumen von selbst wieder vor
    kind: Literal["deleted", "locked", "contact", "documents"]
    party_id: uuid.UUID
    contact_id: uuid.UUID | None = None
    party_number: str = Field(max_length=32)


class CheckIn(BaseModel):
    erasures: list[CheckEntry] = Field(max_length=20000)


@router.post("/erasures/check", response_model=list[CheckEntry])
async def check_erasures(data: CheckIn, session: Session) -> list[CheckEntry]:
    """Nach dem Einspielen einer Sicherung: Welche Löschungen aus einer gesicherten Liste sind
    noch einmal nötig? Ändert nichts."""
    parties = {
        i: locked is not None
        for i, locked in await session.execute(
            select(Party.id, Party.locked_at).where(
                Party.id.in_({e.party_id for e in data.erasures})
            )
        )
    }
    contacts = set(
        await session.scalars(
            select(Contact.id).where(
                Contact.id.in_({e.contact_id for e in data.erasures if e.contact_id})
            )
        )
    )

    def again(e: CheckEntry) -> bool:
        if e.kind == "documents":
            return False
        if e.kind == "contact":
            return e.contact_id in contacts
        if e.party_id not in parties:
            return False
        return e.kind == "deleted" or not parties[e.party_id]

    # je Kunde oder Ansprechpartner nur einmal, die Löschung geht der Sperre vor
    result: dict[uuid.UUID, CheckEntry] = {}
    for e in sorted(data.erasures, key=lambda e: e.kind != "deleted"):
        if again(e):
            result.setdefault(e.contact_id or e.party_id, e)
    return list(result.values())


# ---------- Aufräumen nach Fristen (seit 0.71) ----------


class Suggestion(BaseModel):
    kind: cleanup.Kind
    party_id: uuid.UUID
    number: str
    name: str
    last_day: date | None  # letzter Kontakt bzw. Ende der Sperre
    items: list[str]
    fingerprint: str


class Chosen(BaseModel):
    kind: cleanup.Kind
    party_id: uuid.UUID
    fingerprint: str


class CleanupIn(BaseModel):
    keep_offers: bool = True
    items: list[Chosen] = Field(min_length=1, max_length=500)


class CleanupFailure(BaseModel):
    number: str
    reason: str


class CleanupOut(BaseModel):
    done: int
    failed: list[CleanupFailure]


@router.get("/cleanup", response_model=list[Suggestion])
async def cleanup_suggestions(
    request: Request, session: Session, keep_offers: bool = Query(True)
) -> list[Suggestion]:
    """Was nach den Fristen weg kann. Ändert nichts."""
    found = await cleanup.suggest(session, request.app.state.settings, keep_offers=keep_offers)
    return [
        Suggestion(
            kind=s.kind,
            party_id=s.party.id,
            number=s.party.number,
            name=s.party.display_name,
            last_day=s.last_day,
            items=[d.item.title for d in s.decisions],
            fingerprint=s.fingerprint,
        )
        for s in found
    ]


@router.post("/cleanup", response_model=CleanupOut)
async def run_cleanup(
    data: CleanupIn, request: Request, session: Session, auth: Auth
) -> CleanupOut:
    """Freigegebene Vorschläge ausführen, jeden für sich: Ein Fehler hält die anderen nicht auf."""
    out = CleanupOut(done=0, failed=[])
    settings, user_id = request.app.state.settings, auth.user_id
    for c in data.items:
        number = "?"
        try:
            party = await session.scalar(
                select(Party).where(Party.id == c.party_id).with_for_update()
            )
            if party is None:
                raise service.Conflict("Kunde nicht gefunden")
            number = party.number
            await cleanup.run(
                session,
                settings,
                party,
                c.kind,
                c.fingerprint,
                keep_offers=data.keep_offers,
                user_id=user_id,
            )
            await session.commit()
            out.done += 1
        except service.Conflict as exc:
            await session.rollback()
            out.failed.append(CleanupFailure(number=number, reason=str(exc)))
        except IntegrityError:
            await session.rollback()
            out.failed.append(CleanupFailure(number=number, reason=service.LINKED))
    return out


class OtherPeriod(BaseModel):
    label: str
    text: str


@router.get("/periods", response_model=list[OtherPeriod])
async def other_periods(request: Request, session: Session) -> list[OtherPeriod]:
    """Weitere Fristen, die das ERP von selbst einhält (nur Anzeige)."""
    return [
        OtherPeriod(label=label, text=text)
        for label, text in await register.automatic(session, request.app.state.settings)
    ]


# ---------- Verarbeitungsverzeichnis (seit 0.71) ----------


@router.get("/register/{fmt}")
async def processing_register(
    fmt: Literal["pdf", "odt"], request: Request, session: Session
) -> Response:
    """Entwurf des Verzeichnisses nach Art. 30 DSGVO, als PDF oder zum Bearbeiten."""
    try:
        content = await register.document(session, request.app.state.settings, pdf=fmt == "pdf")
    except PdfError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    except DocumentError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    media = "application/pdf" if fmt == "pdf" else "application/vnd.oasis.opendocument.text"
    return Response(
        content,
        media_type=media,
        headers={
            "Content-Disposition": f'attachment; filename="Verarbeitungsverzeichnis.{fmt}"',
            "Cache-Control": "no-store",
        },
    )
