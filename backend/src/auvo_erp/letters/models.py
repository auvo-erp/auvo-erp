"""Briefe an Kunden und Briefvorlagen.

Ein Brief wird beim Erzeugen als PDF abgelegt (Datei-Zweck `letter`) und danach nicht mehr
geändert (die API kennt kein Bearbeiten). Aufbewahrung wie Geschäftsbriefe (§ 257 Abs. 1 Nr. 3
HGB, § 147 Abs. 1 Nr. 3 AO: 6 Jahre ab Ende des Kalenderjahres), dann löscht `auvo-erp purge`.
"""

import uuid
from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base
from ..tenants.models import TenantScoped


class Letter(TenantScoped, Base):
    __tablename__ = "letters"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    party_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("parties.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("contacts.id", ondelete="SET NULL")
    )
    letter_date: Mapped[date] = mapped_column(Date, nullable=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("files.id", ondelete="RESTRICT"), nullable=False
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class LetterTemplate(TenantScoped, Base):
    """Briefvorlage mit Platzhaltern wie die Kundenmails ({anrede}, {firma} …)."""

    __tablename__ = "letter_templates"
    __table_args__ = (UniqueConstraint("tenant_id", "name", name="uq_letter_templates_name"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


def _register_audit() -> None:
    from ..audit.service import AuditSpec, audited

    labels = {"name": "Name", "subject": "Betreff", "body": "Text", "archived_at": "Archiviert"}
    audited(
        LetterTemplate,
        AuditSpec(
            action="letter_template",
            noun="Briefvorlage",
            label=lambda t: t.name,
            entity_type="letter_template",
            labels=labels,
        ),
    )


_register_audit()
