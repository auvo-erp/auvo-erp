"""API-Schemas für Aufträge. Beträge gehen als Text hinaus (Decimal)."""

import re
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from auvo_erp import core_api
from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints,
)

LineKind = Literal["item", "free", "text", "heading", "subtotal"]
TextKind = Literal["intro", "closing", "line"]
DocumentKind = Literal["confirmation", "delivery_note"]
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
    # vorhandene Position ändern statt neu anlegen (seit 0.84); nötig, sobald etwas geliefert ist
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
    delivered: Decimal = Decimal(0)  # laut Lieferscheinen (seit 0.84)
    invoiced: Decimal = Decimal(0)  # laut Teilrechnungen (seit 0.100)


# ---------- Aufträge ----------


class OrderCreate(_Base):
    party_id: uuid.UUID
    contact_id: uuid.UUID | None = None
    delivery_address: _text(1000) = None
    order_date: date | None = None
    delivery_date: date | None = None
    customer_reference: _text(100) = None
    subject: _text(200) = None
    intro: _text(10000) = None
    closing: _text(10000) = None
    discount_percent: Percent = Decimal(0)
    # ohne Umsatzsteuer (seit 0.96); weglassen: Vorgabe des Kunden, null = mit Umsatzsteuer
    tax_case: core_api.TaxCase | None = None
    tax_reason: _text(200) = None
    notes: _text(10000) = None
    folder: _text(500) = None
    custom: dict[str, Any] = Field(default_factory=dict)
    lines: list[LineIn] = Field(default_factory=list, max_length=500)


class OrderPatch(_Base):
    """Bis „Erledigt“ bzw. „Storniert“; Kunde nur im Entwurf. `lines` ersetzt alle Positionen."""

    party_id: uuid.UUID | None = None
    contact_id: uuid.UUID | None = None
    delivery_address: _text(1000) = None
    order_date: date | None = None
    delivery_date: date | None = None
    customer_reference: _text(100) = None
    subject: _text(200) = None
    intro: _text(10000) = None
    closing: _text(10000) = None
    discount_percent: Percent | None = None
    # ohne Umsatzsteuer (seit 0.96); null = mit Umsatzsteuer
    tax_case: core_api.TaxCase | None = None
    tax_reason: _text(200) = None
    notes: _text(10000) = None
    folder: _text(500) = None
    custom: dict[str, Any] | None = None
    lines: list[LineIn] | None = Field(None, max_length=500)


class VatOut(BaseModel):
    rate: Decimal
    net: Decimal
    vat: Decimal
    gross: Decimal


class DeliveredOut(_Out):
    name: str | None
    quantity: Decimal
    unit: str | None


class DocumentOut(_Out):
    id: uuid.UUID
    kind: str
    revision: int
    created_at: datetime
    sent_at: datetime | None
    # Lieferscheine ab 0.84
    number: str | None = None
    delivery_date: date | None = None
    cancelled_at: datetime | None = None
    lines: list[DeliveredOut] = Field(default_factory=list)


class OrderListItem(_Out):
    id: uuid.UUID
    number: str | None
    status: str
    party_id: uuid.UUID
    party_name: str = ""
    order_date: date
    delivery_date: date | None
    customer_reference: str | None
    subject: str | None
    total_gross: Decimal
    invoiced_at: datetime | None
    partly_invoiced: bool = False  # Teilrechnungen, Rest noch offen (seit 0.100)


class OrderList(BaseModel):
    items: list[OrderListItem]
    total: int
    limit: int
    offset: int


class PartyOrderSummary(BaseModel):
    """Für die Karte in der Kundenakte (seit 0.2). Aktiv = bestätigt oder in Arbeit,
    verspätet = aktiv mit Liefertermin vor heute, nicht abgerechnet = erledigt ohne Rechnung
    (bei Teilrechnungen zählt nur der Rest)."""

    active_count: int
    active_net: Decimal
    late_count: int
    uninvoiced_count: int
    uninvoiced_net: Decimal


class DashboardOrder(BaseModel):
    """Auftrag im Widget „Aufträge“ (seit 0.4)."""

    id: uuid.UUID
    number: str | None
    status: str
    party_id: uuid.UUID
    party_name: str
    subject: str | None
    total_net: Decimal
    delivery_date: date | None
    # Tage bis zum Liefertermin; negativ = verspätet
    days_to_delivery: int | None
    done_on: date | None


class DashboardOrders(PartyOrderSummary):
    """Widget „Aufträge“: Summen über alle Kunden und die gewählte Liste."""

    list: Literal["uninvoiced", "delivery"]
    items: list[DashboardOrder]


class OrderOut(_Out):
    id: uuid.UUID
    number: str | None
    status: str
    party_id: uuid.UUID
    party_name: str = ""
    contact_id: uuid.UUID | None
    delivery_address: str | None
    order_date: date
    delivery_date: date | None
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
    small_business: bool
    tax_case: str | None
    tax_reason: str | None
    notes: str | None
    folder: str | None
    custom: dict
    quote_id: uuid.UUID | None
    quote_number: str | None
    invoiced_at: datetime | None
    partly_invoiced: bool = False  # Teilrechnungen, Rest noch offen (seit 0.100)
    confirmed_at: datetime | None
    done_at: datetime | None
    cancelled_at: datetime | None
    sent_at: datetime | None
    created_at: datetime
    updated_at: datetime
    lines: list[LineOut]
    documents: list[DocumentOut] = Field(default_factory=list)
    # Auftrag seit der letzten Auftragsbestätigung geändert (neue Fassung fällig)
    changed_since_confirmation: bool = False
    # Lieferstand; legacy: Lieferschein von vor 0.84, steht für den ganzen Auftrag
    delivery_state: Literal["none", "partial", "full", "legacy"] = "none"
    rest: Literal["delivered", "dropped"] | None = None
    # Freigabe, neueste Fassung (seit 0.85)
    approval: Literal["waiting", "approved", "changes"] | None = None
    # Hinweise anderer Module zur eben ausgeführten Aktion (seit 0.5), z. B. vom Lager
    warnings: list[str] = Field(default_factory=list)


class StatusIn(BaseModel):
    status: Literal["confirmed", "in_progress", "done", "cancelled"]
    # bei „done“ nach einer Teillieferung: gilt der Rest als geliefert oder entfällt er?
    rest: Literal["delivered", "dropped"] | None = None


class DeliverIn(BaseModel):
    line_id: uuid.UUID
    quantity: Quantity


class DocumentIn(BaseModel):
    kind: DocumentKind
    # nur Lieferschein; ohne Positionen: alles, was noch offen ist
    lines: list[DeliverIn] | None = Field(None, max_length=500)
    delivery_date: date | None = None


class SendIn(_Base):
    to: list[EmailStr] = Field(min_length=1, max_length=20)
    cc: list[EmailStr] = Field(default_factory=list, max_length=20)
    bcc_me: bool = True
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=20000)


# ---------- Versand (seit 0.89) ----------

Weight = Annotated[Decimal, Field(gt=0, le=1000, max_digits=7, decimal_places=3)]
Euro = Annotated[Decimal, Field(ge=0, le=100000, max_digits=8, decimal_places=2)]


def _tracking_url(value: str | None) -> str | None:
    if value is None:
        return None
    # die Adresse steht später in Mails und im Kundenportal
    if not value.startswith("https://") or "{nummer}" not in value or re.search(r"\s", value):
        raise ValueError("Adresse mit https:// und {nummer} an der Stelle der Sendungsnummer")
    return value


class MethodIn(_Base):
    name: str = Field(min_length=1, max_length=80)
    carrier: _text(40) = None
    dimensions: _text(80) = None
    max_weight: Weight | None = None
    price: Euro | None = None
    liability: Euro | None = None
    tracking_url: Annotated[_text(300), AfterValidator(_tracking_url)] = None
    pickup: bool = False


class MethodPatch(MethodIn):
    name: str | None = Field(None, min_length=1, max_length=80)
    pickup: bool | None = None
    archived: bool | None = None


class MethodOut(_Out):
    id: uuid.UUID
    name: str
    carrier: str | None
    dimensions: str | None
    max_weight: Decimal | None
    price: Decimal | None
    liability: Decimal | None
    tracking_url: str | None
    pickup: bool
    option_code: str | None  # Versandart von Sendcloud (seit 0.90)
    contract_id: int | None
    archived_at: datetime | None


class ShipmentPatch(_Base):
    method_id: uuid.UUID | None = None
    shipped_on: date | None = None
    tracking_number: _text(80) = None
    weight: Weight | None = None
    cost: Euro | None = None
    note: _text(500) = None


class ShipmentIn(ShipmentPatch):
    document_id: uuid.UUID
    method_id: uuid.UUID


class ShipmentOut(BaseModel):
    id: uuid.UUID
    document_id: uuid.UUID
    document_number: str | None  # None bei Lieferscheinen von vor 0.84
    document_cancelled: bool
    method_id: uuid.UUID
    method_name: str
    carrier: str | None
    pickup: bool
    shipped_on: date
    tracking_number: str | None
    tracking_url: str | None
    weight: Decimal | None
    cost: Decimal | None
    note: str | None
    has_label: bool
    # Label über Sendcloud: None = selbst gekauft, pending | bought | cancelling | cancelled
    label_state: str | None
    sent_at: datetime | None


class Recipient(_Base):
    """Empfänger auf dem Label, innerhalb Deutschlands."""

    name: str = Field(min_length=1, max_length=100)
    contact: _text(100) = None
    street: str = Field(min_length=1, max_length=150)
    extra: _text(150) = None
    postal_code: str = Field(pattern=r"^\d{5}$")
    city: str = Field(min_length=1, max_length=100)
    email: _text(255) = None
    phone: _text(40) = None


class OrderShipments(BaseModel):
    address: list[str]  # Zeilen der Lieferanschrift
    recipient: Recipient | None  # daraus für ein Label; None, wenn nicht eindeutig
    sendcloud: bool  # Zugang ist eingerichtet
    items: list[ShipmentOut]


class ShipmentHit(ShipmentOut):
    order_id: uuid.UUID
    order_number: str | None
    party_name: str


class ShipmentMonth(BaseModel):
    month: str  # 2027-01
    count: int
    cost: Decimal


class ShipmentList(BaseModel):
    items: list[ShipmentHit]
    total: int
    months: list[ShipmentMonth]  # letzte zwölf Monate mit Sendungen, neueste zuerst


class ShipmentMail(SendIn):
    shipment_ids: list[uuid.UUID] = Field(min_length=1, max_length=50)
    attach_delivery_note: bool = False


# Labels über Sendcloud (seit 0.90)

Centimeter = Annotated[Decimal, Field(gt=0, le=300, max_digits=5, decimal_places=1)]


class AccountIn(_Base):
    public_key: str = Field(min_length=1, max_length=100, pattern=r"^[^\s:]+$")
    secret_key: str = Field(min_length=1, max_length=200, pattern=r"^\S+$")


class AccountOut(BaseModel):
    connected: bool
    public_key: str | None


class OptionKey(BaseModel):
    code: str = Field(min_length=1, max_length=300)
    contract_id: int | None = None


class OptionsIn(BaseModel):
    options: list[OptionKey] = Field(min_length=1, max_length=50)


class OptionOut(OptionKey):
    name: str
    carrier: str
    contract_name: str | None
    max_weight: Decimal | None
    dimensions: str | None
    test: bool  # kostenloses Testlabel
    added: bool


class LabelIn(_Base):
    document_id: uuid.UUID
    method_id: uuid.UUID
    recipient: Recipient
    weight: Weight
    length: Centimeter | None = None
    width: Centimeter | None = None
    height: Centimeter | None = None


class LabelQuote(BaseModel):
    purchase_id: uuid.UUID  # gehört in den Kauf
    price: Decimal | None  # netto; None, wenn im Konto kein Preis hinterlegt ist
    price_gross: Decimal | None  # mit 19 % Umsatzsteuer
    surcharges: Decimal  # geschätzte Zuschläge, netto
    needs: list[str]


class LabelBuy(LabelIn):
    purchase_id: uuid.UUID
    price: Euro | None  # bestätigter Nettopreis
    shipped_on: date | None = None
    note: _text(500) = None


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


class QuoteHit(BaseModel):
    """Angebot eines Kunden, aus dem ein Auftrag entstehen kann (Modul Angebote)."""

    id: uuid.UUID
    number: str | None
    status: str
    quote_date: date
    subject: str | None
    total_gross: Decimal
    order_id: uuid.UUID | None = None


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


# ---------- Dateien (seit 0.83) ----------

FileKind = Literal["print", "approval", "photo", "other"]


class FileOut(_Out):
    id: uuid.UUID
    kind: FileKind
    filename: str
    content_type: str  # aus dem Inhalt erkannt; Vorschau nur für PDF, PNG und JPEG
    size: int
    note: str | None
    created_at: datetime


class FilePatch(_Base):
    kind: FileKind | None = None
    note: _text(500) = None


ApprovalStatus = Literal["waiting", "approved", "changes", "withdrawn"]


class ApprovalMail(SendIn):
    """Text der Mail; `{link}` steht für die Adresse im Kundenportal."""


class ApprovalAnswer(_Base):
    """Antwort, die den Betrieb anders erreicht hat (Telefon, Mail, Laden)."""

    status: Literal["approved", "changes"]
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
    comment: _text(4000) = None


class ApprovalIn(_Base):
    file_ids: list[uuid.UUID] = Field(min_length=1, max_length=20)
    message: _text(4000) = None  # steht über den Dateien im Portal
    # genau eins davon: über das Portal senden oder die Antwort gleich eintragen
    mail: ApprovalMail | None = None
    answer: ApprovalAnswer | None = None


class ApprovalFileOut(_Out):
    order_file_id: uuid.UUID | None  # None: Datei wurde gelöscht
    filename: str
    sha256: str


class ApprovalOut(_Out):
    id: uuid.UUID
    version: int
    status: ApprovalStatus
    message: str | None
    sent_to: str | None
    created_at: datetime
    opened_at: datetime | None = None  # vom Kunden zuletzt geöffnet
    answered_at: datetime | None
    answered_name: str | None
    comment: str | None
    via_portal: bool
    files: list[ApprovalFileOut]


class ApprovalsOut(BaseModel):
    label: str  # Bezeichnung aus den Einstellungen, z. B. „Druckfreigabe“
    portal: bool  # Kundenportal eingerichtet: Versand möglich
    items: list[ApprovalOut]  # neueste Fassung zuerst


class InboxFile(BaseModel):
    attachment_id: uuid.UUID
    filename: str
    size: int
    order_ids: list[uuid.UUID]  # hängt schon an diesen Aufträgen


class InboxOrder(_Out):
    id: uuid.UUID
    number: str | None
    subject: str | None
    order_date: date


class InboxOut(BaseModel):
    files: list[InboxFile]
    orders: list[InboxOrder]


class InboxIn(BaseModel):
    attachment_id: uuid.UUID
    order_id: uuid.UUID
    kind: FileKind = "print"
