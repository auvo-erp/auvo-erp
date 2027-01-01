"""API-Schemas für Eingangsrechnungen. Beträge gehen als Text hinaus (Decimal)."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator

from .models import OWED_CASES

Kind = Literal["invoice", "credit_note"]
PaidWith = Literal["cash", "card", "paypal"]  # Kleinbelege (seit 0.66)
PaymentMethod = Literal["transfer", "cash", "card", "paypal", "other", "skonto"]
Unit = Literal["C62", "SET", "PR", "HUR", "DAY", "MTR", "MTK", "KGM", "LTR", "LS"]
ItemSource = Literal["manual", "number", "ean", "learned"]
AccountSource = Literal["manual", "item", "learned", "supplier", "default"]
Percent = Annotated[Decimal, Field(ge=0, le=100, decimal_places=2)]
Price = Annotated[Decimal, Field(ge=-(10**10), le=10**10, decimal_places=4)]
Quantity = Annotated[Decimal, Field(ge=-(10**9), le=10**9, decimal_places=4)]
Money = Annotated[Decimal, Field(ge=0, le=10**10, decimal_places=2)]


def _clean(v: Any) -> Any:
    if isinstance(v, str):
        v = v.strip()
        return v or None
    return v


def _text(max_length: int):
    """Freitext; leer wird null."""
    return Annotated[Annotated[str, Field(max_length=max_length)] | None, BeforeValidator(_clean)]


def _iban(v: Any) -> Any:
    if isinstance(v, str):
        v = "".join(v.split()).upper()
        return v or None
    return v


def _gtin(v: Any) -> Any:
    if v is None:
        return None
    v = str(v).replace(" ", "")
    return v if v.isdigit() and 8 <= len(v) <= 14 else None


# Kontonummer (Modul Buchhaltung); leer wird null
AccountNumber = Annotated[
    Annotated[str, Field(pattern=r"^\d{4,8}$")] | None, BeforeValidator(_clean)
]


TaxCase = Literal["eu_service", "eu_goods", "third_service", "domestic", "import", "none"]


def _case_rate(case: str | None, rate: int | None) -> int | None:
    """Deutscher Satz zur geschuldeten Steuer, ohne Angabe 19 %."""
    return (rate or 19) if case in OWED_CASES else None


class _Base(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class LineIn(_Base):
    name: Annotated[str, Field(min_length=1, max_length=300)]
    supplier_item_number: _text(60) = None
    quantity: Quantity = Decimal(1)
    unit: Unit | None = None
    unit_price: Price
    tax_rate: Percent = Decimal(19)
    # EAN laut Beleg; alles andere als 8 bis 14 Ziffern wird verworfen (nur ein Hinweis)
    gtin: Annotated[str | None, BeforeValidator(_gtin)] = None
    # Artikelzuordnung (seit 0.4): Artikel oder ausdrücklich keiner; Herkunft nur zur Anzeige
    item_id: uuid.UUID | None = None
    no_item: bool = False
    item_source: ItemSource | None = None
    # Konto (seit 0.5); Herkunft nur zur Anzeige, ohne Angabe „von Hand“
    account: AccountNumber = None
    account_source: AccountSource | None = None
    # Umsatzsteuer, die nicht auf dem Beleg steht (seit 0.97), nur bei 0 %; Satz sonst 19 %
    tax_case: TaxCase | None = None
    case_rate: Literal[7, 19] | None = None

    @model_validator(mode="after")
    def _case(self):
        if self.tax_case and self.tax_rate != 0:
            raise ValueError("Die Angabe zur Steuerschuld passt nur zu Positionen mit 0 %")
        self.case_rate = _case_rate(self.tax_case, self.case_rate)
        return self

    @model_validator(mode="after")
    def _item(self):
        if self.no_item and self.item_id is not None:
            raise ValueError("Entweder ein Artikel oder „kein Artikel“")
        if self.item_id is None and not self.no_item:
            self.item_source = None
        elif self.item_source is None:
            self.item_source = "manual"
        if self.account is None:
            self.account_source = None
        elif self.account_source is None:
            self.account_source = "manual"
        return self


class TaxIn(_Base):
    """Steuer laut Beleg für einen Satz; fehlt sie, gilt die gerechnete."""

    tax_rate: Percent
    vat: Money


class InvoiceIn(_Base):
    """Entwurf anlegen oder ändern (PATCH: nur gesendete Felder; Positionen ersetzen alle)."""

    kind: Kind = "invoice"
    party_id: uuid.UUID | None = None
    supplier_name: _text(200) = None
    supplier_number: _text(60) = None
    invoice_date: date | None = None
    service_date: date | None = None
    service_date_end: date | None = None
    due_date: date | None = None
    skonto_percent: Percent | None = None
    skonto_days: Annotated[int, Field(ge=1, le=365)] | None = None
    prices_gross: bool = False
    iban: Annotated[_text(34), BeforeValidator(_iban)] = None
    payment_reference: _text(140) = None
    credit_for_id: uuid.UUID | None = None
    notes: _text(10000) = None
    paid_with: PaidWith | None = None  # schon bezahlter Kleinbeleg (seit 0.66)
    lines: list[LineIn] = Field(default_factory=list, max_length=500)
    taxes: list[TaxIn] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def _skonto(self):
        if (self.skonto_percent is None) != (self.skonto_days is None):
            raise ValueError("Skonto: Satz und Frist gehören zusammen")
        return self


class InvoicePatch(InvoiceIn):
    kind: Kind | None = None  # type: ignore[assignment]
    prices_gross: bool | None = None  # type: ignore[assignment]
    lines: list[LineIn] | None = Field(default=None, max_length=500)  # type: ignore[assignment]
    taxes: list[TaxIn] | None = Field(default=None, max_length=20)  # type: ignore[assignment]


class NotesIn(_Base):
    """Notiz eines gebuchten Belegs (bleibt änderbar)."""

    notes: _text(10000) = None


class CancelIn(_Base):
    reason: Annotated[str, Field(min_length=3, max_length=500)]


class PaymentIn(_Base):
    paid_on: date
    amount: Annotated[Decimal, Field(gt=0, le=10**10, decimal_places=2)]
    method: PaymentMethod = "transfer"
    note: _text(200) = None


class OffsetIn(_Base):
    invoice_id: uuid.UUID  # Rechnung, mit der die Gutschrift verrechnet wird
    on: date | None = None


class LineOut(_Out):
    position: int
    name: str
    supplier_item_number: str | None
    quantity: Decimal
    unit: str | None
    unit_price: Decimal
    tax_rate: Decimal
    amount: Decimal
    gtin: str | None = None
    item_id: uuid.UUID | None = None
    no_item: bool = False
    item_source: str | None = None
    item_label: str | None = None  # „Nummer Bezeichnung“ aus dem Modul Artikel
    account: str | None = None
    account_source: str | None = None
    account_label: str | None = None  # Bezeichnung aus dem Modul Buchhaltung
    tax_case: str | None = None
    case_rate: Decimal | None = None


class AccountHit(BaseModel):
    number: str
    label: str
    group: str | None


class LineAccountIn(_Base):
    position: int = Field(ge=1)
    account: Annotated[str, Field(pattern=r"^\d{4,8}$")]


class AccountsIn(_Base):
    """Konten gebuchter Belege ändern (nur die genannten Positionen)."""

    lines: list[LineAccountIn] = Field(min_length=1)


class LineTaxCaseIn(_Base):
    position: int = Field(ge=1)
    tax_case: TaxCase | None
    case_rate: Literal[7, 19] | None = None

    @model_validator(mode="after")
    def _case(self):
        self.case_rate = _case_rate(self.tax_case, self.case_rate)
        return self


class TaxCasesIn(_Base):
    """Steuerschuld an gebuchten Belegen ändern (seit 0.97, nur die genannten Positionen)."""

    lines: list[LineTaxCaseIn] = Field(min_length=1)


class TaxCaseSuggestion(_Out):
    """Vorschlag für Positionen ohne Umsatzsteuer und ohne Angabe."""

    tax_case: str
    case_rate: Decimal | None
    reason: str


class DueDateIn(_Base):
    """Fälligkeit eines gebuchten Belegs ändern (seit 0.43), optional mit Grund."""

    due_date: date
    reason: str | None = Field(default=None, max_length=200)


class ItemHit(BaseModel):
    id: uuid.UUID
    number: str
    name: str
    unit: str


class TaxOut(_Out):
    tax_rate: Decimal
    net: Decimal
    vat: Decimal


class FileOut(_Out):
    id: uuid.UUID
    role: str
    filename: str
    content_type: str
    size: int
    sha256: str
    created_at: datetime


class PaymentOut(_Out):
    id: uuid.UUID
    paid_on: date
    amount: Decimal
    method: str
    note: str | None
    related_invoice_id: uuid.UUID | None = None
    source: str | None = None
    source_ref: str | None = None
    created_at: datetime


class InvoiceListItem(_Out):
    id: uuid.UUID
    number: str | None
    kind: str
    status: str
    party_id: uuid.UUID | None
    supplier: str = ""
    supplier_number: str | None
    invoice_date: date | None
    due_date: date | None
    total_net: Decimal
    total_gross: Decimal
    paid_amount: Decimal
    skonto_until: date | None = None
    skonto_amount: Decimal | None = None
    overdue: bool = False
    has_file: bool = False
    paid_with: str | None = None  # Kleinbeleg: womit bezahlt (seit 0.66)


class InvoiceList(BaseModel):
    items: list[InvoiceListItem]
    total: int
    limit: int
    offset: int
    open_total: Decimal


class SupplierDataOut(BaseModel):
    """Lieferant laut Beleg, wie ihn der Import erkannt hat."""

    name: str
    street: str | None = None
    postal_code: str | None = None
    city: str | None = None
    country: str | None = None
    vat_id: str | None = None
    tax_number: str | None = None
    iban: str | None = None
    bic: str | None = None
    email: str | None = None
    phone: str | None = None
    contact_name: str | None = None


class SupplierMatch(BaseModel):
    """Partner im Stamm, der zu den erkannten Daten passt."""

    id: uuid.UUID
    number: str
    display_name: str
    by: str  # vat_id | tax_number | iban | email (Domain, seit 0.54) | name


class SupplierDataIn(BaseModel):
    """Lieferant aus dem Formular: erkannte Daten bearbeitet oder von Hand eingegeben (seit 0.53).
    Leere Felder werden null; Prüfung von USt-IdNr., IBAN usw. beim Anlegen im Kundenstamm."""

    name: Annotated[str, BeforeValidator(_clean), Field(min_length=1, max_length=200)]
    street: _text(200) = None
    postal_code: _text(20) = None
    city: _text(100) = None
    country: _text(2) = None
    vat_id: _text(30) = None
    tax_number: _text(30) = None
    iban: _text(42) = None
    bic: _text(11) = None
    email: _text(200) = None
    phone: _text(50) = None
    contact_name: _text(200) = None


class CreateSupplierIn(BaseModel):
    # auch anlegen, wenn es schon einen passenden Partner gibt (z. B. gleicher Name)
    force: bool = False
    # Angaben aus dem Formular; ohne: die erkannten Daten am Beleg (seit 0.53). Die erkannten
    # Daten bleiben unverändert am Beleg (Herkunft).
    supplier: SupplierDataIn | None = None


class InvoiceOut(InvoiceListItem):
    # Artikelzuordnung möglich (Modul Artikel aktiv)
    items_enabled: bool = False
    # Kontierung möglich (Modul Buchhaltung aktiv)
    accounts_enabled: bool = False
    tax_case_suggestion: TaxCaseSuggestion | None = None  # seit 0.97
    supplier_name: str | None
    service_date: date | None
    service_date_end: date | None
    skonto_percent: Decimal | None
    skonto_days: int | None
    prices_gross: bool
    total_vat: Decimal
    iban: str | None
    payment_reference: str | None
    credit_for_id: uuid.UUID | None
    credit_for_number: str | None = None
    notes: str | None
    source: str | None = None
    source_ref: str | None = None
    supplier_data: SupplierDataOut | None = None
    # nur Entwürfe ohne Lieferant mit erkannten Daten: passende Partner im Stamm
    supplier_matches: list[SupplierMatch] = []
    booked_at: datetime | None
    cancelled_at: datetime | None
    cancel_reason: str | None
    created_at: datetime
    lines: list[LineOut]
    taxes: list[TaxOut]
    files: list[FileOut]
    payments: list[PaymentOut]
    # nur Entwürfe: was dem Buchen entgegensteht; alle: Hinweise
    errors: list[str] = []
    warnings: list[str] = []
    # einmalige Hinweise anderer Module nach Buchen oder Storno (seit 0.8), z. B. vom Lager
    notices: list[str] = []
    open_amount: Decimal = Decimal(0)
    # Vermerke „Überweisung vorbereitet“ (seit 0.56)
    transfers: list["TransferNote"] = []
    # IBAN laut Beleg gegen den Lieferantenstamm (seit 0.58); leer ohne IBAN oder Lieferant
    iban_check: Literal["match", "differs", "missing"] | None = None


class YearAmount(BaseModel):
    year: int
    net: Decimal


class PartySummary(BaseModel):
    """Kennzahlen eines Lieferanten für die Kundenakte."""

    count: int
    open_total: Decimal
    overdue_total: Decimal
    years: list[YearAmount]


class CreditTarget(BaseModel):
    """Offene Rechnung desselben Lieferanten, mit der sich eine Gutschrift verrechnen lässt."""

    id: uuid.UUID
    number: str
    supplier_number: str | None
    invoice_date: date | None
    open_amount: Decimal


# ---------- Dashboard (seit 0.7) ----------


class DueInvoice(BaseModel):
    """Offene Rechnung mit ihrer nächsten Frist: Skonto, solange möglich, sonst Fälligkeit."""

    id: uuid.UUID
    number: str | None
    supplier: str
    supplier_number: str | None
    open_amount: Decimal
    due_date: date | None
    skonto_until: date | None  # nur, solange Skonto noch möglich ist
    skonto_amount: Decimal | None
    deadline: date | None
    days_left: int | None  # bis zur Frist, negativ = überfällig


class DashboardDue(BaseModel):
    """Widget „Fällige Eingangsrechnungen“: Summen über alle Lieferanten (wie die Kennzahlen
    der Lieferantenakte, nur Rechnungen), Skonto, offene Gutschriften und die nächsten Fristen."""

    open_count: int
    open_total: Decimal
    overdue_count: int
    overdue_total: Decimal
    skonto_count: int
    skonto_total: Decimal  # mögliche Ersparnis
    credit_count: int
    credit_total: Decimal
    items: list[DueInvoice]


# ---------- Überweisung vorbereiten (GiroCode, seit 0.56) ----------


class TransferItemIn(_Base):
    invoice_id: uuid.UUID
    # Skonto abziehen, wenn die Frist noch läuft (sonst ohne Wirkung)
    skonto: bool = True


class TransferIn(_Base):
    items: list[TransferItemIn] = Field(min_length=1, max_length=100)
    # Bankverbindung aus dem Lieferantenstamm; leer = die einzige bzw. erste
    bank_account_id: uuid.UUID | None = None


class SepaIn(_Base):
    """Mehrere Überweisungen (je Lieferant eine) als SEPA-Datei (seit 0.57)."""

    transfers: list[TransferIn] = Field(min_length=1, max_length=100)
    execution_date: date | None = None  # leer = heute (die Bank nimmt den nächsten Bankarbeitstag)


class BatchIn(_Base):
    """Sammelauftrag für FinTS (seit 0.95): je Lieferant eine Überweisung, mindestens zwei."""

    transfers: list[TransferIn] = Field(min_length=2, max_length=100)


class TransferNote(BaseModel):
    """Vermerk „Überweisung vorbereitet“ an einem Beleg."""

    transfer_id: uuid.UUID
    created_at: datetime
    created_by: str | None = None
    amount: Decimal  # Anteil dieses Belegs
    # über FinTS gesendet (seit 0.88): pending (bei der Bank oder unklar), accepted
    order_state: Literal["pending", "accepted"] | None = None


class TransferAccount(BaseModel):
    id: uuid.UUID
    iban: str
    bic: str | None
    holder: str | None


class TransferLine(BaseModel):
    invoice_id: uuid.UUID
    number: str | None
    kind: str
    supplier_number: str | None
    reference: str  # Teil des Verwendungszwecks
    open_amount: Decimal
    skonto_until: date | None = None
    # möglicher Abzug (Frist läuft); `skonto` der tatsächlich abgezogene
    skonto_possible: Decimal | None = None
    skonto: Decimal = Decimal(0)
    amount: Decimal  # negativ bei Gutschriften
    iban: str | None = None  # laut Beleg
    prepared: list[TransferNote] = []


class TransferPreview(BaseModel):
    party_id: uuid.UUID | None
    recipient: str
    iban: str | None
    bic: str | None
    amount: Decimal
    reference: str
    lines: list[TransferLine]
    accounts: list[TransferAccount] = []
    bank_account_id: uuid.UUID | None = None
    # woher die IBAN kommt (seit 0.58); bei „invoice“ der Beleg, der sie nennt
    iban_source: Literal["party", "invoice"] | None = None
    iban_invoice_id: uuid.UUID | None = None
    # errors verhindern die Überweisung, warnings sind zu prüfen
    errors: list[str] = []
    warnings: list[str] = []


class TransferOut(BaseModel):
    id: uuid.UUID
    party_id: uuid.UUID | None
    recipient: str
    iban: str
    bic: str | None
    amount: Decimal
    reference: str
    created_at: datetime
    created_by: str | None = None
    invoices: list[str] = []  # Nummern der Belege
    sepa_msg_id: str | None = None  # in einer SEPA-Datei (seit 0.57)
    execution_date: date | None = None
    batch_id: uuid.UUID | None = None  # Teil eines Sammelauftrags (seit 0.95)
    order_state: Literal["pending", "accepted"] | None = None  # über FinTS gesendet (seit 0.88)
    # GiroCode als SVG-Data-URI (nur Einzelabruf und Anlegen, nicht nach dem Senden über FinTS)
    qr: str | None = None
    warnings: list[str] = []


class BatchOut(BaseModel):
    """Sammelauftrag (seit 0.95): vorbereitete Überweisungen, die gemeinsam gesendet werden."""

    id: uuid.UUID
    amount: Decimal
    transfers: list[TransferOut]


class OpenTransferItem(BaseModel):
    id: uuid.UUID
    number: str | None
    kind: str
    supplier_number: str | None
    invoice_date: date | None
    due_date: date | None
    open_amount: Decimal
    skonto_until: date | None = None
    skonto_possible: Decimal | None = None
    overdue: bool = False
    iban: str | None = None
    prepared: list[TransferNote] = []


class OpenTransferGroup(BaseModel):
    """Offene Belege eines Lieferanten (ohne Lieferant im Stamm: je Beleg eine Gruppe)."""

    party_id: uuid.UUID | None
    supplier: str
    has_account: bool  # Bankverbindung im Lieferantenstamm
    total: Decimal  # offene Rechnungen abzüglich offener Gutschriften
    invoices: list[OpenTransferItem]


InvoiceOut.model_rebuild()  # TransferNote steht weiter unten
