"""Datenmodell Kundenstamm: Parteien (Firma, Einzelunternehmer, Privatperson),
Ansprechpartner, Adressen und Bankverbindungen.

Arten und Rollen sind bewusst Text mit CHECK-Constraint statt PostgreSQL-ENUM:
neue Werte brauchen so nur eine kleine Migration.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..db import Base
from ..tenants.models import TenantScoped

PARTY_KINDS = ("company", "sole_trader", "person")
ADDRESS_KINDS = ("billing", "shipping", "postal")
# „standard“ = wie in den Einstellungen des Rechnungsmoduls (seit 0.37)
INVOICE_FORMATS = ("standard", "pdf", "zugferd", "xrechnung")


class Timestamps:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class Party(TenantScoped, Timestamps, Base):
    __tablename__ = "parties"
    __table_args__ = (
        CheckConstraint(f"kind IN {PARTY_KINDS}", name="ck_parties_kind"),
        CheckConstraint(f"invoice_format IN {INVOICE_FORMATS}", name="ck_parties_invoice_format"),
        # Skonto: Satz und Frist nur gemeinsam (leer = Standard des Rechnungsmoduls)
        CheckConstraint(
            "(skonto_percent IS NULL) = (skonto_days IS NULL)"
            " AND (skonto_percent IS NULL OR (skonto_percent > 0 AND skonto_percent < 100))"
            " AND (skonto_days IS NULL OR skonto_days > 0)",
            name="ck_parties_skonto",
        ),
        # Nummer je Mandant eindeutig; ohne eigene Angabe aus dem Nummernkreis "party" bzw.
        # "supplier" für Lieferanten (party_range)
        UniqueConstraint("tenant_id", "number", name="uq_parties_tenant_number"),
        # Herkunft beim Import aus Dolibarr (llx_societe.rowid), für wiederholte Läufe
        UniqueConstraint("tenant_id", "dolibarr_id", name="uq_parties_dolibarr_id"),
        Index("ix_parties_tenant_display_name", "tenant_id", "display_name"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    number: Mapped[str] = mapped_column(String(32), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)

    # Firma / Einzelunternehmer
    company_name: Mapped[str | None] = mapped_column(String(200))
    legal_form: Mapped[str | None] = mapped_column(String(50))
    # Privatperson (bei Einzelunternehmern optional der Inhaber)
    salutation: Mapped[str | None] = mapped_column(String(50))
    first_name: Mapped[str | None] = mapped_column(String(100))
    last_name: Mapped[str | None] = mapped_column(String(100))
    # Abgeleitet aus den Feldern oben, für Sortierung und Suche
    display_name: Mapped[str] = mapped_column(String(250), nullable=False)

    is_customer: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), nullable=False)
    is_supplier: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)
    is_prospect: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)

    email: Mapped[str | None] = mapped_column(String(254))
    phone: Mapped[str | None] = mapped_column(String(50))
    website: Mapped[str | None] = mapped_column(String(200))

    vat_id: Mapped[str | None] = mapped_column(String(20))
    tax_number: Mapped[str | None] = mapped_column(String(30))
    leitweg_id: Mapped[str | None] = mapped_column(String(50))
    # eigene Adresse für Rechnungen und Mahnungen (seit 0.25), sonst Ansprechpartner/E-Mail
    invoice_email: Mapped[str | None] = mapped_column(String(254))
    invoice_format: Mapped[str] = mapped_column(
        String(20), server_default=text("'standard'"), nullable=False
    )
    payment_terms_days: Mapped[int] = mapped_column(
        Integer, server_default=text("14"), nullable=False
    )
    # Skonto des Kunden in Prozent und Tagen ab Rechnungsdatum (seit 0.21)
    skonto_percent: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    skonto_days: Mapped[int | None] = mapped_column(Integer)
    # Kunde schuldet die Umsatzsteuer (§ 13b UStG): Vorgabe für neue Belege (seit 0.96)
    reverse_charge: Mapped[bool] = mapped_column(
        Boolean, server_default=text("false"), default=False, nullable=False
    )

    tags: Mapped[list[str]] = mapped_column(
        ARRAY(String(50)), server_default=text("'{}'"), nullable=False
    )
    notes: Mapped[str | None] = mapped_column(Text)
    # Werte eigener Felder, Definitionen in field_definitions (entity "party")
    custom: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'"), nullable=False)

    # Werbesperre (Widerspruch nach Art. 21 Abs. 2 DSGVO, seit 0.71)
    no_marketing: Mapped[bool] = mapped_column(
        Boolean, server_default=text("false"), default=False, nullable=False
    )

    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Gesperrt statt gelöscht (seit 0.70): nur noch wegen einer Aufbewahrungspflicht gespeichert
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    locked_until: Mapped[date | None] = mapped_column(Date)
    dolibarr_id: Mapped[int | None] = mapped_column(Integer)

    contacts: Mapped[list["Contact"]] = relationship(
        back_populates="party",
        cascade="all, delete-orphan",
        order_by="(Contact.is_primary.desc(), Contact.last_name)",
    )
    addresses: Mapped[list["Address"]] = relationship(
        back_populates="party",
        cascade="all, delete-orphan",
        order_by="(Address.kind, Address.is_default.desc())",
    )
    bank_accounts: Mapped[list["PartyBankAccount"]] = relationship(
        back_populates="party",
        cascade="all, delete-orphan",
        order_by="PartyBankAccount.created_at",
    )
    vat_checks: Mapped[list["PartyVatCheck"]] = relationship(
        cascade="all, delete-orphan", order_by="PartyVatCheck.checked_at.desc()"
    )

    @property
    def vat_check(self) -> "PartyVatCheck | None":
        """Letzte Prüfung der heutigen USt-IdNr. (seit 0.98); Prüfungen müssen geladen sein."""
        return next((c for c in self.vat_checks if c.vat_id == self.vat_id), None)


class Contact(TenantScoped, Timestamps, Base):
    __tablename__ = "contacts"
    # Herkunft beim Import aus Dolibarr (llx_socpeople.rowid)
    __table_args__ = (UniqueConstraint("tenant_id", "dolibarr_id", name="uq_contacts_dolibarr_id"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    party_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("parties.id", ondelete="CASCADE"), index=True, nullable=False
    )
    salutation: Mapped[str | None] = mapped_column(String(50))
    first_name: Mapped[str | None] = mapped_column(String(100))
    last_name: Mapped[str] = mapped_column(String(100), nullable=False)
    position: Mapped[str | None] = mapped_column(String(100))
    department: Mapped[str | None] = mapped_column(String(100))
    email: Mapped[str | None] = mapped_column(String(254))
    phone: Mapped[str | None] = mapped_column(String(50))
    mobile: Mapped[str | None] = mapped_column(String(50))
    is_primary: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    custom: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'"), nullable=False)
    dolibarr_id: Mapped[int | None] = mapped_column(Integer)

    party: Mapped[Party] = relationship(back_populates="contacts")


class Address(TenantScoped, Timestamps, Base):
    __tablename__ = "addresses"
    __table_args__ = (CheckConstraint(f"kind IN {ADDRESS_KINDS}", name="ck_addresses_kind"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    party_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("parties.id", ondelete="CASCADE"), index=True, nullable=False
    )
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    street: Mapped[str] = mapped_column(String(200), nullable=False)
    street2: Mapped[str | None] = mapped_column(String(200))
    postal_code: Mapped[str] = mapped_column(String(20), nullable=False)
    city: Mapped[str] = mapped_column(String(100), nullable=False)
    country: Mapped[str] = mapped_column(String(2), server_default=text("'DE'"), nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)

    party: Mapped[Party] = relationship(back_populates="addresses")


class PartyBankAccount(TenantScoped, Timestamps, Base):
    """Bankverbindung eines Kunden (seit 0.22), z. B. um Zahlungseingänge im Kontoauszug
    zuzuordnen. Zweck: Zahlungszuordnung, Rechtsgrundlage Vertragserfüllung (Art. 6 Abs. 1
    lit. b DSGVO); gelöscht mit dem Kunden."""

    __tablename__ = "party_bank_accounts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "party_id", "iban", name="uq_party_bank_accounts_iban"),
        Index("ix_party_bank_accounts_tenant_iban", "tenant_id", "iban"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    party_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("parties.id", ondelete="CASCADE"), index=True, nullable=False
    )
    # ohne Leerzeichen, Großbuchstaben, Prüfziffer geprüft
    iban: Mapped[str] = mapped_column(String(34), nullable=False)
    bic: Mapped[str | None] = mapped_column(String(11))
    holder: Mapped[str | None] = mapped_column(String(140))
    note: Mapped[str | None] = mapped_column(String(200))

    party: Mapped[Party] = relationship(back_populates="bank_accounts")


class PartyVatCheck(TenantScoped, Base):
    """Bestätigung einer USt-IdNr. durch das Bundeszentralamt für Steuern (seit 0.98, § 18e
    UStG). Bleibt als Nachweis stehen, auch wenn sich die Kundendaten ändern."""

    __tablename__ = "party_vat_checks"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    party_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("parties.id", ondelete="CASCADE"), index=True, nullable=False
    )
    vat_id: Mapped[str] = mapped_column(String(20), nullable=False)
    own_vat_id: Mapped[str] = mapped_column(String(20), nullable=False)
    valid: Mapped[bool] = mapped_column(Boolean, nullable=False)
    # Antwort des BZSt, z. B. evatr-0000, und ihr Text
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    message: Mapped[str] = mapped_column(String(300), nullable=False)
    # angefragte Angaben
    company_name: Mapped[str | None] = mapped_column(String(200))
    street: Mapped[str | None] = mapped_column(String(200))
    postal_code: Mapped[str | None] = mapped_column(String(20))
    city: Mapped[str | None] = mapped_column(String(100))
    # A stimmt überein, B stimmt nicht überein, C nicht angefragt, D vom Land nicht mitgeteilt
    name_result: Mapped[str | None] = mapped_column(String(1))
    street_result: Mapped[str | None] = mapped_column(String(1))
    postal_code_result: Mapped[str | None] = mapped_column(String(1))
    city_result: Mapped[str | None] = mapped_column(String(1))
    reference: Mapped[str | None] = mapped_column(String(100))  # Kennung der Anfrage beim BZSt
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    checked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


def display_name_for(
    kind: str, company_name: str | None, first_name: str | None, last_name: str | None
) -> str:
    if kind in ("company", "sole_trader"):
        return (company_name or "").strip()
    return " ".join(p for p in (first_name, last_name) if p).strip()


# ---------- Audit-Log: Änderungen automatisch protokollieren ----------

PARTY_LABELS = {
    "number": "Nummer",
    "kind": "Art",
    "company_name": "Firma",
    "legal_form": "Rechtsform",
    "salutation": "Anrede",
    "first_name": "Vorname",
    "last_name": "Nachname",
    "is_customer": "Kunde",
    "is_supplier": "Lieferant",
    "is_prospect": "Interessent",
    "email": "E-Mail",
    "phone": "Telefon",
    "website": "Website",
    "vat_id": "USt-IdNr.",
    "tax_number": "Steuernummer",
    "leitweg_id": "Leitweg-ID",
    "invoice_email": "E-Mail für Rechnungen",
    "invoice_format": "Rechnungsformat",
    "payment_terms_days": "Zahlungsziel",
    "skonto_percent": "Skonto (%)",
    "skonto_days": "Skontofrist",
    "reverse_charge": "Kunde schuldet die Umsatzsteuer (§ 13b)",
    "tags": "Schlagwörter",
    "notes": "Notizen",
    "no_marketing": "Werbesperre",
    "archived_at": "Archiviert",
    "position": "Position",
    "department": "Abteilung",
    "mobile": "Mobil",
    "is_primary": "Hauptansprechpartner",
    "street": "Straße",
    "street2": "Adresszusatz",
    "postal_code": "PLZ",
    "city": "Ort",
    "country": "Land",
    "is_default": "Standardadresse",
    "dolibarr_id": "Dolibarr-ID",
    "iban": "IBAN",
    "bic": "BIC",
    "holder": "Kontoinhaber",
    "note": "Notiz",
}


def _party_of(obj: "Contact | Address | PartyBankAccount") -> tuple[str, object]:
    return "party", obj.party_id or (obj.party.id if obj.party is not None else None)


def _register_audit() -> None:
    from ..audit.service import AuditSpec, audited

    audited(
        Party,
        AuditSpec(
            action="party",
            noun="Kunde",
            label=lambda p: p.display_name or p.company_name or p.last_name or "",
            labels=PARTY_LABELS,
            exclude=frozenset({"display_name"}),
        ),
    )
    audited(
        Contact,
        AuditSpec(
            action="contact",
            noun="Ansprechpartner",
            label=lambda c: " ".join(x for x in (c.first_name, c.last_name) if x),
            entity=_party_of,
            labels=PARTY_LABELS,
            exclude=frozenset({"party_id"}),
        ),
    )
    audited(
        Address,
        AuditSpec(
            action="address",
            noun="Adresse",
            label=lambda a: f"{a.street}, {a.postal_code} {a.city}",
            entity=_party_of,
            labels=PARTY_LABELS,
            exclude=frozenset({"party_id"}),
        ),
    )
    audited(
        PartyBankAccount,
        AuditSpec(
            action="bank_account",
            noun="Bankverbindung",
            label=lambda b: b.iban,
            entity=_party_of,
            labels=PARTY_LABELS,
            exclude=frozenset({"party_id"}),
        ),
    )


_register_audit()
