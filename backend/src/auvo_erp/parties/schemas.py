"""API-Schemas für den Kundenstamm."""

import re
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from ..fields.validation import web_address
from ..iban import bic_valid, iban_valid, normalize_bic, normalize_iban

PartyKind = Literal["company", "sole_trader", "person"]
AddressKind = Literal["billing", "shipping", "postal"]
InvoiceFormat = Literal["standard", "pdf", "zugferd", "xrechnung"]

_VAT_RE = re.compile(r"^[A-Z]{2}[A-Z0-9]{2,12}$")
_VAT_DE_RE = re.compile(r"^DE\d{9}$")


def _clean(v: str | None) -> str | None:
    if v is None:
        return None
    v = v.strip()
    return v or None


def normalize_vat_id(v: str | None) -> str | None:
    v = _clean(v)
    if v is None:
        return None
    v = re.sub(r"[\s.\-]", "", v).upper()
    if not _VAT_RE.match(v) or (v.startswith("DE") and not _VAT_DE_RE.match(v)):
        raise ValueError("USt-IdNr. ungültig (z. B. DE123456789)")
    return v


class _Base(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)


# ---------- Ansprechpartner ----------


class ContactIn(_Base):
    salutation: str | None = Field(None, max_length=50)
    first_name: str | None = Field(None, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    position: str | None = Field(None, max_length=100)
    department: str | None = Field(None, max_length=100)
    email: EmailStr | None = None
    phone: str | None = Field(None, max_length=50)
    mobile: str | None = Field(None, max_length=50)
    is_primary: bool = False
    notes: str | None = None
    custom: dict[str, Any] = Field(default_factory=dict)

    @field_validator("email", mode="before")
    @classmethod
    def _empty_email(cls, v):
        return _clean(v) if isinstance(v, str) else v


class ContactPatch(_Base):
    salutation: str | None = Field(None, max_length=50)
    first_name: str | None = Field(None, max_length=100)
    last_name: str | None = Field(None, min_length=1, max_length=100)
    position: str | None = Field(None, max_length=100)
    department: str | None = Field(None, max_length=100)
    email: EmailStr | None = None
    phone: str | None = Field(None, max_length=50)
    mobile: str | None = Field(None, max_length=50)
    is_primary: bool | None = None
    notes: str | None = None
    # Je Schlüssel übernommen, null entfernt einen Wert
    custom: dict[str, Any] | None = None

    @field_validator("email", mode="before")
    @classmethod
    def _empty_email(cls, v):
        return _clean(v) if isinstance(v, str) else v


class ContactOut(_Base):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    salutation: str | None
    first_name: str | None
    last_name: str
    position: str | None
    department: str | None
    email: str | None
    phone: str | None
    mobile: str | None
    is_primary: bool
    notes: str | None
    custom: dict


# ---------- Adressen ----------


class AddressIn(_Base):
    kind: AddressKind = "billing"
    street: str = Field(min_length=1, max_length=200)
    street2: str | None = Field(None, max_length=200)
    postal_code: str = Field(min_length=1, max_length=20)
    city: str = Field(min_length=1, max_length=100)
    country: str = Field("DE", pattern=r"^[A-Z]{2}$")
    is_default: bool = False

    @model_validator(mode="after")
    def _de_postal_code(self) -> Self:
        if self.country == "DE" and not re.fullmatch(r"\d{5}", self.postal_code):
            raise ValueError("Deutsche Postleitzahl muss fünfstellig sein")
        return self


class AddressPatch(_Base):
    kind: AddressKind | None = None
    street: str | None = Field(None, min_length=1, max_length=200)
    street2: str | None = Field(None, max_length=200)
    postal_code: str | None = Field(None, min_length=1, max_length=20)
    city: str | None = Field(None, min_length=1, max_length=100)
    country: str | None = Field(None, pattern=r"^[A-Z]{2}$")
    is_default: bool | None = None


class AddressOut(_Base):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    kind: AddressKind
    street: str
    street2: str | None
    postal_code: str
    city: str
    country: str
    is_default: bool


# ---------- Bankverbindungen ----------


def _check_iban(v: str | None) -> str | None:
    if v is None:
        return None
    v = normalize_iban(v)
    if not iban_valid(v):
        raise ValueError("IBAN ist ungültig (Prüfziffer oder Länge)")
    return v


def _check_bic(v: str | None) -> str | None:
    v = normalize_bic(v)
    if v is not None and not bic_valid(v):
        raise ValueError("BIC muss 8 oder 11 Zeichen haben, z. B. COBADEFFXXX")
    return v


class _BankAccountFields(_Base):
    bic: str | None = Field(None, max_length=14)
    holder: str | None = Field(None, max_length=140)
    note: str | None = Field(None, max_length=200)

    _bic = field_validator("bic")(classmethod(lambda cls, v: _check_bic(v)))
    _text = field_validator("holder", "note")(classmethod(lambda cls, v: _clean(v)))


class BankAccountIn(_BankAccountFields):
    iban: str = Field(min_length=1, max_length=42)

    _iban = field_validator("iban")(classmethod(lambda cls, v: _check_iban(v)))


class BankAccountPatch(_BankAccountFields):
    iban: str | None = Field(None, min_length=1, max_length=42)

    _iban = field_validator("iban")(classmethod(lambda cls, v: _check_iban(v)))


class BankAccountOut(_Base):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    iban: str
    bic: str | None
    holder: str | None
    note: str | None


# ---------- Parteien ----------


class _PartyFields(_Base):
    company_name: str | None = Field(None, max_length=200)
    legal_form: str | None = Field(None, max_length=50)
    salutation: str | None = Field(None, max_length=50)
    first_name: str | None = Field(None, max_length=100)
    last_name: str | None = Field(None, max_length=100)
    email: EmailStr | None = None
    phone: str | None = Field(None, max_length=50)
    website: str | None = Field(None, max_length=200)
    vat_id: str | None = None
    tax_number: str | None = Field(None, max_length=30)
    leitweg_id: str | None = Field(None, max_length=50)
    invoice_email: EmailStr | None = None
    notes: str | None = None

    @field_validator("email", "invoice_email", mode="before")
    @classmethod
    def _empty_email(cls, v):
        return _clean(v) if isinstance(v, str) else v

    @field_validator("website")
    @classmethod
    def _website(cls, v):
        return web_address(v, 200) if v else None

    @field_validator("vat_id", mode="before")
    @classmethod
    def _vat(cls, v):
        return normalize_vat_id(v) if isinstance(v, str) else v

    @field_validator("tags", mode="before", check_fields=False)
    @classmethod
    def _tags(cls, v):
        if isinstance(v, list):
            seen: list[str] = []
            for t in v:
                t = str(t).strip()
                if t and t not in seen:
                    seen.append(t)
            return seen
        return v


def check_names(kind: str, company_name: str | None, last_name: str | None) -> None:
    if kind in ("company", "sole_trader") and not company_name:
        raise ValueError("Firmenname ist Pflicht für Firmen und Einzelunternehmer")
    if kind == "person" and not last_name:
        raise ValueError("Nachname ist Pflicht für Privatpersonen")


class PartyCreate(_PartyFields):
    kind: PartyKind
    # Leer lassen für die nächste freie Nummer; beim Import (z. B. aus Dolibarr) die alte Nummer
    number: str | None = Field(None, max_length=32)
    is_customer: bool = True
    is_supplier: bool = False
    is_prospect: bool = False
    no_marketing: bool = False
    # Belege ohne Umsatzsteuer, der Kunde schuldet sie (§ 13b UStG, seit 0.96)
    reverse_charge: bool = False
    invoice_format: InvoiceFormat = "standard"
    payment_terms_days: int = Field(14, ge=0, le=365)
    # Skonto: beides oder nichts (nichts = Standard der Rechnungen)
    skonto_percent: Decimal | None = Field(None, gt=0, lt=100, decimal_places=2)
    skonto_days: int | None = Field(None, ge=1, le=365)
    tags: list[str] = Field(default_factory=list)
    custom: dict[str, Any] = Field(default_factory=dict)
    contacts: list[ContactIn] = Field(default_factory=list)
    addresses: list[AddressIn] = Field(default_factory=list)
    # Bankverbindungen gleich beim Anlegen (seit 0.58); gleiche IBAN nur einmal
    bank_accounts: list[BankAccountIn] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def _names(self) -> Self:
        check_names(self.kind, self.company_name, self.last_name)
        return self


class PartyPatch(_PartyFields):
    kind: PartyKind | None = None
    is_customer: bool | None = None
    is_supplier: bool | None = None
    is_prospect: bool | None = None
    no_marketing: bool | None = None
    reverse_charge: bool | None = None
    invoice_format: InvoiceFormat | None = None
    payment_terms_days: int | None = Field(None, ge=0, le=365)
    skonto_percent: Decimal | None = Field(None, gt=0, lt=100, decimal_places=2)
    skonto_days: int | None = Field(None, ge=1, le=365)
    tags: list[str] | None = None
    # Je Schlüssel übernommen, null entfernt einen Wert
    custom: dict[str, Any] | None = None
    archived: bool | None = None


class PartyListItem(_Base):
    id: uuid.UUID
    number: str
    kind: PartyKind
    display_name: str
    is_customer: bool
    is_supplier: bool
    is_prospect: bool
    email: str | None
    phone: str | None
    city: str | None
    primary_contact: str | None
    archived: bool
    locked: bool = False
    no_marketing: bool = False


class PartyList(_Base):
    items: list[PartyListItem]
    total: int
    limit: int
    offset: int


class VatCheckOut(_Base):
    """Auskunft des Bundeszentralamts für Steuern zu einer USt-IdNr. (seit 0.98)."""

    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    vat_id: str
    valid: bool
    status: str
    message: str
    company_name: str | None
    street: str | None
    postal_code: str | None
    city: str | None
    name_result: str | None
    street_result: str | None
    postal_code_result: str | None
    city_result: str | None
    checked_at: datetime


class PartyOut(_Base):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    number: str
    kind: PartyKind
    display_name: str
    company_name: str | None
    legal_form: str | None
    salutation: str | None
    first_name: str | None
    last_name: str | None
    is_customer: bool
    is_supplier: bool
    is_prospect: bool
    email: str | None
    phone: str | None
    website: str | None
    vat_id: str | None
    tax_number: str | None
    leitweg_id: str | None
    invoice_email: str | None
    invoice_format: InvoiceFormat
    payment_terms_days: int
    skonto_percent: Decimal | None
    skonto_days: int | None
    tags: list[str]
    notes: str | None
    custom: dict
    no_marketing: bool
    reverse_charge: bool
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None
    locked_at: datetime | None
    locked_until: date | None
    contacts: list[ContactOut]
    addresses: list[AddressOut]
    bank_accounts: list[BankAccountOut]
    vat_check: VatCheckOut | None  # letzte Prüfung der heutigen USt-IdNr. (seit 0.98)


def skonto_errors(
    percent: Decimal | None, days: int | None, terms_days: int
) -> list[tuple[tuple, str]]:
    """Skonto des Kunden prüfen: Satz und Frist gemeinsam, Frist kürzer als das Zahlungsziel."""
    if percent is None and days is None:
        return []
    if percent is None:
        return [(("body", "skonto_percent"), "Skontosatz fehlt (oder Frist leeren)")]
    if days is None:
        return [(("body", "skonto_days"), "Skontofrist fehlt (oder Satz leeren)")]
    if days >= terms_days:
        return [
            (
                ("body", "skonto_days"),
                f"Skontofrist muss kürzer sein als das Zahlungsziel ({terms_days} Tage)",
            )
        ]
    return []
