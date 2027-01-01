"""API-Schemas für Angebote. Beträge gehen als Text hinaus (Decimal)."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from auvo_erp import core_api
from pydantic import BaseModel, BeforeValidator, ConfigDict, EmailStr, Field

LineKind = Literal["item", "free", "text", "heading", "subtotal"]
Status = Literal["draft", "open", "accepted", "declined", "replaced"]
TextKind = Literal["intro", "closing", "line"]
Unit = Literal["C62", "SET", "PR", "HUR", "DAY", "MTR", "MTK", "KGM", "LTR", "LS"]

Percent = Annotated[Decimal, Field(ge=0, le=100, decimal_places=2)]
Money = Annotated[Decimal, Field(ge=-(10**10), le=10**10, decimal_places=4)]
Quantity = Annotated[Decimal, Field(ge=-(10**9), le=10**9, decimal_places=3)]


def _clean(v: Any) -> Any:
    if isinstance(v, str):
        v = v.strip()
        return v or None
    return v


def _text(max_length: int):
    """Freitext; leer wird null."""
    # Länge nur am Text prüfen: als Einschränkung der Union scheitert sie an null (Serverfehler)
    return Annotated[Annotated[str, Field(max_length=max_length)] | None, BeforeValidator(_clean)]


class _Base(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------- Positionen ----------


class LineIn(_Base):
    kind: LineKind = "free"
    # Artikel: Angaben werden kopiert, fehlende aus dem Artikel ergänzt
    item_id: uuid.UUID | None = None
    name: _text(200) = None
    description: _text(10000) = None
    quantity: Quantity = Decimal(1)
    unit: Unit | None = None
    # leer bei Artikeln: Preis aus dem Artikel (mit Staffel)
    unit_price_gross: Money | None = None
    discount_percent: Percent = Decimal(0)
    tax_rate: Literal[0, 7, 19] | None = None
    # Leistung statt Ware (seit 0.96); leer: laut Artikel, sonst Ware
    is_service: bool | None = None
    # nach Kundenvorgabe angefertigt, kein Widerrufsrecht (seit 0.86)
    custom_made: bool = False


class LineOut(_Out):
    id: uuid.UUID
    position: int
    kind: str
    item_id: uuid.UUID | None
    item_number: str | None
    name: str | None
    description: str | None
    quantity: Decimal
    unit: str | None
    unit_price_gross: Decimal
    price_manual: bool
    discount_percent: Decimal
    tax_rate: Decimal
    is_service: bool
    custom_made: bool
    total_gross: Decimal | None


# ---------- Angebote ----------


class QuoteCreate(_Base):
    party_id: uuid.UUID
    contact_id: uuid.UUID | None = None
    quote_date: date | None = None
    # leer: Angebotsdatum plus Gültigkeit aus den Einstellungen
    valid_until: date | None = None
    subject: _text(200) = None
    intro: _text(10000) = None
    closing: _text(10000) = None
    discount_percent: Percent = Decimal(0)
    # ohne Umsatzsteuer (seit 0.96); weglassen: Vorgabe des Kunden, null = mit Umsatzsteuer
    tax_case: core_api.TaxCase | None = None
    tax_reason: _text(200) = None
    notes: _text(10000) = None
    custom: dict[str, Any] = Field(default_factory=dict)
    lines: list[LineIn] = Field(default_factory=list, max_length=500)


class QuotePatch(_Base):
    """Nur Entwürfe. `lines` ersetzt alle Positionen."""

    party_id: uuid.UUID | None = None
    contact_id: uuid.UUID | None = None
    quote_date: date | None = None
    valid_until: date | None = None
    subject: _text(200) = None
    intro: _text(10000) = None
    closing: _text(10000) = None
    discount_percent: Percent | None = None
    # ohne Umsatzsteuer (seit 0.96); null = mit Umsatzsteuer
    tax_case: core_api.TaxCase | None = None
    tax_reason: _text(200) = None
    notes: _text(10000) = None
    custom: dict[str, Any] | None = None
    lines: list[LineIn] | None = Field(None, max_length=500)


class VatOut(BaseModel):
    rate: Decimal
    net: Decimal
    vat: Decimal
    gross: Decimal


class QuoteListItem(_Out):
    id: uuid.UUID
    number: str | None
    status: str
    expired: bool = False
    version: int
    party_id: uuid.UUID
    party_name: str = ""
    quote_date: date
    valid_until: date
    subject: str | None
    total_gross: Decimal
    sent_at: datetime | None


class QuoteList(BaseModel):
    items: list[QuoteListItem]
    total: int
    limit: int
    offset: int


class PartyQuoteSummary(BaseModel):
    """Für die Karte in der Kundenakte (seit 0.3); entschieden = angenommen oder abgelehnt
    seit `since` (letzte 12 Monate, nach `decided_at`, sonst Angebotsdatum)."""

    open_count: int
    open_net: Decimal
    expired_count: int
    since: date
    accepted_count: int
    accepted_net: Decimal
    declined_count: int


class OpenQuote(BaseModel):
    """Offenes Angebot im Widget „Offene Angebote“ (seit 0.5)."""

    id: uuid.UUID
    number: str | None
    party_id: uuid.UUID
    party_name: str
    subject: str | None
    total_net: Decimal
    valid_until: date
    # Tage bis zum Ablauf; negativ = abgelaufen
    days_left: int


class DashboardQuotes(PartyQuoteSummary):
    """Widget „Offene Angebote“: Summen über alle Kunden und die nächsten Angebote."""

    items: list[OpenQuote]


class QuoteOut(_Out):
    id: uuid.UUID
    number: str | None
    status: str
    expired: bool = False
    version: int
    replaces_id: uuid.UUID | None
    replaced_by_id: uuid.UUID | None = None
    party_id: uuid.UUID
    party_name: str = ""
    contact_id: uuid.UUID | None
    quote_date: date
    valid_until: date
    subject: str | None
    intro: str | None
    closing: str | None
    discount_percent: Decimal
    lines_gross: Decimal = Decimal(0)
    discount_amount: Decimal = Decimal(0)
    total_gross: Decimal
    total_net: Decimal
    total_vat: Decimal
    vat_groups: list[VatOut] = Field(default_factory=list)
    small_business: bool
    tax_case: str | None
    tax_reason: str | None
    notes: str | None
    custom: dict
    has_pdf: bool = False
    finalized_at: datetime | None
    sent_at: datetime | None
    decided_at: datetime | None
    created_at: datetime
    updated_at: datetime
    lines: list[LineOut]


class StatusIn(BaseModel):
    status: Literal["accepted", "declined", "open"]


class CopyIn(BaseModel):
    # anderer Kunde für die Kopie (leer: derselbe)
    party_id: uuid.UUID | None = None


class SendIn(_Base):
    to: list[EmailStr] = Field(min_length=1, max_length=20)
    cc: list[EmailStr] = Field(default_factory=list, max_length=20)
    bcc_me: bool = True
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=20000)
    # mit Link zum Annehmen im Kundenportal (seit 0.86), `{link}` im Text steht dafür
    online: bool = False


class AnswerOut(_Out):
    status: Literal["accepted", "declined"]
    name: str
    comment: str | None
    consumer: bool
    answered_at: datetime


class OnlineOut(BaseModel):
    """Stand im Kundenportal (seit 0.86)."""

    ready: bool  # Portal eingerichtet
    consumer: bool  # Privatkunde
    gaps: list[str]  # was für Privatkunden noch fehlt
    sent_to: str | None
    sent_at: datetime | None
    opened_at: datetime | None
    answers: list[AnswerOut]  # neueste zuerst


class ItemHit(BaseModel):
    """Artikel für die Auswahl in einer Position (aus dem Modul Artikel)."""

    id: uuid.UUID
    number: str
    name: str
    description: str | None
    unit: str
    unit_label: str
    tax_rate: Decimal
    price_gross: Decimal


# ---------- Textbausteine und Einstellungen ----------


class TextIn(_Base):
    name: str = Field(min_length=1, max_length=100)
    kind: TextKind
    text: str = Field(min_length=1, max_length=10000)


class TextPatch(_Base):
    name: str | None = Field(None, min_length=1, max_length=100)
    kind: TextKind | None = None
    text: str | None = Field(None, min_length=1, max_length=10000)
    archived: bool | None = None


class TextOut(_Out):
    id: uuid.UUID
    name: str
    kind: str
    text: str
    archived_at: datetime | None


class SettingsOut(BaseModel):
    validity_days: int
    # aus den Firmendaten des Kerns (nur lesen)
    small_business: bool
