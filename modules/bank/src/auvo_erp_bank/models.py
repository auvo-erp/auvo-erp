"""Datenmodell Bank: Konten, eingelesene Buchungen, Zuordnungen zu Zahlungen, Regeln.

Datenschutz: Gespeichert werden nur geschäftliche Buchungen mit Inhalt (seit 0.4 Eingänge und
Ausgänge). Von privaten Buchungen bleibt nur die Prüfsumme (Status `private`, alle
Inhaltsspalten leer, per CHECK erzwungen), damit sie beim nächsten Einlesen nicht wieder
auftauchen.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal

from auvo_erp.core_api import AuditSpec, Base, TenantScoped, audited
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

LINE_STATUSES = ("open", "done", "private")
# invoice: Zahlung angelegt, matched: erfasste Zahlung zugeordnet, other: ohne Beleg (seit 0.4
# mit Konto), transfer: Umbuchung zwischen eigenen Konten (seit 0.4)
RESULTS = ("invoice", "matched", "other", "transfer")
# Modul, dem die Zahlung gehört (seit 0.4 auch Eingangsrechnungen)
TRANSFER_STATUSES = ("check", "sending", "unclear", "accepted", "rejected")
LINK_MODULES = ("rechnungen", "eingangsrechnungen")
LINK_KINDS = ("created", "matched")
# email: Gegenseite bei PayPal (seit 0.5)
RULE_KINDS = ("iban", "text", "email")
# Kontoart (seit 0.5): Bankkonto mit IBAN oder PayPal-Konto mit E-Mail
# card: Kreditkarte, Umsätze als CSV (seit 0.44), seit 0.99 auch ohne IBAN
ACCOUNT_KINDS = ("bank", "paypal", "card")
CLASSIFICATIONS = ("business", "private")

# Inhaltsspalten einer Buchung; bei privaten Buchungen alle leer
CONTENT = (
    "booking_date",
    "value_date",
    "amount",
    "currency",
    "counterparty_name",
    "counterparty_iban",
    "counterparty_email",
    "remittance",
    "info",
    "end_to_end",
    "mandate_id",
)


def _in(values: tuple[str, ...]) -> str:
    return "(" + ", ".join(f"'{v}'" for v in values) + ")"


PRIVATE_EMPTY = "status <> 'private' OR (" + " AND ".join(f"{c} IS NULL" for c in CONTENT) + ")"


class BankAccount(TenantScoped, Base):
    """Bankkonto (Auszug über die IBAN zugeordnet), seit 0.5 PayPal-Konto (mit E-Mail,
    Auszug beim Hochladen gewählt) oder seit 0.44 Karte (mit IBAN, CSV über die Kontonummer
    zugeordnet)."""

    __tablename__ = "bank_accounts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "iban", name="uq_bank_accounts_iban"),
        UniqueConstraint("tenant_id", "email", name="uq_bank_accounts_email"),
        CheckConstraint(f"kind IN {_in(ACCOUNT_KINDS)}", name="ck_bank_accounts_kind"),
        CheckConstraint(
            "(kind = 'bank' AND iban IS NOT NULL AND email IS NULL) OR "
            "(kind = 'card' AND email IS NULL) OR "
            "(kind = 'paypal' AND iban IS NULL AND email IS NOT NULL)",
            name="ck_bank_accounts_ident",
        ),
        CheckConstraint(
            "(fints_url IS NULL AND fints_blz IS NULL AND fints_access IS NULL "
            "AND fints_state IS NULL) OR (kind = 'bank' AND fints_url IS NOT NULL "
            "AND fints_blz IS NOT NULL AND fints_access IS NOT NULL)",
            name="ck_bank_accounts_fints",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    kind: Mapped[str] = mapped_column(String(10), server_default=text("'bank'"), nullable=False)
    iban: Mapped[str | None] = mapped_column(String(34))
    # PayPal: E-Mail des Kontos (klein geschrieben)
    email: Mapped[str | None] = mapped_column(String(254))
    bic: Mapped[str | None] = mapped_column(String(11))
    # rein geschäftlich: alle Buchungen werden offen eingelesen, keine nur als Prüfsumme
    business_only: Mapped[bool] = mapped_column(
        Boolean, server_default=text("false"), nullable=False
    )
    # Zufallswert für die Prüfsummen der Buchungen (nie ausgegeben)
    hash_salt: Mapped[str] = mapped_column(String(64), nullable=False)
    # Schlussstand laut letztem Auszug
    balance: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    balance_date: Mapped[date | None] = mapped_column(Date)
    last_import_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Abruf über FinTS (seit 0.63): Adresse und BLZ der Bank; verschlüsselt der Zugang
    # (Benutzer- und Kundenkennung) und der Stand der Bibliothek (Kundensystem-ID,
    # Bankparameter, gewähltes TAN-Verfahren). Die PIN wird nie gespeichert.
    fints_blz: Mapped[str | None] = mapped_column(String(8))
    fints_url: Mapped[str | None] = mapped_column(String(200))
    fints_access: Mapped[str | None] = mapped_column(Text)
    fints_state: Mapped[str | None] = mapped_column(Text)
    # Spalten der Umsatzliste dieser Bank (seit 0.99): {"headers": […], "mapping": {"0": "date"},
    # "flip": false}; keine Umsätze
    table_format: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class BankLine(TenantScoped, Base):
    """Eingelesene Buchung (Eingang positiv, Ausgang negativ): offen, erledigt oder privat (nur
    Prüfsumme)."""

    __tablename__ = "bank_lines"
    __table_args__ = (
        UniqueConstraint("tenant_id", "account_id", "entry_hash", name="uq_bank_lines_hash"),
        CheckConstraint(f"status IN {_in(LINE_STATUSES)}", name="ck_bank_lines_status"),
        CheckConstraint(PRIVATE_EMPTY, name="ck_bank_lines_private"),
        CheckConstraint(
            "status = 'private' OR (booking_date IS NOT NULL AND amount IS NOT NULL)",
            name="ck_bank_lines_content",
        ),
        CheckConstraint(
            f"(status = 'done') = (result IS NOT NULL) AND (result IS NULL OR result IN "
            f"{_in(RESULTS)})",
            name="ck_bank_lines_result",
        ),
        CheckConstraint("account IS NULL OR result = 'other'", name="ck_bank_lines_account"),
        CheckConstraint(
            "tax_rate IS NULL OR (account IS NOT NULL AND tax_rate >= 0 AND tax_rate < 100)",
            name="ck_bank_lines_tax_rate",
        ),
        CheckConstraint(
            "transfer_line_id IS NULL OR result = 'transfer'", name="ck_bank_lines_transfer"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("bank_accounts.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    entry_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False)
    booking_date: Mapped[date | None] = mapped_column(Date)
    value_date: Mapped[date | None] = mapped_column(Date)
    amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    currency: Mapped[str | None] = mapped_column(String(3))
    counterparty_name: Mapped[str | None] = mapped_column(String(140))
    counterparty_iban: Mapped[str | None] = mapped_column(String(34))
    # PayPal: E-Mail der Gegenseite (seit 0.5)
    counterparty_email: Mapped[str | None] = mapped_column(String(254))
    remittance: Mapped[str | None] = mapped_column(Text)
    info: Mapped[str | None] = mapped_column(String(500))
    end_to_end: Mapped[str | None] = mapped_column(String(64))
    mandate_id: Mapped[str | None] = mapped_column(String(64))
    # Erledigt: invoice (Zahlung angelegt), matched (erfasste Zahlung zugeordnet), other
    result: Mapped[str | None] = mapped_column(String(10))
    note: Mapped[str | None] = mapped_column(String(200))
    # Ohne Beleg kontiert (seit 0.4): Konto aus dem Modul Buchhaltung (ohne Fremdschlüssel) und
    # Steuersatz, der im Betrag enthalten ist (None = ohne Steuer)
    account: Mapped[str | None] = mapped_column(String(8))
    tax_rate: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    # Umbuchung (seit 0.4): Gegenbuchung auf dem anderen eigenen Konto
    transfer_line_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("bank_lines.id", ondelete="SET NULL"), index=True
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    done_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class BankLinePayment(TenantScoped, Base):
    """Zahlung im Modul Rechnungen oder Eingangsrechnungen zu einer Buchung: angelegt oder
    zugeordnet (Bezug ohne Fremdschlüssel, die Tabelle gehört dem anderen Modul)."""

    __tablename__ = "bank_line_payments"
    __table_args__ = (
        UniqueConstraint("tenant_id", "payment_id", name="uq_bank_line_payments_payment"),
        CheckConstraint(f"kind IN {_in(LINK_KINDS)}", name="ck_bank_line_payments_kind"),
        CheckConstraint(f"module IN {_in(LINK_MODULES)}", name="ck_bank_line_payments_module"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    line_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("bank_lines.id", ondelete="CASCADE"), index=True, nullable=False
    )
    payment_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    module: Mapped[str] = mapped_column(
        String(20), server_default=text("'rechnungen'"), nullable=False
    )


class BankTransfer(TenantScoped, Base):
    """Überweisung über FinTS (seit 0.88), Auftrag aus den Eingangsrechnungen (`transfer_id`, ohne
    Fremdschlüssel). `check`: liegt noch nicht zur Ausführung bei der Bank; `sending`: kann
    ausgeführt sein; `unclear`: keine eindeutige Antwort, von Hand zu klären."""

    __tablename__ = "bank_transfers"
    __table_args__ = (
        CheckConstraint(f"status IN {_in(TRANSFER_STATUSES)}", name="ck_bank_transfers_status"),
        CheckConstraint("amount > 0", name="ck_bank_transfers_amount"),
        # höchstens ein laufender oder ausgeführter Auftrag je Überweisung
        Index(
            "uq_bank_transfers_once",
            "tenant_id",
            "transfer_id",
            unique=True,
            postgresql_where=text("status IN ('sending', 'unclear', 'accepted')"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("bank_accounts.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    transfer_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True, nullable=False)
    # Sammelauftrag der Eingangsrechnungen, wenn gemeinsam gesendet (seit 0.95)
    batch_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    status: Mapped[str] = mapped_column(String(10), nullable=False)
    recipient: Mapped[str] = mapped_column(String(70), nullable=False)
    iban: Mapped[str] = mapped_column(String(34), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    reference: Mapped[str] = mapped_column(String(140), nullable=False)
    # Prüfsumme des gesendeten Auftrags (pain.001)
    order_hash: Mapped[str | None] = mapped_column(String(64))
    # Empfängerprüfung: match, close, none, unknown; bei close der gemeldete Name
    payee_result: Mapped[str | None] = mapped_column(String(10))
    payee_name: Mapped[str | None] = mapped_column(String(140))
    # Rückmeldung der Bank bzw. Fehlertext und alle Rückmeldungscodes
    message: Mapped[str | None] = mapped_column(Text)
    codes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # unklaren Auftrag von Hand geklärt
    resolved_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))


class BankRule(TenantScoped, Base):
    """Regel: ein Gegenkonto (IBAN) oder ein Text ordnet Buchungen als geschäftlich (optional
    mit Kunde oder seit 0.4 mit Konto für Buchungen ohne Beleg) oder privat ein."""

    __tablename__ = "bank_rules"
    __table_args__ = (
        UniqueConstraint("tenant_id", "kind", "pattern", name="uq_bank_rules_pattern"),
        CheckConstraint(f"kind IN {_in(RULE_KINDS)}", name="ck_bank_rules_kind"),
        CheckConstraint(
            f"classification IN {_in(CLASSIFICATIONS)}", name="ck_bank_rules_classification"
        ),
        CheckConstraint(
            "party_id IS NULL OR classification = 'business'", name="ck_bank_rules_party"
        ),
        CheckConstraint(
            "account IS NULL OR classification = 'business'", name="ck_bank_rules_account"
        ),
        CheckConstraint(
            "tax_rate IS NULL OR (account IS NOT NULL AND tax_rate >= 0 AND tax_rate < 100)",
            name="ck_bank_rules_tax_rate",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    pattern: Mapped[str] = mapped_column(String(140), nullable=False)
    classification: Mapped[str] = mapped_column(String(10), nullable=False)
    party_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("parties.id", ondelete="SET NULL"), index=True
    )
    # Konto und Steuersatz für Buchungen ohne Beleg (seit 0.4)
    account: Mapped[str | None] = mapped_column(String(8))
    tax_rate: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    note: Mapped[str | None] = mapped_column(String(200))
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


LABELS = {
    "name": "Bezeichnung",
    "iban": "IBAN",
    "email": "E-Mail",
    "business_only": "Rein geschäftlich",
    "bic": "BIC",
    "fints_blz": "FinTS: Bankleitzahl",
    "fints_url": "FinTS: Adresse",
    "archived_at": "Archiviert",
    "kind": "Art",
    "pattern": "Muster",
    "classification": "Einordnung",
    "party_id": "Kunde",
    "note": "Notiz",
    "account": "Konto",
    "tax_rate": "Steuersatz",
}

audited(
    BankAccount,
    AuditSpec(
        action="bank.account",
        noun="Bankkonto",
        label=lambda a: a.name,
        entity_type="bank.account",
        labels=LABELS,
        exclude=frozenset(
            {
                "hash_salt",
                "balance",
                "balance_date",
                "last_import_at",
                "fints_access",
                "fints_state",
                "table_format",
            }
        ),
    ),
)
audited(
    BankRule,
    AuditSpec(
        action="bank.rule",
        noun="Bankregel",
        label=lambda r: r.pattern,
        entity_type="bank.rule",
        labels=LABELS,
        exclude=frozenset({"created_by"}),
    ),
)
