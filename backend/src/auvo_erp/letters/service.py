"""Briefe erzeugen (PDF über die Belegart „letter“) und nach der Frist aufräumen."""

import re
import uuid
from datetime import date, datetime

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..config import Settings
from ..documents.service import format_date, render_document
from ..files.models import StoredFile
from ..files.service import save_file
from ..mail.service import TZ_BERLIN, now
from ..tenants.models import Tenant
from .models import Letter

LETTER_KIND = "letter"


def letter_values(letter_date: date, subject: str, body: str) -> dict[str, str]:
    return {
        "object_date": format_date(letter_date),
        "object_subject": " ".join(subject.split()),
        "object_text": body.strip(),
    }


def letter_filename(letter_date: date, subject: str) -> str:
    text = re.sub(r"[^\w\- äöüÄÖÜß]", "", " ".join(subject.split()))[:60].strip()
    return f"Brief {letter_date.isoformat()} {text}".strip() + ".pdf"


async def render_letter(
    session: AsyncSession,
    settings: Settings,
    *,
    party_id: uuid.UUID,
    contact_id: uuid.UUID | None,
    user_id: uuid.UUID | None,
    letter_date: date,
    subject: str,
    body: str,
) -> bytes:
    """Brief als PDF mit der Standardvorlage des Mandanten (DocumentError, PdfError)."""
    return await render_document(
        session,
        settings,
        kind=LETTER_KIND,
        values=letter_values(letter_date, subject, body),
        party_id=party_id,
        contact_id=contact_id,
        user_id=user_id,
    )


async def create_letter(
    session: AsyncSession,
    settings: Settings,
    *,
    party_id: uuid.UUID,
    contact_id: uuid.UUID | None,
    user_id: uuid.UUID | None,
    letter_date: date,
    subject: str,
    body: str,
) -> Letter:
    """Brief erzeugen und ablegen (ohne Commit). Danach unveränderbar."""
    subject = " ".join(subject.split())
    body = body.strip()
    pdf = await render_letter(
        session,
        settings,
        party_id=party_id,
        contact_id=contact_id,
        user_id=user_id,
        letter_date=letter_date,
        subject=subject,
        body=body,
    )
    stored = await save_file(
        session,
        settings,
        purpose="letter",
        filename=letter_filename(letter_date, subject),
        content_type="application/pdf",
        data=pdf,
        created_by=user_id,
    )
    letter = Letter(
        party_id=party_id,
        contact_id=contact_id,
        letter_date=letter_date,
        subject=subject,
        body=body,
        file_id=stored.id,
        created_by=user_id,
    )
    session.add(letter)
    await session.flush()
    return letter


async def purge(sessionmaker: async_sessionmaker, *, years: int) -> int:
    """Briefe nach Ablauf der Frist löschen (alle Mandanten), samt PDF.

    Wie Geschäftsbriefe (§ 257 Abs. 4 und 5 HGB, § 147 Abs. 3 und 4 AO): Die Frist beginnt
    mit dem Ende des Kalenderjahres, in dem der Brief entstand.
    """
    from ..privacy.service import letter_years

    year = now().astimezone(TZ_BERLIN).year
    async with sessionmaker() as session:
        tenants = (await session.scalars(select(Tenant.id))).all()
    total = 0
    for tenant_id in tenants:
        async with sessionmaker() as session:
            session.info["tenant_id"] = tenant_id
            limit = datetime(year - await letter_years(session, years), 1, 1, tzinfo=TZ_BERLIN)
            file_ids = (
                await session.scalars(
                    delete(Letter).where(Letter.created_at < limit).returning(Letter.file_id)
                )
            ).all()
            if file_ids:
                await session.execute(
                    delete(StoredFile).where(
                        StoredFile.id.in_(file_ids), StoredFile.purpose == "letter"
                    )
                )
            await session.commit()
            total += len(file_ids)
    return total
