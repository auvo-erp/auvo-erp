"""Schriftverkehr eines Kunden (Briefe, Mails) und seine Belege, z. B. als Anhang."""

import uuid
from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict

from ..access.deps import require
from ..auth.deps import Auth
from ..correspondence import correspondence, file_names, party_documents
from ..deps import Session
from ..parties.models import Party

router = APIRouter(
    prefix="/parties/{party_id}", tags=["Schriftverkehr"], dependencies=[require("parties.read")]
)


class ItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    kind: str
    id: uuid.UUID
    at: datetime
    direction: str
    title: str
    who: str | None
    path: str | None
    status: str | None
    error: str | None
    attachments: int


class CorrespondenceOut(BaseModel):
    items: list[ItemOut]
    more: bool


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    kind: str
    id: uuid.UUID
    label: str
    number: str | None
    subtitle: str | None
    day: date | None
    path: str | None
    filename: str | None = None  # leer = kein PDF
    size: int | None = None


async def _check(session: Session, party_id: uuid.UUID) -> None:
    if await session.get(Party, party_id) is None:
        raise HTTPException(404, "Kunde nicht gefunden")


@router.get("/correspondence", response_model=CorrespondenceOut)
async def list_correspondence(
    party_id: uuid.UUID,
    session: Session,
    auth: Auth,
    q: Annotated[str, Query(max_length=200)] = "",
    limit: Annotated[int, Query(ge=1, le=1000)] = 50,
) -> CorrespondenceOut:
    """Briefe und Mails in beide Richtungen, neueste zuerst. Mails aus einem Postfach sieht nur,
    wem es gehört."""
    await _check(session, party_id)
    items, more = await correspondence(session, auth, party_id, q, limit)
    return CorrespondenceOut(items=[ItemOut.model_validate(i) for i in items], more=more)


@router.get("/documents", response_model=list[DocumentOut])
async def list_documents(party_id: uuid.UUID, session: Session, auth: Auth) -> list[DocumentOut]:
    """Belege und Briefe des Kunden mit Leserecht, neueste zuerst."""
    await _check(session, party_id)
    docs = await party_documents(session, auth, party_id)
    names = await file_names(session, [d.file_id for d in docs if d.file_id])
    out = []
    for d in docs:
        item = DocumentOut.model_validate(d)
        if d.file_id in names:
            item.filename, item.size = names[d.file_id]
        out.append(item)
    return out
