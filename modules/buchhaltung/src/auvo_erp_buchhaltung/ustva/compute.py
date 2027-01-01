"""Berechnung der Voranmeldung aus Rechnungen, Eingangsrechnungen, Bank und Märkten.

Anders als die EÜR zählt die Voranmeldung nicht einfach Zahlungen: Umsätze richten sich nach
Ist- oder Soll-Versteuerung (`auvo_erp_rechnungen.vat`), Vorsteuer nach Leistung und Rechnung
(`auvo_erp_eingangsrechnungen.vat`). Verkäufe am Stand und Bankbuchungen ohne Beleg zählen am Tag
der Buchung. Was sich keiner Kennzahl zuordnen lässt, fehlt nicht still, sondern steht unter den
Prüfungen; die Voranmeldung ist dann vorläufig.
"""

import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from typing import Literal

from auvo_erp import core_api
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import public as konten
from ..eur import links
from ..eur.compute import SOURCES, money
from ..eur.forms import FORMS as EUR_FORMS
from ..settings import BuchhaltungSettings
from .forms import Form, form_for
from .models import VatEntry, VatYear
from .periods import Period, periods

CENT = Decimal("0.01")
ZERO = Decimal("0.00")
RATES = {Decimal(19): "81", Decimal(7): "86"}
# Umsätze ohne Umsatzsteuer: (Steuerfall, Leistung) → Kennzahl
UNTAXED = {
    ("eu", False): "41",
    ("eu", True): "21",
    ("export", False): "43",
    ("export", True): "45",
    ("reverse", False): "60",
    ("exempt", False): "48",
}
# Rechnungen ohne Steuer, für die der Betrieb sie schuldet: (Fall, Satz) → Kennzahl, dazu die
# Kennzahl der Vorsteuer (seit 0.97)
OWED = {
    ("eu_goods", Decimal(19)): ("89", "61"),
    ("eu_goods", Decimal(7)): ("93", "61"),
    ("eu_service", None): ("46", "67"),
    ("third_service", None): ("84", "67"),
    ("domestic", None): ("84", "67"),
}
OWED_KZ = {kz for kz, _ in OWED.values()}
UNCLEAR = "?"
# Kennzahlen für Leistungen und Waren aus dem Ausland ohne deutsche Umsatzsteuer
FOREIGN_LINES = {24, 25, 26, 27, 28, 30, 32, 40}
# Zeilen, die AuVo aus Eingangsrechnungen selbst füllt
OWED_LINES = {25, 26, 30, 32, 39, 40, 41}
REASONS = {
    "payment": "Zahlung",
    "service": "Leistung",
    "write_off": "Skonto oder Ausbuchung",
    "cancellation": "Storno",
    "credit_note": "Gutschrift",
    "invoice": "Rechnung",
    "skonto": "Skonto",
}


@dataclass(frozen=True)
class Config:
    """Festlegungen eines Jahres; `inherited`: aus einem früheren Jahr übernommen."""

    year: int
    method: str
    interval: str
    extension: bool
    special_prepayment: Decimal | None = None
    inherited: bool = False


@dataclass(frozen=True)
class Item:
    """Ein Betrag zu einer Kennzahl. Umsätze: `net` und `vat`; Vorsteuer: `vat` positiv."""

    kz: str
    day: date
    net: Decimal
    vat: Decimal
    source: str
    ref: str
    text: str | None = None
    link: str | None = None
    note: str | None = None
    entry_id: uuid.UUID | None = None


@dataclass(frozen=True)
class Foreign:
    day: date
    text: str


@dataclass(frozen=True)
class Check:
    id: str
    level: Literal["error", "warning"]
    title: str
    items: tuple[str, ...] = ()


@dataclass(frozen=True)
class LineValue:
    number: int
    label: str
    section: str
    base_kz: str | None
    base: Decimal | None
    tax_kz: str | None
    tax: Decimal | None
    computed: bool  # rechnet ELSTER selbst
    total: bool


@dataclass
class YearData:
    """Alles zu einem Jahr einmal geladen; die Zeiträume schneiden sich daraus ihren Teil."""

    year: int
    config: Config | None
    small_business: bool
    form: Form
    items: list[Item] = field(default_factory=list)
    foreign: list[Foreign] = field(default_factory=list)
    foreign_vat: list[Foreign] = field(default_factory=list)
    entries: list[VatEntry] = field(default_factory=list)

    @property
    def periods(self) -> list[Period]:
        return periods(self.year, self.config.interval) if self.config else []

    def of(self, p: Period) -> list[Item]:
        return [i for i in self.items if p.start <= i.day <= p.end]

    def entries_of(self, p: Period) -> list[VatEntry]:
        return [e for e in self.entries if e.period == p.number]


async def _settings(session: AsyncSession) -> BuchhaltungSettings:
    return await core_api.module_settings(session, "buchhaltung", BuchhaltungSettings)


async def configs(session: AsyncSession) -> list[VatYear]:
    return list(await session.scalars(select(VatYear).order_by(VatYear.year)))


def config_for(rows: list[VatYear], year: int, small_business: bool) -> Config | None:
    """Festlegungen des Jahres, sonst die letzten davor. Kleinunternehmer brauchen keine: Für sie
    gilt das Vierteljahr, falls sie doch einmal melden müssen (§ 18 Abs. 4a UStG)."""
    row = next((r for r in reversed(rows) if r.year <= year), None)
    if row is None:
        return Config(year, "ist", "quarter", False, inherited=True) if small_business else None
    own = row.year == year
    # Befreit heißt nicht: auch von der Meldung für § 13b, die Kleinunternehmer trifft
    interval = "quarter" if small_business and row.interval == "none" else row.interval
    return Config(
        year,
        row.method,
        interval,
        row.extension,
        row.special_prepayment if own else None,
        inherited=not own,
    )


def _on_payment(rows: list[VatYear]):
    """Ist-Versteuerung im Jahr der Leistung? Vor der ersten Festlegung gilt die erste."""

    def on_payment(year: int) -> bool:
        row = next((r for r in reversed(rows) if r.year <= year), rows[0] if rows else None)
        return row is None or row.method == "ist"

    return on_payment


class _Loader:
    def __init__(self, session: AsyncSession, data: YearData, st: BuchhaltungSettings) -> None:
        self.session, self.data, self.st = session, data, st
        self.start, self.end = date(data.year, 1, 1), date(data.year, 12, 31)
        self.parties: dict[uuid.UUID, core_api.PartyInfo | None] = {}
        self.codes: dict[str, str | None] = {}

    async def party(self, party_id: uuid.UUID | None) -> core_api.PartyInfo | None:
        if party_id is None:
            return None
        if party_id not in self.parties:
            self.parties[party_id] = await core_api.get_party(self.session, party_id)
        return self.parties[party_id]

    async def code(self, account: str | None) -> str:
        """EÜR-Code des Kontos, leer ohne Konto."""
        if account is None:
            return ""
        if account not in self.codes:
            info = await konten.get_account(self.session, account)
            self.codes[account] = info.eur_code if info else None
        return self.codes[account] or ""

    async def no_deduction(self, account: str | None) -> bool:
        """Ausgaben, deren Vorsteuer nicht abziehbar ist (§ 15 Abs. 1a UStG) oder private."""
        code = await self.code(account)
        entry = next((f.codes[code] for f in EUR_FORMS.values() if code in f.codes), None)
        return code.startswith("P_") or (entry is not None and entry.gross)

    def turnover(self, day: date, rate: Decimal, net: Decimal, vat: Decimal, **d) -> None:
        if rate == 0:
            d["note"] = "0 % Umsatzsteuer: Grund fehlt (z. B. steuerfrei, EU, Ausfuhr)"
            kz = UNCLEAR
        else:
            kz = RATES.get(rate, "35")
        self.data.items.append(Item(kz, day, net, vat, **d))

    async def sales(self, api, on_payment) -> None:
        for e in await api.vat_events(self.session, self.start, self.end, on_payment):
            p = await self.party(e.party_id)
            d = dict(
                source="rechnungen",
                ref=e.invoice_number or "Rechnung",
                text=" – ".join(x for x in (REASONS[e.reason], p.display_name if p else "") if x),
                link=f"/rechnungen/{e.invoice_id}",
            )
            if e.small_business or (
                e.legacy_untaxed and self.st.small_business(e.invoice_date.year)
            ):
                self.data.items.append(Item("48", e.day, e.net + e.vat, ZERO, **d))
                continue
            if e.tax_case:
                kz = UNTAXED.get((e.tax_case, e.is_service)) or UNTAXED[e.tax_case, False]
                self.data.items.append(Item(kz, e.day, e.net, ZERO, **d))
                continue
            self.turnover(e.day, e.tax_rate, e.net, e.vat, **d)
            if e.uncollectible and e.tax_rate:
                self.data.items.append(Item("50", e.day, -e.net, ZERO, **d))

    async def purchases(self, api) -> None:
        foreign: dict[uuid.UUID, Foreign] = {}
        foreign_vat: dict[uuid.UUID, Foreign] = {}
        for e in await api.vat_events(self.session, self.start, self.end):
            p = await self.party(e.party_id)
            name = e.supplier_name or (p.display_name if p else None)
            abroad = p is not None and _is_foreign(p)
            found = Foreign(e.day, f"{core_api.format_date(e.day)} {e.invoice_number} {name}")
            if e.vat == 0 and e.net > 0 and abroad and e.tax_case is None:
                foreign.setdefault(e.invoice_id, found)
            d = dict(
                source="eingangsrechnungen",
                ref=e.invoice_number or "Eingangsrechnung",
                text=" – ".join(x for x in (REASONS[e.reason], name) if x),
                link=f"/eingangsrechnungen/{e.invoice_id}",
            )
            deductible = not self.data.small_business and not await self.no_deduction(e.account)
            if owed := OWED.get((e.tax_case, e.case_rate)) or OWED.get((e.tax_case, None)):
                tax = (e.net * e.case_rate / 100).quantize(CENT, ROUND_HALF_UP)
                self.data.items.append(Item(owed[0], e.day, e.net, tax, **d))
                if deductible:
                    self.data.items.append(Item(owed[1], e.day, e.net, tax, **d))
                continue
            if e.vat == 0 or not deductible:
                continue
            if abroad and e.tax_rate and e.tax_rate not in RATES:
                foreign_vat.setdefault(e.invoice_id, found)  # Steuer eines anderen Landes
                continue
            kz = "62" if e.tax_case == "import" else "66"
            self.data.items.append(Item(kz, e.day, e.net, e.vat, **d))
        self.data.foreign += foreign.values()
        self.data.foreign_vat += foreign_vat.values()

    async def bank(self, api) -> None:
        for b in await api.account_bookings(self.session, self.start, self.end):
            code = await self.code(b.account)
            d = dict(
                source="bank",
                ref=b.bank_account_name,
                text=" – ".join(x for x in (b.counterparty_name, b.text) if x) or None,
            )
            rate = b.tax_rate or ZERO
            vat = (b.amount * rate / (100 + rate)).quantize(CENT, ROUND_HALF_UP)
            net = b.amount - vat
            if code in ("E_UST_ERST", "A_UST_FA"):  # Zahlungen vom und an das Finanzamt
                continue
            if code == "A_VST" and not self.data.small_business:
                self.data.items.append(Item("66", b.booking_date, ZERO, -b.amount, **d))
            elif code.startswith("E_"):
                if self.data.small_business and code == "E_UMS_STPFL":
                    self.data.items.append(Item("48", b.booking_date, b.amount, ZERO, **d))
                elif rate or code in ("E_UMS_STPFL", "E_UST"):
                    self.turnover(b.booking_date, rate, net, vat, **d)
            elif rate and not self.data.small_business and not await self.no_deduction(b.account):
                self.data.items.append(Item("66", b.booking_date, -net, -vat, **d))

    async def markets(self, api) -> None:
        for p in await api.cash_payments(self.session, self.start, self.end):
            d = dict(
                source="maerkte",
                ref=p.market_name,
                text="Verkäufe am Stand",
                link=f"/maerkte/{p.market_id}?tab=verkaeufe",
            )
            if self.data.small_business:
                self.data.items.append(Item("48", p.day, p.amount, ZERO, **d))
            elif p.tax_rate is None:
                note = "Steuersatz fehlt, Verkäufe noch einmal holen"
                self.data.items.append(Item(UNCLEAR, p.day, p.amount, ZERO, note=note, **d))
            else:
                vat = (p.amount * p.tax_rate / (100 + p.tax_rate)).quantize(CENT, ROUND_HALF_UP)
                self.turnover(p.day, p.tax_rate, p.amount - vat, vat, **d)


def _is_foreign(p: core_api.PartyInfo) -> bool:
    if p.vat_id:
        return not p.vat_id.upper().startswith("DE")
    return any((a.country or "DE").upper() != "DE" for a in p.addresses)


async def load(session: AsyncSession, year: int) -> YearData:
    st = await _settings(session)
    rows = await configs(session)
    small = st.small_business(year)
    data = YearData(year, config_for(rows, year, small), small, form_for(year))
    if data.config is None:
        return data
    b = _Loader(session, data, st)
    if api := await links.sales(session):
        await b.sales(api, _on_payment(rows))
    if api := await links.purchases(session):
        await b.purchases(api)
    if api := await links.bank(session):
        await b.bank(api)
    if api := await links.markets(session):
        await b.markets(api)
    data.entries = list(
        await session.scalars(
            select(VatEntry).where(VatEntry.year == year).order_by(VatEntry.created_at)
        )
    )
    return data


def build_lines(data: YearData, p: Period) -> list[LineValue]:
    """Zeilen des Vordrucks. Bemessungsgrundlagen in vollen Euro, Steuer zu 19 % und 7 % daraus
    (so rechnet auch ELSTER), alle anderen Steuerbeträge mit Cent."""
    form = data.form
    base: dict[int, Decimal] = defaultdict(lambda: ZERO)
    tax: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for i in data.of(p):
        if i.kz == UNCLEAR:
            continue
        ln = form.line_of(i.kz)
        if ln.base:
            base[ln.number] += i.net
        tax[ln.number] += i.vat
    for e in data.entries_of(p):
        base[e.line] += e.base or ZERO
        tax[e.line] += e.tax or ZERO
    if p.last and data.config.special_prepayment:
        tax[form.line_of("39").number] += data.config.special_prepayment
    out = []
    for ln in form.lines:
        amount = base[ln.number].quantize(Decimal(1), ROUND_DOWN) if ln.base else None
        if ln.total:
            tax[ln.number] = sum((sign * tax[n] for n, sign in ln.total.items()), ZERO)
        elif ln.rate is not None:
            tax[ln.number] = (amount * ln.rate / 100).quantize(CENT, ROUND_HALF_UP)
        shown = ln.tax or ln.rate or ln.total
        out.append(
            LineValue(
                ln.number,
                ln.label,
                ln.section,
                ln.base,
                amount,
                ln.tax,
                tax[ln.number].quantize(CENT) if shown else None,
                computed=bool(ln.total) or ln.rate is not None,
                total=bool(ln.total),
            )
        )
    return out


def snapshot(lines: list[LineValue]) -> dict[str, str]:
    """Kennzahlen mit Wert für die Abgabe: {"81": "1000", "83": "190.00"}."""
    out = {}
    for ln in lines:
        if ln.base_kz and ln.base:
            out[ln.base_kz] = str(ln.base)
        if ln.tax_kz and (ln.tax or ln.tax_kz == "83"):
            out[ln.tax_kz] = str(ln.tax)
    return out


def payment(data: YearData, lines: list[LineValue]) -> Decimal:
    return next(ln.tax for ln in lines if ln.number == data.form.payment)


def quick_checks(data: YearData, p: Period) -> list[Check]:
    """Prüfungen, die ohne weitere Abfragen gehen (auch für die Übersicht)."""
    checks = []
    unclear = [i for i in data.of(p) if i.kz == UNCLEAR]
    if unclear:
        checks.append(
            Check(
                "unklar",
                "error",
                "Umsätze ohne Kennzahl fehlen in der Berechnung: prüfen, sonst von Hand eintragen",
                tuple(
                    f"{core_api.format_date(i.day)} {SOURCES[i.source]} {i.ref}: "
                    f"{money(i.net + i.vat)} – {i.note}"
                    for i in unclear
                ),
            )
        )
    foreign = [f for f in data.foreign if p.start <= f.day <= p.end]
    if foreign and not any(e.line in FOREIGN_LINES for e in data.entries_of(p)):
        who = "Auch Kleinunternehmer schulden" if data.small_business else "Du schuldest"
        checks.append(
            Check(
                "ausland",
                "error",
                "Rechnungen aus dem Ausland ohne Umsatzsteuer: Steuerschuld prüfen",
                (
                    f"{who} dafür meist die deutsche Umsatzsteuer (§ 13b UStG). Am Beleg unter "
                    "„Positionen“ angeben, worum es geht; dann rechnet AuVo die Steuer aus. "
                    "Schuldest du keine, dort „Keine Steuer geschuldet“ wählen.",
                    *(f.text for f in foreign),
                ),
            )
        )
    manual = {e.line for e in data.entries_of(p)} & OWED_LINES
    filled = {data.form.line_of(i.kz).number for i in data.of(p) if i.kz != UNCLEAR}
    if both := sorted(manual & filled):
        checks.append(
            Check(
                "doppelt",
                "warning",
                "Zeilen aus Belegen und von Hand gefüllt: vielleicht doppelt",
                (
                    "Zeile " + ", ".join(map(str, both)) + ": Einträge von Hand löschen, wenn sie "
                    "dieselben Rechnungen betreffen.",
                ),
            )
        )
    if other := [f for f in data.foreign_vat if p.start <= f.day <= p.end]:
        checks.append(
            Check(
                "fremde_steuer",
                "warning",
                "Ausländische Umsatzsteuer ist keine Vorsteuer und zählt hier nicht",
                tuple(f.text for f in other),
            )
        )
    return checks


async def checks(session: AsyncSession, data: YearData, p: Period) -> list[Check]:
    out = quick_checks(data, p)
    if api := await links.bank(session):
        if n := await api.unsettled_count(session, p.start, p.end):
            text = f"{n} Buchung(en) im Zeitraum noch offen oder ohne Konto erledigt"
            out.append(Check("bank", "error", "Bankbuchungen ohne Beleg", (text,)))
    drafts = []
    for name, find in (("Rechnungen", links.sales), ("Eingangsrechnungen", links.purchases)):
        if (api := await find(session)) and (n := await api.draft_count(session, p.end)):
            drafts.append(f"{name}: {n} Entwurf/Entwürfe mit Datum bis zum Ende des Zeitraums")
    if drafts:
        out.append(Check("entwuerfe", "warning", "Entwürfe zählen noch nicht mit", tuple(drafts)))
    if api := await links.markets(session):
        if points := await api.open_points(session, p.start, p.end):
            out.append(
                Check("maerkte", "warning", "Verkäufe der Märkte unvollständig", tuple(points))
            )
    missing = [
        f"Modul {links.LABELS[key]} ist nicht aktiv: seine Beträge fehlen"
        for key, find in (
            ("rechnungen", links.sales),
            ("eingangsrechnungen", links.purchases),
            ("bank", links.bank),
        )
        if await find(session) is None
    ]
    if missing:
        out.append(Check("quellen", "warning", "Quellen der Berechnung", tuple(missing)))
    if data.form.year != data.year:
        out.append(
            Check(
                "formular",
                "warning",
                f"Für {data.year} liegt kein Vordruck vor",
                (
                    f"Verwendet wird der Vordruck {data.form.year}. Zeilen und Kennzahlen vor dem "
                    f"Übertragen mit dem Formular {data.year} in Mein ELSTER vergleichen.",
                ),
            )
        )
    st = await _settings(session)
    if p.start.month == 1 and not data.small_business and st.small_business(data.year - 1):
        out.append(
            Check(
                "wechsel",
                "warning",
                f"{data.year - 1} warst du Kleinunternehmer",
                (
                    "Verzichtest du freiwillig auf die Regelung, trage in Zeile 12 (Kennzahl 70) "
                    f"den 01.01.{data.year} ein. Bei überschrittener Umsatzgrenze bleibt sie leer.",
                ),
            )
        )
    return out
