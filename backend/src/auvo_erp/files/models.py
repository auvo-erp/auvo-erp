"""Gespeicherte Dateien je Mandant. Inhalt verschlüsselt mit AUVO_SECRET_KEY."""

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, LargeBinary, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, deferred, mapped_column

from ..db import Base
from ..tenants.models import TenantScoped

# Wofür die Datei da ist; bestimmt, wer sie aufräumt. mail_attachment: Mail-Archiv,
# document: Belege der Module, template: Dokumentvorlagen (ODT), logo: Firmenlogo,
# image: Bilder der Module, letter: Briefe an Kunden (seit 0.22),
# incoming_mail: empfangene Mails und ihre Anhänge des Posteingangs (seit 0.46).
# Neue Zwecke hier und im CHECK ergänzen (Migration).
FILE_PURPOSES = (
    "mail_attachment",
    "document",
    "template",
    "logo",
    "image",
    "letter",
    "incoming_mail",
)


class StoredFile(TenantScoped, Base):
    __tablename__ = "files"
    __table_args__ = (
        CheckConstraint(
            "purpose IN ('mail_attachment', 'document', 'template', 'logo', 'image', 'letter', "
            "'incoming_mail')",
            name="ck_files_purpose",
        ),
        CheckConstraint("size >= 0", name="ck_files_size"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    purpose: Mapped[str] = mapped_column(String(30), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(127), nullable=False)
    size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    # Erst beim Lesen laden (Listen brauchen den Inhalt nicht)
    content_encrypted: Mapped[bytes] = deferred(mapped_column(LargeBinary, nullable=False))
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
