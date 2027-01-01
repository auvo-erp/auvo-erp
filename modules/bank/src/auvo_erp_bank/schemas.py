"""Pydantic-Schemas der API /api/bank/…"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, SecretStr

RuleKind = Literal["iban", "text", "email"]
# card: Karte, Umsätze als CSV (seit 0.44), seit 0.99 auch ohne IBAN
AccountKind = Literal["bank", "paypal", "card"]
Classification = Literal["business", "private"]
WriteOffReason = Literal["skonto", "bad_debt", "write_off"]
PaymentModule = Literal["rechnungen", "eingangsrechnungen"]
Result = Literal["invoice", "matched", "other", "transfer"]


def _clean(value):
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


def _text(max_length: int):
    """Freitext; leer wird null."""
    return Annotated[Annotated[str, Field(max_length=max_length)] | None, BeforeValidator(_clean)]


# Kontonummer aus dem Modul Buchhaltung (seit 0.4); leer wird null
AccountNumber = Annotated[
    Annotated[str, Field(pattern=r"^\d{4,8}$")] | None, BeforeValidator(_clean)
]
# Steuersatz, der im Betrag einer Buchung ohne Beleg enthalten ist (seit 0.4)
TaxRate = Annotated[Decimal, Field(ge=0, lt=100, decimal_places=2)]


class _Base(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)


# ---------- Konten ----------


class AccountIn(_Base):
    name: Annotated[str, Field(min_length=1, max_length=100)]
    # seit 0.5: Bankkonto mit IBAN oder PayPal-Konto mit E-Mail
    kind: AccountKind = "bank"
    iban: _text(42) = None
    email: _text(254) = None
    bic: _text(11) = None
    business_only: bool = False


class AccountPatch(_Base):
    name: Annotated[str, Field(min_length=1, max_length=100)] | None = None
    # seit 0.44: Art nur zwischen Bankkonto und Karte, IBAN nur ohne eingelesene Buchungen,
    # E-Mail nur bei PayPal
    kind: AccountKind | None = None
    iban: _text(42) = None
    email: _text(254) = None
    bic: _text(11) = None
    business_only: bool | None = None
    archived: bool | None = None


class FintsAccessIn(_Base):
    """Zugang zum Abruf über FinTS (seit 0.63). `user` darf fehlen, wenn schon einer
    gespeichert ist. Speichern vergisst das gewählte TAN-Verfahren."""

    blz: Annotated[str, Field(pattern=r"^\d{8}$")]
    url: Annotated[str, Field(min_length=1, max_length=200)]
    user: _text(50) = None
    customer: _text(50) = None


class FintsAccessOut(BaseModel):
    blz: str
    url: str


class AccountOut(BaseModel):
    id: uuid.UUID
    name: str
    kind: AccountKind = "bank"
    iban: str | None
    email: str | None = None
    business_only: bool = False
    bic: str | None
    balance: Decimal | None
    balance_date: date | None
    last_import_at: datetime | None
    archived: bool
    open_count: int
    fints: FintsAccessOut | None = None  # Abruf eingerichtet (seit 0.63)


# ---------- Einlesen ----------


class PaypalStatus(BaseModel):
    """Abruf über die PayPal-API (seit 0.45)."""

    enabled: bool
    problem: str | None = None  # eingerichtet, aber Konto fehlt
    account_id: uuid.UUID | None = None
    account_name: str | None = None
    automatic: bool = False  # stündlich (nur rein geschäftliche Konten)
    last_import_at: datetime | None = None
    last_run_at: datetime | None = None  # letzter automatischer Lauf
    error: str | None = None  # Fehler des letzten automatischen Laufs


class PrivateEntry(BaseModel):
    """Als privat ausgeblendete Buchung; nur einmal in der Antwort, nie gespeichert.
    `signature` belegt beim Übernehmen, dass sie aus diesem Auszug stammt."""

    entry_hash: str
    booking_date: date | None
    value_date: date | None
    amount: Decimal
    currency: str
    counterparty_name: str
    counterparty_iban: str
    counterparty_email: str = ""
    remittance: str
    info: str
    end_to_end: str
    mandate_id: str
    signature: str
    # schon als privat gespeichert, jetzt als geschäftlich erkannt (seit 0.43; nicht signiert)
    recognized: bool = False
    # gleicht einer schon eingelesenen Buchung (seit 0.99; nicht signiert), nichts gespeichert
    duplicate: bool = False


class ImportOut(BaseModel):
    account_id: uuid.UUID
    account_name: str
    entries: int  # Buchungen in der Datei
    business: int  # neu, geschäftlich (offen)
    known: int  # schon eingelesen
    outgoing: int  # davon Ausgänge (seit 0.4 eingelesen, vorher übersprungen)
    pending: int  # vorgemerkt (übersprungen, kommen mit dem nächsten Auszug)
    other: int  # andere Währung oder ohne Buchungstag (übersprungen)
    fees: int = 0  # PayPal-Gebühren, gleich kontiert (seit 0.5)
    # privat wegen einer privaten Regel (neu oder erneut geprüft, seit 0.43)
    private_rule: int = 0
    private: list[PrivateEntry]
    balance: Decimal | None
    balance_date: date | None
    # FinTS (seit 0.63): neu, aber mit Datum, Betrag und Gegenkonto wie eine schon früher
    # eingelesene Buchung, vielleicht doppelt
    similar: int = 0


class TableLayout(BaseModel):
    """Zuordnung einer Umsatzliste (seit 0.99): Zeile der Überschriften, Spalte → Bedeutung."""

    header: Annotated[int, Field(ge=0, le=100)]
    mapping: Annotated[dict[int, str], Field(max_length=200)]
    flip: bool = False


class TableIn(BaseModel):
    account_id: uuid.UUID | None = None
    layout: TableLayout | None = None
    # trotz nicht lesbarer Zeilen oder nicht passender Salden einlesen
    confirm: bool = False


class TableColumn(BaseModel):
    index: int
    header: str
    samples: list[str]


class TableTarget(BaseModel):
    key: str
    label: str
    repeat: bool


class TableRow(BaseModel):
    booking_date: date
    amount: Decimal
    counterparty_name: str
    remittance: str


class TableResult(BaseModel):
    """Was beim Einlesen herauskäme; nichts davon ist gespeichert."""

    rows: int
    date_from: date | None
    date_to: date | None
    incoming: Decimal
    outgoing: Decimal
    pending: int
    failed: int
    ignored: int
    problems: list[str]
    more_problems: int
    balance_check: Literal["ok", "flipped", "mismatch"] | None
    sample: list[TableRow]


class TablePreview(BaseModel):
    # CAMT, PayPal oder C24: ohne Zuordnung über POST /imports einlesen
    recognized: bool = False
    account_id: uuid.UUID | None = None
    layout: TableLayout | None = None
    # Konto nur an den Überschriften erkannt, keine IBAN in der Datei: bestätigen lassen
    guessed: bool = False
    remembered: bool = False  # Zuordnung stammt vom letzten Einlesen dieses Kontos
    first_lines: list[str] = []  # zur Wahl der Zeile mit den Überschriften
    columns: list[TableColumn] = []
    targets: list[TableTarget] = []
    problem: str | None = None  # was noch fehlt; dann kein `result`
    result: TableResult | None = None


class FintsAccount(BaseModel):
    id: uuid.UUID
    name: str
    since: date  # Vorschlag: ab hier abrufen


class FintsStatus(BaseModel):
    """Bankkonten mit FinTS (seit 0.63); `ready`: Registrierungsnummer ist hinterlegt."""

    ready: bool
    accounts: list[FintsAccount]


class FintsStart(_Base):
    pin: Annotated[SecretStr, Field(min_length=1, max_length=99)]
    since: date | None = None


class FintsAnswer(_Base):
    """Antwort auf die Rückfrage: TAN, Verfahren oder Gerät; bei der Freigabe in der App leer."""

    answer: Annotated[SecretStr, Field(max_length=99)] = SecretStr("")


class FintsOption(BaseModel):
    id: str
    label: str


class FintsStep(BaseModel):
    """Stand des Abrufs: Rückfrage (`ask`) mit `session` zum Fortsetzen oder das Ergebnis."""

    session: str | None = None
    ask: Literal["method", "medium", "approve", "tan"] | None = None
    text: str = ""
    options: list[FintsOption] = []
    image: str | None = None
    waiting: bool = False
    result: ImportOut | None = None


class PayeeCheck(BaseModel):
    """Empfängerprüfung der Bank: match, close (ähnlich, mit `name`), none, unknown."""

    result: Literal["match", "close", "none", "unknown"]
    name: str | None = None


class TransferOrderOut(BaseModel):
    """Gesendete Überweisung (seit 0.88). `check`: nicht bei der Bank; `sending`: läuft gerade."""

    id: uuid.UUID
    status: Literal["check", "sending", "unclear", "accepted", "rejected"]
    recipient: str
    amount: Decimal
    account_name: str
    payee: PayeeCheck | None
    message: str | None
    created_at: datetime
    created_by: str | None
    resolved: bool
    transfer_id: uuid.UUID


class TransferAccountOut(BaseModel):
    id: uuid.UUID
    name: str
    iban: str


class TransferView(BaseModel):
    """Senden über FinTS an einer vorbereiteten Überweisung; `problem`: warum es nicht geht."""

    ready: bool
    accounts: list[TransferAccountOut]
    limit: Decimal
    recipient: str
    iban: str
    amount: Decimal
    reference: str
    problem: str | None = None
    order: TransferOrderOut | None = None  # letzter Versuch


class TransferStart(_Base):
    pin: Annotated[SecretStr, Field(min_length=1, max_length=99)]
    account_id: uuid.UUID


class TransferStep(BaseModel):
    """Rückfrage (`ask`) oder Ergebnis (`order`). `payee`: Empfänger bestätigen mit `ok`."""

    session: str | None = None
    ask: Literal["method", "medium", "approve", "tan", "payee"] | None = None
    text: str = ""
    options: list[FintsOption] = []
    image: str | None = None
    waiting: bool = False
    payee: PayeeCheck | None = None
    order: TransferOrderOut | None = None
    # Sammelauftrag (seit 0.95): alle Überweisungen mit ihrem Prüfergebnis
    orders: list[TransferOrderOut] = []


class TransferResolve(_Base):
    executed: bool


class BatchItem(BaseModel):
    id: uuid.UUID  # Vermerk der Eingangsrechnungen
    recipient: str
    iban: str
    amount: Decimal
    reference: str
    problem: str | None = None
    order: TransferOrderOut | None = None  # letzter Versuch


class BatchView(BaseModel):
    """Sammelauftrag senden (seit 0.95); `items[].problem`: diese Überweisung geht nicht."""

    ready: bool
    accounts: list[TransferAccountOut]
    limit: Decimal
    items: list[BatchItem]


class BatchStart(TransferStart):
    # genau die Überweisungen, die der Benutzer gesehen hat; Rest des Sammelauftrags bleibt liegen
    transfer_ids: Annotated[list[uuid.UUID], Field(min_length=2, max_length=100)]


class PromoteIn(_Base):
    account_id: uuid.UUID
    items: Annotated[list[PrivateEntry], Field(min_length=1, max_length=500)]
    # Gegenkonto als geschäftlich merken (Regel)
    rule: bool = False


# ---------- Buchungen ----------


class InvoiceCandidate(BaseModel):
    id: uuid.UUID
    number: str | None
    kind: str
    party_id: uuid.UUID
    party_name: str
    invoice_date: date
    due_date: date
    amount_due: Decimal
    open: Decimal
    # ref: Nummer im Verwendungszweck; partner: Kunde über Konto/Regel; name: Name der Gegenseite
    why: Literal["ref", "partner", "name", "search"]
    skonto_amount: Decimal | None = None
    skonto_until: date | None = None


class PurchaseCandidate(BaseModel):
    """Offener Beleg aus den Eingangsrechnungen (seit 0.4): Rechnung bei einem Ausgang,
    Gutschrift bei einem Eingang."""

    id: uuid.UUID
    number: str | None  # interne Belegnummer
    kind: str  # invoice | credit_note
    party_id: uuid.UUID | None
    supplier: str  # Lieferant aus dem Stamm oder Name laut Beleg
    supplier_number: str | None  # Rechnungsnummer des Lieferanten
    invoice_date: date | None
    due_date: date | None
    total_gross: Decimal
    open: Decimal
    # ref: Nummer im Verwendungszweck; partner: Lieferant über Konto; name: Name; search: gesucht
    # supplier: weiterer offener Beleg desselben Lieferanten bei höherer Zahlung (seit 0.43)
    # receipt: mit Karte oder PayPal bezahlter Kleinbeleg, Betrag und Datum passen (seit 0.66)
    why: Literal["ref", "partner", "name", "supplier", "receipt", "search"]
    skonto_amount: Decimal | None = None
    skonto_until: date | None = None


class TransferCandidate(BaseModel):
    """Buchung auf einem anderen eigenen Konto (Gegenbuchung einer Umbuchung, seit 0.4)."""

    id: uuid.UUID
    account_id: uuid.UUID
    account_name: str
    booking_date: date
    amount: Decimal
    counterparty_name: str | None


class PaymentCandidate(BaseModel):
    id: uuid.UUID
    module: PaymentModule = "rechnungen"
    invoice_id: uuid.UUID
    invoice_number: str | None
    party_name: str
    paid_on: date
    amount: Decimal
    method: str
    note: str | None


class Suggestion(BaseModel):
    party_id: uuid.UUID | None = None
    party_name: str | None = None
    # Kunde nur über den Namen erkannt: schwacher Hinweis, nichts vorausgewählt
    by_name: bool = False
    # Gegenkonto gehört mehreren Kunden: deren Rechnungen angeboten, keiner vorbelegt (seit 0.2)
    shared_iban: bool = False
    reasons: list[str] = []
    invoices: list[InvoiceCandidate] = []
    preselected: list[uuid.UUID] = []
    # Rest der (letzten) vorausgewählten Rechnung als Skonto ausbuchen
    skonto: bool = False
    payments: list[PaymentCandidate] = []
    rule_id: uuid.UUID | None = None
    rule_pattern: str | None = None
    # seit 0.4: Belege der Eingangsrechnungen, Vorauswahl und Skonto wie bei den Rechnungen
    purchases: list[PurchaseCandidate] = []
    purchase_preselected: list[uuid.UUID] = []
    purchase_skonto: bool = False
    # Konto und Steuersatz aus einer Regel (ohne Beleg)
    account: str | None = None
    account_label: str | None = None
    tax_rate: Decimal | None = None
    # Gegenkonto ist ein eigenes Konto: Gegenbuchungen dort
    own_account: bool = False
    transfers: list[TransferCandidate] = []


class LinePayment(BaseModel):
    id: uuid.UUID
    kind: Literal["created", "matched"]
    module: PaymentModule = "rechnungen"
    invoice_id: uuid.UUID | None = None
    invoice_number: str | None = None
    amount: Decimal | None = None
    method: str | None = None


class LineOut(BaseModel):
    id: uuid.UUID
    account_id: uuid.UUID
    account_name: str
    status: Literal["open", "done"]
    booking_date: date
    value_date: date | None
    amount: Decimal
    currency: str | None
    counterparty_name: str | None
    counterparty_iban: str | None
    counterparty_email: str | None = None
    remittance: str | None
    info: str | None
    result: Result | None
    note: str | None
    # seit 0.4: Konto und Steuersatz (ohne Beleg), Gegenbuchung (Umbuchung)
    account: str | None = None
    account_label: str | None = None
    tax_rate: Decimal | None = None
    transfer: TransferCandidate | None = None
    created_at: datetime
    done_at: datetime | None
    payments: list[LinePayment] = []
    suggestion: Suggestion | None = None


class LineList(BaseModel):
    items: list[LineOut]
    total: int


class Allocation(_Base):
    invoice_id: uuid.UUID
    amount: Annotated[Decimal, Field(gt=0, le=10**10, decimal_places=2)]
    write_off_rest: WriteOffReason | None = None


class AssignIn(_Base):
    allocations: Annotated[list[Allocation], Field(min_length=1, max_length=50)]
    # Gegenkonto dem Kunden zuordnen (Regel), wenn alle Rechnungen einem Kunden gehören
    learn: bool = True


class PurchaseAllocation(_Base):
    invoice_id: uuid.UUID
    amount: Annotated[Decimal, Field(gt=0, le=10**10, decimal_places=2)]
    # Rest als Skonto ausbuchen (die Eingangsrechnungen kennen nur diesen Abzug)
    skonto_rest: bool = False


class PurchasesIn(_Base):
    """Buchung auf Belege der Eingangsrechnungen verteilen (seit 0.4)."""

    allocations: Annotated[list[PurchaseAllocation], Field(min_length=1, max_length=50)]
    # Gegenkonto beim Lieferanten speichern, wenn alle Belege einem Lieferanten gehören
    learn: bool = True


class MatchIn(_Base):
    payment_ids: Annotated[list[uuid.UUID], Field(min_length=1, max_length=50)]
    module: PaymentModule = "rechnungen"


class OtherIn(_Base):
    """Ohne Beleg erledigen: mit dem Modul Buchhaltung ist das Konto Pflicht, sonst die Notiz."""

    note: _text(200) = None
    account: AccountNumber = None
    tax_rate: TaxRate | None = None
    # Gegenkonto (IBAN) mit diesem Konto als Regel merken (seit 0.4)
    rule: bool = False


class TransferIn(_Base):
    """Umbuchung: Gegenbuchung auf einem anderen eigenen Konto (seit 0.4)."""

    line_id: uuid.UUID


class PrivateIn(_Base):
    # Gegenkonto als privat merken (Regel)
    rule: bool = False


# ---------- Regeln ----------


class RuleIn(_Base):
    kind: RuleKind
    pattern: Annotated[str, Field(min_length=3, max_length=140)]
    classification: Classification
    party_id: uuid.UUID | None = None
    account: AccountNumber = None
    tax_rate: TaxRate | None = None
    note: _text(200) = None


class RuleOut(BaseModel):
    id: uuid.UUID
    kind: RuleKind
    pattern: str
    classification: Classification
    party_id: uuid.UUID | None
    party_name: str | None
    account: str | None = None
    account_label: str | None = None
    tax_rate: Decimal | None = None
    note: str | None
    created_at: datetime


class AccountHit(BaseModel):
    """Konto aus dem Modul Buchhaltung für die Auswahl (seit 0.4)."""

    number: str
    label: str
    group: str


class RulesMigrated(BaseModel):
    """Ergebnis der Übernahme der IBAN-Regeln mit Kunde in den Kundenstamm (seit 0.2)."""

    moved: int
    failed: list[tuple[str, str]]


# ---------- Dashboard (seit 0.6) ----------


class StaleAccount(BaseModel):
    """Konto, dessen letzter Auszug länger her ist (oder das nie eingelesen wurde)."""

    id: uuid.UUID
    name: str
    last_import_at: datetime | None
    days: int | None


class DashboardLines(BaseModel):
    """Widget „Bankbuchungen“: letzte Buchungen der Firma (ohne private), offene und nicht
    kontierte Buchungen (`None`, wenn das Modul Buchhaltung nicht aktiv ist), veraltete Konten."""

    open_count: int
    unassigned_count: int | None
    stale: list[StaleAccount]
    items: list[LineOut]
