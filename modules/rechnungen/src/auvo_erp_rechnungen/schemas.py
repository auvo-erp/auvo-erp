"""API-Schemas für Rechnungen. Beträge gehen als Text hinaus (Decimal)."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from auvo_erp import core_api
from pydantic import BaseModel, BeforeValidator, ConfigDict, EmailStr, Field

LineKind = Literal["item", "free", "text", "heading", "subtotal"]
TextKind = Literal["intro", "closing", "line"]
# credit_note: Rechnungskorrektur (negative Beträge), aus einer Rechnung oder frei
InvoiceKind = Literal["invoice", "advance", "final", "credit_note"]
OrderInvoiceKind = Literal["invoice", "advance", "final", "partial"]
PaymentMethod = Literal["transfer", "cash", "card", "paypal", "other"]
# Restbetrag ausbuchen (seit 0.4)
WriteOffReason = Literal["skonto", "bad_debt", "write_off"]
# E-Rechnung (seit 0.8): Format je Rechnung, null = wie beim Kunden
EInvoiceFormat = Literal["pdf", "zugferd", "xrechnung"]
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
    # Länge nur am Text prüfen: als Einschränkung der Union scheitert sie an null
    return Annotated[Annotated[str, Field(max_length=max_length)] | None, BeforeValidator(_clean)]


class _Base(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------- Positionen ----------


class LineIn(_Base):
    # gespeicherte Position (seit 0.100): behält in Teilrechnungen den Bezug zum Auftrag
    id: uuid.UUID | None = None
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
    total_gross: Decimal | None


# ---------- Rechnungen ----------


class InvoiceCreate(_Base):
    kind: InvoiceKind = "invoice"
    party_id: uuid.UUID
    contact_id: uuid.UUID | None = None
    invoice_date: date | None = None
    # leer: Rechnungsdatum
    service_date: date | None = None
    service_date_end: date | None = None
    # leer: aus dem Kunden; Fälligkeit leer: Rechnungsdatum + Zahlungsziel
    payment_terms_days: int | None = Field(None, ge=0, le=365)
    due_date: date | None = None
    # Skonto (seit 0.4); beim Anlegen weglassen = vom Kunden bzw. Standard, null = keiner
    skonto_percent: Annotated[Decimal, Field(gt=0, lt=100, decimal_places=2)] | None = None
    skonto_days: int | None = Field(None, ge=1, le=365)
    customer_reference: _text(100) = None
    # E-Rechnung (seit 0.8): Format (null = wie beim Kunden), abweichende Leitweg-ID
    einvoice_format: EInvoiceFormat | None = None
    leitweg_id: _text(50) = None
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
    # Schlussrechnung: abzuziehende Abschlagsrechnungen
    advance_ids: list[uuid.UUID] = Field(default_factory=list, max_length=50)


class InvoicePatch(_Base):
    """Nur Entwürfe; Notizen immer. `lines` und `advance_ids` ersetzen alles Bisherige."""

    party_id: uuid.UUID | None = None
    contact_id: uuid.UUID | None = None
    invoice_date: date | None = None
    service_date: date | None = None
    service_date_end: date | None = None
    payment_terms_days: int | None = Field(None, ge=0, le=365)
    due_date: date | None = None
    # Skonto (seit 0.4); beim Anlegen weglassen = vom Kunden bzw. Standard, null = keiner
    skonto_percent: Annotated[Decimal, Field(gt=0, lt=100, decimal_places=2)] | None = None
    skonto_days: int | None = Field(None, ge=1, le=365)
    customer_reference: _text(100) = None
    # E-Rechnung (seit 0.8): Format (null = wie beim Kunden), abweichende Leitweg-ID
    einvoice_format: EInvoiceFormat | None = None
    leitweg_id: _text(50) = None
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
    advance_ids: list[uuid.UUID] | None = Field(None, max_length=50)


class FromOrderIn(BaseModel):
    """Rechnung (alle Positionen), Abschlag (Prozent der Auftragssumme) oder Schlussrechnung
    (alle Positionen, festgeschriebene Abschläge des Auftrags werden abgezogen)."""

    kind: OrderInvoiceKind = "invoice"
    advance_percent: Annotated[Decimal, Field(gt=0, le=100, decimal_places=2)] | None = None
    # Teilrechnung (seit 0.100): Mengen je Position des Auftrags; leer: Geliefertes
    lines: list["PartialLineIn"] | None = Field(None, max_length=500)


class PartialLineIn(BaseModel):
    line_id: uuid.UUID
    quantity: Quantity


class PartialLineOut(BaseModel):
    line_id: uuid.UUID
    name: str | None
    unit: str | None
    ordered: Decimal
    delivered: Decimal
    billed: Decimal  # samt Entwürfen
    open: Decimal
    suggested: Decimal


class PartialState(BaseModel):
    """Teilrechnungen zu einem Auftrag (seit 0.100), für die Auswahl vor dem Anlegen."""

    allowed: bool  # laut Einstellung oder weil es schon welche gibt
    started: bool
    problem: str | None
    lines: list[PartialLineOut]


class VatOut(BaseModel):
    rate: Decimal
    net: Decimal
    vat: Decimal
    gross: Decimal


class DeductionOut(_Out):
    advance_id: uuid.UUID
    advance_number: str
    advance_date: date
    gross: Decimal
    net: Decimal
    vat: Decimal


class PaymentIn(_Base):
    paid_on: date
    amount: Annotated[Decimal, Field(ge=-(10**10), le=10**10, decimal_places=2)]
    method: PaymentMethod = "transfer"
    note: _text(200) = None
    # danach verbleibenden Rest gleich ausbuchen, z. B. Skonto (seit 0.4)
    write_off_rest: WriteOffReason | None = None


class WriteOffIn(_Base):
    """Restbetrag ausbuchen: Skonto, Forderungsausfall oder Sonstiges (Notiz Pflicht)."""

    booked_on: date | None = None  # leer: heute
    reason: WriteOffReason
    note: _text(200) = None


class PaymentOut(_Out):
    id: uuid.UUID
    paid_on: date
    amount: Decimal
    method: str
    note: str | None
    # Verrechnung: der andere Beleg
    related_invoice_id: uuid.UUID | None = None
    # Herkunft (seit 0.5), z. B. "bank" für Zahlungen aus dem Kontoauszug
    source: str | None = None
    created_at: datetime


class CreditRef(BaseModel):
    """Rechnungskorrektur zu einer Rechnung."""

    id: uuid.UUID
    number: str | None
    status: str
    invoice_date: date
    total_gross: Decimal


class DunningRef(BaseModel):
    """Mahnung zu einer Rechnung (Verlauf in der Rechnung)."""

    id: uuid.UUID
    number: str | None
    status: str
    level: int
    level_name: str
    dunning_date: date


class InvoiceListItem(_Out):
    id: uuid.UUID
    number: str | None
    kind: str
    status: str
    party_id: uuid.UUID
    party_name: str = ""
    invoice_date: date
    due_date: date
    subject: str | None
    customer_reference: str | None
    order_number: str | None
    partial: bool = False
    total_gross: Decimal
    amount_due: Decimal
    paid_amount: Decimal
    overdue: bool = False
    dunning_level: int = 0
    dunning_block: str | None = None
    sent_at: datetime | None


class InvoiceList(BaseModel):
    items: list[InvoiceListItem]
    total: int
    limit: int
    offset: int
    # Summe der offenen Beträge (offen und teilweise bezahlt) im gewählten Filter
    open_total: Decimal
    # Rechnungen, denen der Nachweis der steuerfreien Lieferung fehlt (alle, ohne Filter)
    proofs_missing: int = 0


class YearRevenue(BaseModel):
    year: int
    net: Decimal


class OpenInvoice(BaseModel):
    """Offene Rechnung im Widget „Offene Rechnungen“ (seit 0.10)."""

    id: uuid.UUID
    number: str | None
    party_id: uuid.UUID
    party_name: str
    due_date: date
    rest: Decimal
    # Tage seit Fälligkeit; 0 oder negativ = noch nicht fällig
    days_overdue: int


class DashboardOpen(BaseModel):
    open_total: Decimal
    open_count: int
    overdue_total: Decimal
    overdue_count: int
    items: list[OpenInvoice]


class MonthRevenue(BaseModel):
    year: int
    month: int
    net: Decimal


class DashboardRevenue(BaseModel):
    """Umsatz netto nach Rechnungsdatum im Zeitraum und im Vorjahreszeitraum (seit 0.10)."""

    period: str
    date_from: date
    date_to: date
    net: Decimal
    previous_from: date
    previous_to: date
    previous_net: Decimal
    months: list[MonthRevenue]


class SlowestInvoice(BaseModel):
    id: uuid.UUID
    number: str | None
    days: int


class LastDunning(BaseModel):
    id: uuid.UUID
    number: str | None
    level: int
    level_name: str
    dunning_date: date


class PartySummary(BaseModel):
    """Für die Karte und die Kennzahlen in der Kundenakte (seit 0.6, erweitert 0.7)."""

    open_total: Decimal
    open_count: int
    overdue_total: Decimal
    overdue_count: int
    # Rechnungen mit Mahnsperre, die noch offen sind
    blocked_count: int
    # Umsatz netto je Rechnungsjahr: dieses Jahr zuerst, dann die 4 Jahre davor (seit 0.7)
    revenue: list[YearRevenue]
    # Zahlungsverhalten der letzten 24 Monate (seit 0.7): nur vollständig bezahlte Rechnungen
    paid_count: int = 0
    # Median der Tage vom Rechnungsdatum bis zum letzten Geldeingang
    payment_days_median: int | None = None
    on_time_percent: int | None = None
    # Rechnung mit der längsten Zahlungsdauer (zum Nachprüfen)
    slowest_invoice: SlowestInvoice | None = None
    last_dunning: LastDunning | None = None


class InvoiceOut(_Out):
    id: uuid.UUID
    number: str | None
    kind: str
    status: str
    party_id: uuid.UUID
    party_name: str = ""
    contact_id: uuid.UUID | None
    invoice_date: date
    service_date: date
    service_date_end: date | None
    payment_terms_days: int
    due_date: date
    skonto_percent: Decimal | None = None
    skonto_days: int | None = None
    # berechnet: Skontobetrag vom offenen Betrag und letzter Tag mit Skonto
    skonto_amount: Decimal | None = None
    skonto_until: date | None = None
    customer_reference: str | None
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
    deducted_gross: Decimal
    amount_due: Decimal
    paid_amount: Decimal
    overdue: bool = False
    small_business: bool
    tax_case: str | None
    tax_reason: str | None
    notes: str | None
    custom: dict
    order_id: uuid.UUID | None
    order_number: str | None
    partial: bool = False  # Teilrechnung (seit 0.100)
    cancels_id: uuid.UUID | None
    cancels_number: str | None = None
    # Storno-Beleg zu dieser Rechnung
    cancelled_by_id: uuid.UUID | None = None
    cancelled_by_number: str | None = None
    # Rechnungskorrekturen zu dieser Rechnung (seit 0.3)
    credit_notes: list["CreditRef"] = Field(default_factory=list)
    pdf_sha256: str | None
    legacy: bool
    finalized_at: datetime | None
    sent_at: datetime | None
    cancelled_at: datetime | None
    created_at: datetime
    updated_at: datetime
    # Mahnwesen (seit 0.2)
    dunning_level: int = 0
    last_dunned_at: date | None = None
    dunning_block: str | None = None
    dunnings: list["DunningRef"] = Field(default_factory=list)
    lines: list[LineOut]
    deductions: list[DeductionOut]
    payments: list[PaymentOut] = Field(default_factory=list)
    # E-Rechnung (seit 0.8)
    einvoice_format: str | None = None
    leitweg_id: str | None = None
    files: list["InvoiceFileOut"] = Field(default_factory=list)
    # Nachweise für steuerfreie Lieferungen (seit 0.98)
    proofs: list["ProofOut"] = Field(default_factory=list)
    proof_needed: bool = False


class ProofOut(_Out):
    id: uuid.UUID
    kind: str
    filename: str
    size: int
    created_at: datetime


class InvoiceFileOut(_Out):
    """Datei zur Rechnung aus einem anderen Modul (z. B. XRechnung, Prüfbericht)."""

    id: uuid.UUID
    source: str
    role: str
    label: str
    filename: str
    send: bool
    created_at: datetime


class EInvoiceCheck(BaseModel):
    """Ergebnis von „E-Rechnung prüfen“ (je aktivem Modul mit Haken)."""

    errors: list[str]
    warnings: list[str]
    summary: str | None


class SendIn(_Base):
    to: list[EmailStr] = Field(min_length=1, max_length=20)
    cc: list[EmailStr] = Field(default_factory=list, max_length=20)
    bcc_me: bool = True
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=20000)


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


class OrderHit(BaseModel):
    """Auftrag eines Kunden, aus dem eine Rechnung entstehen kann (Modul Aufträge)."""

    id: uuid.UUID
    number: str | None
    status: str
    order_date: date
    delivery_date: date | None
    subject: str | None
    total_gross: Decimal
    invoiced: bool


class AdvanceHit(BaseModel):
    """Festgeschriebene Abschlagsrechnung, die eine Schlussrechnung abziehen kann."""

    id: uuid.UUID
    number: str
    invoice_date: date
    order_number: str | None
    total_gross: Decimal
    total_net: Decimal
    total_vat: Decimal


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
    # aus den Firmendaten des Kerns (nur lesen)
    small_business: bool
    has_iban: bool


# ---------- Mahnwesen ----------


class DunningLevelIn(_Base):
    level: int = Field(ge=1, le=9)
    name: str = Field(min_length=1, max_length=100)
    days: int = Field(ge=0, le=365)
    deadline_days: int = Field(ge=0, le=365)
    fee: Annotated[Decimal, Field(ge=0, le=1000, decimal_places=2)] = Decimal(0)
    interest: bool = False
    flat_fee: bool = False
    intro: _text(10000) = None
    closing: _text(10000) = None


class DunningLevelOut(_Out):
    id: uuid.UUID
    level: int
    name: str
    days: int
    deadline_days: int
    fee: Decimal
    interest: bool
    flat_fee: bool
    intro: str | None
    closing: str | None


class BaseRateIn(BaseModel):
    valid_from: date
    rate: Annotated[Decimal, Field(ge=-20, le=20, decimal_places=2)]


class BaseRateOut(_Out):
    id: uuid.UUID
    valid_from: date
    rate: Decimal


class DunningItemOut(_Out):
    invoice_id: uuid.UUID
    invoice_number: str
    invoice_date: date
    due_date: date
    amount_due: Decimal
    paid_amount: Decimal
    open_amount: Decimal
    interest_from: date | None
    interest_days: int
    interest: Decimal
    flat_fee: Decimal


class ProposalGroup(BaseModel):
    """Vorschlag des Mahnlaufs: ein Kunde, eine Stufe, die fälligen Rechnungen."""

    party_id: uuid.UUID
    party_name: str
    level: int
    level_name: str
    consumer: bool
    items: list[DunningItemOut]
    open_total: Decimal
    interest_total: Decimal
    flat_fee_total: Decimal
    fee: Decimal
    total: Decimal


class DunningCreate(BaseModel):
    """Entwürfe aus dem Mahnlauf: die gewählten Rechnungen, je Kunde und Stufe eine Mahnung."""

    invoice_ids: list[uuid.UUID] = Field(min_length=1, max_length=500)
    dunning_date: date | None = None


class DunningPatch(_Base):
    """Nur Entwürfe; Notizen immer. `invoice_ids` ersetzt die Rechnungen."""

    contact_id: uuid.UUID | None = None
    deadline: date | None = None
    fee: Annotated[Decimal, Field(ge=0, le=1000, decimal_places=2)] | None = None
    intro: _text(10000) = None
    closing: _text(10000) = None
    notes: _text(10000) = None
    invoice_ids: list[uuid.UUID] | None = Field(None, min_length=1, max_length=500)


class DunningListItem(_Out):
    id: uuid.UUID
    number: str | None
    status: str
    party_id: uuid.UUID
    party_name: str = ""
    level: int
    level_name: str
    dunning_date: date
    deadline: date
    total: Decimal
    sent_at: datetime | None


class DunningList(BaseModel):
    items: list[DunningListItem]
    total: int
    limit: int
    offset: int


class DunningOut(_Out):
    id: uuid.UUID
    number: str | None
    status: str
    party_id: uuid.UUID
    party_name: str = ""
    contact_id: uuid.UUID | None
    level: int
    level_name: str
    dunning_date: date
    deadline: date
    intro: str | None
    closing: str | None
    open_total: Decimal
    interest_total: Decimal
    flat_fee_total: Decimal
    fee: Decimal
    total: Decimal
    consumer: bool
    notes: str | None
    pdf_sha256: str | None
    issued_at: datetime | None
    sent_at: datetime | None
    cancelled_at: datetime | None
    created_at: datetime
    updated_at: datetime
    items: list[DunningItemOut]


class DunningBlockIn(_Base):
    """Mahnsperre setzen (mit Grund) oder aufheben (null)."""

    reason: _text(200) = None
