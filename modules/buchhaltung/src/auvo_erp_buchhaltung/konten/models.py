"""Datenmodell Konten: nur, was der Mandant am Kontenrahmen ändert.

Die Standardkonten stehen im Code (`chart.py`), damit neue Versionen sie ergänzen können, ohne
Anpassungen zu überschreiben. Eine Zeile hier ist entweder eine Anpassung eines Standardkontos
(Bezeichnung, EÜR-Code, ausgeblendet) oder ein eigenes Konto (`own`).
"""

import uuid
from datetime import datetime

from auvo_erp.core_api import AuditSpec, Base, TenantScoped, audited
from sqlalchemy import Boolean, CheckConstraint, DateTime, String, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column


class LedgerAccount(TenantScoped, Base):
    __tablename__ = "bh_accounts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_bh_accounts_number"),
        CheckConstraint("number ~ '^[0-9]{4,8}$'", name="ck_bh_accounts_number"),
        CheckConstraint(
            "NOT own OR (label IS NOT NULL AND eur_code IS NOT NULL)", name="ck_bh_accounts_own"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    number: Mapped[str] = mapped_column(String(8), nullable=False)
    own: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)
    label: Mapped[str | None] = mapped_column(String(200))  # None = wie im Kontenrahmen
    eur_code: Mapped[str | None] = mapped_column(String(20))  # None = wie im Kontenrahmen
    hidden: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


audited(
    LedgerAccount,
    AuditSpec(
        action="konten.account",
        noun="Konto",
        label=lambda a: a.number,
        entity_type="konten.account",
        labels={
            "number": "Kontonummer",
            "own": "Eigenes Konto",
            "label": "Bezeichnung",
            "eur_code": "EÜR-Code",
            "hidden": "Ausgeblendet",
        },
    ),
)
