"""Berechnung der EÜR nach dem Zuflussprinzip (§ 4 Abs. 3, § 11 EStG).

Quellen sind die Zahlungen mit Geldfluss im Zeitraum:
- Rechnungen (`cash_payments`): Netto auf den EÜR-Code des Erlöskontos (Modul Konten), die
  Umsatzsteuer auf E_UST; Rechnungen mit Kleinunternehmer-Kennzeichen brutto in Zeile 12,
  ebenso Altbelege ohne Steuer aus einem Kleinunternehmer-Jahr.
- Eingangsrechnungen (`cash_payments`): anteilig nach Konto und Steuersatz der Positionen,
  Netto auf den Code des Kontos, Vorsteuer auf A_VST; in Kleinunternehmer-Jahren brutto.
- Bank (`account_bookings`): Buchungen ohne Beleg mit Konto und Steuersatz.
- Märkte (`cash_payments`, `card_fees`): Umsatz am Tag des Verkaufs auf das Erlöskonto, dazu
  die einbehaltenen Gebühren (seit 0.81). Auszahlungen von PayPal und eingezahltes Bargeld sind
  keine Einnahmen und gehören in der Bank auf Geldtransit (1360).
- Anlagenverzeichnis: AfA, Sonderabschreibung und Restbuchwerte (seit 0.64), nur bei zwölf
  Monaten.
- Fahrtenliste: 0,30 € je Kilometer am Tag der Fahrt (seit 0.67).
- Jahreswerte von Hand (Pauschalen, Korrekturen), nur bei zwölf Monaten.

Skonto, Ausbuchungen, Verrechnungen und Umbuchungen bewegen kein Geld und fehlen schon in den
Quellen. Was keinem Code zugeordnet werden kann, landet in „nicht zugeordnet“ (Prüfung C2);
dann ist die Auswertung vorläufig.

Übertragen aus dem Dolibarr-Modul AuVo EÜR (Rechenregeln und Prüfungen C0–C11).
"""

import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from auvo_erp import core_api
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import public as konten
from ..anlagen.models import FixedAsset
from ..settings import BuchhaltungSettings
from . import links
from .forms import AFA_CODES, EXPENSE_LINE, FORMS, INCOME_LINE, PROFIT_LINE, Form
from .models import EurManualValue

CENT = Decimal("0.01")
ZERO = Decimal("0.00")
NZ_IN, NZ_OUT = "NZ_IN", "NZ_OUT"
UNASSIGNED = {NZ_IN: "Nicht zugeordnete Einnahmen", NZ_OUT: "Nicht zugeordnete Ausgaben"}
GWG_LIMIT = Decimal("800")
FEE_ACCOUNT = "4970"  # Nebenkosten des Geldverkehrs
# Autokosten, die mit der Kilometerpauschale abgegolten wären (Prüfung C14)
CAR_CODES = {"A_KFZ_LEAS", "A_KFZ_STEUVERS", "A_KFZ_SONST", "A_FREMDFZG"}
SOURCES = {
    "rechnungen": "Rechnungen",
    "eingangsrechnungen": "Eingangsrechnungen",
    "bank": "Bank",
    "maerkte": "Märkte",
    "assets": "Anlagenverzeichnis",
    "trips": "Fahrtenliste",
    "manual": "Jahreswert",
}
Source = Literal["rechnungen", "eingangsrechnungen", "bank", "maerkte", "assets", "trips", "manual"]


def direction(code: str) -> int:
    """Richtung eines Codes: Einnahmen und Einlagen zählen Zuflüsse positiv, alles andere
    (Ausgaben, Entnahmen, nicht gewinnwirksame Abflüsse) Abflüsse."""
    return 1 if code.startswith("E_") or code in (NZ_IN, "P_EINLAGE") else -1


def vat_code(code: str) -> str:
    return "E_UST" if code.startswith("E_") else "A_VST"


def form_for(year: int) -> Form:
    """Formular des Jahres, sonst das nächstliegende (Prüfung C11 meldet es)."""
    return FORMS.get(year) or FORMS[min(FORMS, key=lambda y: (abs(y - year), -y))]


@dataclass(frozen=True)
class Flow:
    """Ein Betrag auf einem Code, in der Richtung des Codes (Ausgaben positiv)."""

    code: str
    amount: Decimal
    source: Source
    date: date | None
    ref: str
    text: str | None = None
    link: str | None = None
    account: str | None = None
    note: str | None = None
    ref_id: uuid.UUID | None = None  # Eingangsrechnung (Prüfung C7)


@dataclass(frozen=True)
class Check:
    id: str
    ok: bool
    level: Literal["error", "warning"]
    title: str
    items: tuple[str, ...] = ()


@dataclass(frozen=True)
class LineValue:
    number: int
    label: str
    section: str
    abz: Decimal
    nabz: Decimal
    manual: bool
    twocol: bool
    total: bool


@dataclass
class Report:
    year: int
    date_from: date
    date_to: date
    form: Form
    small_business: bool
    lines: list[LineValue] = field(default_factory=list)
    checks: list[Check] = field(default_factory=list)
    flows: list[Flow] = field(default_factory=list)

    @property
    def full_year(self) -> bool:
        return self.date_from == date(self.year, 1, 1) and self.date_to == date(self.year, 12, 31)

    @property
    def preliminary(self) -> bool:
        return any(not c.ok and c.level == "error" for c in self.checks)

    def line_value(self, number: int) -> Decimal:
        return next((ln.abz for ln in self.lines if ln.number == number), ZERO)

    @property
    def profit(self) -> Decimal:
        return self.line_value(PROFIT_LINE)

    @property
    def income(self) -> Decimal:
        """Summe der Betriebseinnahmen (seit 0.2, für das Dashboard)."""
        return self.line_value(INCOME_LINE)

    @property
    def expenses(self) -> Decimal:
        return self.line_value(EXPENSE_LINE)

    def monthly_profit(self) -> list[tuple[date, Decimal]]:
        """Gewinn je Monat im Zeitraum (seit 0.2): die Zahlungen eines Monats durch dieselbe
        Zeilenrechnung. Beträge ohne Datum (Jahreswerte von Hand) fehlen darin."""
        out = []
        month = self.date_from.replace(day=1)
        while month <= self.date_to:
            following = date(month.year + month.month // 12, month.month % 12 + 1, 1)
            flows = [f for f in self.flows if f.date and month <= f.date < following]
            lines = build_lines(self.form, flows)
            out.append((month, next((ln.abz for ln in lines if ln.number == PROFIT_LINE), ZERO)))
            month = following
        return out

    def line_codes(self, number: int) -> set[str]:
        return {c for c, d in self.form.codes.items() if d.line == number}

    def flows_for(self, *, line: int | None = None, code: str | None = None) -> list[Flow]:
        codes = self.line_codes(line) if line is not None else {code}
        return [f for f in self.flows if f.code in codes]

    def snapshot(self) -> dict[str, list[str]]:
        """Zeilen für den Abschluss: {"98": ["1234.56", "0.00"]}."""
        return {str(ln.number): [str(ln.abz), str(ln.nabz)] for ln in self.lines}


def money(v: Decimal) -> str:
    return core_api.format_money(v) + " €"


class _Builder:
    def __init__(self, session: AsyncSession, report: Report) -> None:
        self.session = session
        self.report = report
        self.form = report.form
        self.channels: dict[str, list[Decimal]] = defaultdict(lambda: [ZERO, ZERO])
        self.codes: dict[str, tuple[str | None, str | None]] = {}
        self.parties: dict[uuid.UUID, str] = {}
        self.gwg: list[str] = []
        self.ku_mismatch = 0

    async def code_of(self, account: str | None) -> tuple[str | None, str | None]:
        """EÜR-Code eines Kontos und sonst der Grund, warum es keinen gibt."""
        if account is None:
            return None, "Position ohne Konto"
        if account not in self.codes:
            info = await konten.get_account(self.session, account)
            if info is None:
                self.codes[account] = (None, f"Konto {account} gibt es nicht")
            elif not info.eur_code:
                self.codes[account] = (None, f"Konto {account} ohne EÜR-Code")
            elif info.eur_code not in self.form.codes:
                self.codes[account] = (None, f"EÜR-Code {info.eur_code} fehlt im Formular")
            else:
                self.codes[account] = (info.eur_code, None)
        return self.codes[account]

    async def party(self, party_id: uuid.UUID | None) -> str | None:
        if party_id is None:
            return None
        if party_id not in self.parties:
            p = await core_api.get_party(self.session, party_id)
            self.parties[party_id] = p.display_name if p else ""
        return self.parties[party_id] or None

    def header(self, source: str, cash: Decimal) -> None:
        self.channels[source][0] += cash

    def add(self, code: str | None, cash: Decimal, source: Source, **detail) -> None:
        """Zu- (positiv) oder Abfluss (negativ) auf einen Code buchen; ohne Code nicht
        zugeordnet."""
        if cash == 0:
            return
        if code is None:
            code = NZ_IN if cash > 0 else NZ_OUT
        self.channels[source][1] += cash
        self.report.flows.append(Flow(code, direction(code) * cash, source, **detail))

    def ku_code(self, code: str) -> str:
        c = self.form.codes.get(code)
        return "E_KU" if c is not None and c.ku_line else code

    def split(self, code: str, cash: Decimal, tax: Decimal, gross: bool, source: Source, **d):
        """Netto auf den Code, Steuer auf E_UST/A_VST; brutto, wenn die Vorsteuer nicht zählt
        (Kleinunternehmer, § 15 Abs. 1a UStG) oder bei Entnahmen und Einlagen. Auch beim Kauf
        von Anlagevermögen (nicht gewinnwirksam) ist die Vorsteuer eine Betriebsausgabe."""
        c = self.form.codes.get(code)
        if gross or tax == 0 or (c is not None and c.gross) or code.startswith("P_"):
            self.add(code, cash, source, **d)
            return
        self.add(code, cash - tax, source, **d)
        self.add(vat_code(code), tax, source, **d)

    # ---------- Quellen ----------

    async def untaxed_sale(self, p, st, d: dict) -> None:
        """Einnahme ohne Umsatzsteuer: je Steuerfall ein Erlöskonto, Waren und Leistungen in EU
        und Drittland getrennt (seit 0.96)."""
        for service, amount in ((False, p.amount - p.services), (True, p.services)):
            if not amount:
                continue
            account = st.untaxed_revenue(p.tax_case, service)
            code, note = await self.code_of(account)
            part = d | {"account": account}
            if code is None:
                self.add(None, amount, "rechnungen", **part, note=note)
            else:
                self.add(code, amount, "rechnungen", **part)

    async def sales(self, api) -> None:
        r = self.report
        st = await konten.settings(self.session)
        for p in await api.cash_payments(self.session, r.date_from, r.date_to):
            # Altbelege tragen kein Kennzeichen: ohne Steuer aus einem Kleinunternehmer-Jahr
            small = p.small_business or (
                p.legacy_untaxed and st.small_business(p.invoice_date.year)
            )
            if small != r.small_business:
                self.ku_mismatch += 1
            account = st.revenue_small_business if small else st.revenue
            d = dict(
                date=p.paid_on,
                ref=p.invoice_number or "Rechnung",
                text=await self.party(p.party_id),
                link=f"/rechnungen/{p.invoice_id}",
                account=account,
            )
            self.header("rechnungen", p.amount)
            if p.tax_case:
                await self.untaxed_sale(p, st, d)
                continue
            code, note = await self.code_of(account)
            if code is None:
                self.add(None, p.amount, "rechnungen", **d, note=note)
            elif small:
                self.add(self.ku_code(code), p.amount, "rechnungen", **d)
            else:
                self.add(code, p.net, "rechnungen", **d)
                self.add(vat_code(code), p.vat, "rechnungen", **d)

    async def purchases(self, api) -> None:
        r = self.report
        gwg_checked: set[uuid.UUID] = set()
        for p in await api.cash_payments(self.session, r.date_from, r.date_to):
            self.header("eingangsrechnungen", -p.amount)
            base = dict(
                date=p.paid_on,
                ref=p.invoice_number or p.supplier_name or "Eingangsrechnung",
                text=p.supplier_name or await self.party(p.party_id),
                link=f"/eingangsrechnungen/{p.invoice_id}",
                ref_id=p.invoice_id,
            )
            for part in p.parts:
                d = base | {"account": part.account}
                code, note = await self.code_of(part.account)
                cash = -(part.net + part.vat)
                if code is None:
                    self.add(None, cash, "eingangsrechnungen", **d, note=note)
                    continue
                if code == "A_GWG" and p.invoice_id not in gwg_checked:
                    gwg_checked.add(p.invoice_id)
                    await self.check_gwg(api, p.invoice_id)
                self.split(code, cash, -part.vat, r.small_business, "eingangsrechnungen", **d)

    async def check_gwg(self, api, invoice_id: uuid.UUID) -> None:
        inv = await api.get_invoice(self.session, invoice_id)
        for ln in inv.lines if inv else ():
            if ln.account is None or (await self.code_of(ln.account))[0] != "A_GWG":
                continue
            unit = ln.unit_price / (1 + ln.tax_rate / 100) if inv.prices_gross else ln.unit_price
            if unit > GWG_LIMIT:
                ref = inv.number or inv.supplier_number or "Eingangsrechnung"
                self.gwg.append(
                    f"{ref}: „{ln.name}“ {money(unit)} netto je Stück über {money(GWG_LIMIT)} "
                    "(GWG-Grenze, ggf. AfA statt Sofortabzug)"
                )

    async def bank(self, api) -> None:
        r = self.report
        for b in await api.account_bookings(self.session, r.date_from, r.date_to):
            d = dict(
                date=b.booking_date,
                ref=b.bank_account_name,
                text=" – ".join(x for x in (b.counterparty_name, b.text) if x) or None,
                account=b.account,
            )
            self.header("bank", b.amount)
            code, note = await self.code_of(b.account)
            if code is None:
                self.add(None, b.amount, "bank", **d, note=note or "Ohne Konto erledigt")
                continue
            if r.small_business and code.startswith("E_"):
                code = self.ku_code(code)
            tax = ZERO
            if b.tax_rate and not r.small_business:
                tax = (b.amount * b.tax_rate / (100 + b.tax_rate)).quantize(CENT, ROUND_HALF_UP)
            self.split(code, b.amount, tax, r.small_business, "bank", **d)

    async def markets(self, api) -> None:
        r = self.report
        st = await konten.settings(self.session)
        revenue = st.revenue_small_business if r.small_business else st.revenue
        for p in await api.cash_payments(self.session, r.date_from, r.date_to):
            d = dict(
                date=p.day,
                ref=p.market_name,
                text="Verkäufe am Stand",
                link=f"/maerkte/{p.market_id}?tab=verkaeufe",
                account=revenue,
            )
            self.header("maerkte", p.amount)
            code, note = await self.code_of(revenue)
            if code is not None and p.tax_rate is None and not r.small_business:
                code, note = None, "Steuersatz fehlt, Verkäufe noch einmal holen"
            if code is None:
                self.add(None, p.amount, "maerkte", **d, note=note)
            elif r.small_business:
                self.add(self.ku_code(code), p.amount, "maerkte", **d)
            else:
                tax = (p.amount * p.tax_rate / (100 + p.tax_rate)).quantize(CENT, ROUND_HALF_UP)
                self.split(code, p.amount, tax, False, "maerkte", **d)
        for f in await api.card_fees(self.session, r.date_from, r.date_to):
            code, note = await self.code_of(FEE_ACCOUNT)
            self.header("maerkte", -f.amount)
            self.add(
                code,
                -f.amount,
                "maerkte",
                date=f.day,
                ref=f.market_name,
                text="Gebühren für Kartenzahlungen",
                link=f"/maerkte/{f.market_id}?tab=abschluss",
                account=FEE_ACCOUNT,
                note=note,
            )

    async def assets(self) -> None:
        from ..anlagen import service as anlagen

        r = self.report
        for a, v in await anlagen.values(self.session, r.year):
            afa = "A_AFA_IMMAT" if a.group == "immateriell" else "A_AFA_BEW"
            for code, amount, text in (
                (afa, v.afa, "Abschreibung"),
                ("A_SONDER_AFA", v.special, "Sonderabschreibung § 7g Abs. 5 EStG"),
                ("A_RESTBW", v.disposed, "Restbuchwert beim Abgang"),
            ):
                if amount:
                    link = f"/buchhaltung/anlagen?jahr={r.year}"
                    r.flows.append(Flow(code, amount, "assets", None, a.name, text=text, link=link))

    async def trips(self) -> None:
        """Fahrten mit dem privaten Auto; sie haben ein Datum und zählen auch im Zwischenstand."""
        from ..fahrten import service as fahrten

        r = self.report
        for t in await fahrten.trips(self.session, r.date_from, r.date_to):
            text = f"{t.purpose}, {fahrten.number(t.km)} km"
            link = f"/buchhaltung/fahrten?jahr={t.day.year}"
            r.flows.append(
                Flow("A_FREMDFZG", t.amount, "trips", t.day, t.destination, text=text, link=link)
            )

    async def manual(self) -> None:
        r = self.report
        rows = await self.session.scalars(
            select(EurManualValue)
            .where(EurManualValue.year == r.year)
            .order_by(EurManualValue.code, EurManualValue.created_at)
        )
        for m in rows:
            r.flows.append(Flow(m.code, m.amount, "manual", None, "Jahreswert", text=m.note))


def build_lines(form: Form, flows: list[Flow]) -> list[LineValue]:
    """Zeilen des Formulars aus den Beträgen je Code; Summenzeilen in Zeilenfolge."""
    abz: dict[int, Decimal] = defaultdict(lambda: ZERO)
    nabz: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for f in flows:
        c = form.codes.get(f.code)
        if c is None or c.line is None:
            continue
        if c.split is not None:
            part = (f.amount * c.split).quantize(CENT, ROUND_HALF_UP)
            abz[c.line] += part
            nabz[c.line] += f.amount - part
        elif c.col == "nabz":
            nabz[c.line] += f.amount
        else:
            abz[c.line] += f.amount
    out = []
    for number, ln in form.lines.items():
        if ln.total:
            abz[number] = sum((sign * abz[n] for n, sign in ln.total.items()), ZERO)
        out.append(
            LineValue(
                number,
                ln.label,
                ln.section,
                abz[number].quantize(CENT),
                nabz[number].quantize(CENT),
                ln.manual,
                ln.twocol,
                bool(ln.total),
            )
        )
    return out


async def compute(
    session: AsyncSession, year: int, date_from: date | None = None, date_to: date | None = None
) -> Report:
    """EÜR des Steuerjahres; ein Zeitraum innerhalb des Jahres zeigt einen Zwischenstand
    (ohne Jahreswerte von Hand)."""
    settings = await core_api.module_settings(session, "buchhaltung", BuchhaltungSettings)
    report = Report(
        year=year,
        date_from=date_from or date(year, 1, 1),
        date_to=date_to or date(year, 12, 31),
        form=form_for(year),
        small_business=settings.small_business(year),
    )
    b = _Builder(session, report)
    apis = {
        "rechnungen": await links.sales(session),
        "eingangsrechnungen": await links.purchases(session),
        "bank": await links.bank(session),
    }
    if apis["rechnungen"]:
        await b.sales(apis["rechnungen"])
    if apis["eingangsrechnungen"]:
        await b.purchases(apis["eingangsrechnungen"])
    if apis["bank"]:
        await b.bank(apis["bank"])
    markets = await links.markets(session)
    if markets:
        await b.markets(markets)
    await b.trips()
    if report.full_year:
        await b.assets()
        await b.manual()
    report.lines = build_lines(report.form, report.flows)
    report.checks = await _checks(session, b, apis)
    if markets:
        items = tuple(await markets.open_points(session, report.date_from, report.date_to))
        report.checks.append(
            Check("C15", not items, "warning", "Verkäufe der Märkte vollständig", items)
        )
    return report


async def _checks(session: AsyncSession, b: _Builder, apis: dict) -> list[Check]:
    r = b.report
    checks = []

    # C0 Erlöskonten mit EÜR-Code (ohne sie landen alle Einnahmen in „nicht zugeordnet“)
    items = []
    if apis["rechnungen"]:
        st = await konten.settings(session)
        for label, number in (
            ("Erlöskonto", st.revenue),
            ("Erlöskonto Kleinunternehmer", st.revenue_small_business),
        ):
            if (note := (await b.code_of(number))[1]) is not None:
                items.append(f"{label}: {note} (System → Module → Konten)")
    checks.append(Check("C0", not items, "error", "Kontenzuordnung vorhanden", tuple(items)))

    # C1 Kassenabstimmung je Quelle
    items = [
        f"{SOURCES[s]}: Zahlungen {money(head)} ≠ zugeordnet {money(pieces)}"
        for s, (head, pieces) in b.channels.items()
        if head != pieces
    ]
    checks.append(
        Check(
            "C1",
            not items,
            "error",
            "Kassenabstimmung: Summe der Zahlungen = Summe aller Zuordnungen",
            tuple(items),
        )
    )

    # C2 nicht zugeordnete Beträge
    unassigned = [f for f in r.flows if f.code in UNASSIGNED]
    items = [
        f"{core_api.format_date(f.date)} {SOURCES[f.source]} {f.ref}: {money(f.amount)} – {f.note}"
        for f in unassigned
        if f.date is not None
    ]
    totals = {c: sum((f.amount for f in unassigned if f.code == c), ZERO) for c in UNASSIGNED}
    checks.append(
        Check(
            "C2",
            not items,
            "error",
            f"Nicht zugeordnete Beträge (Einnahmen {money(totals[NZ_IN])}, "
            f"Ausgaben {money(totals[NZ_OUT])})",
            tuple(items),
        )
    )

    # C4 Bankbuchungen, die fehlen würden
    if apis["bank"]:
        n = await apis["bank"].unsettled_count(session, r.date_from, r.date_to)
        items = (
            [f"{n} Buchung(en) im Zeitraum noch offen oder ohne Konto erledigt (Bank)"] if n else []
        )
        checks.append(Check("C4", not n, "error", "Bankbuchungen ohne Zahlungsbeleg", tuple(items)))

    # C6 GWG über der Grenze
    checks.append(
        Check(
            "C6",
            not b.gwg,
            "warning",
            f"Geringwertige Wirtschaftsgüter über {money(GWG_LIMIT)} netto",
            tuple(b.gwg),
        )
    )

    # C7 Anlagenkäufe, die im Anlagenverzeichnis fehlen / Zeitraum ohne Jahreswerte
    if r.full_year:
        register = list(await session.scalars(select(FixedAsset)))
        by_hand = {f.code for f in r.flows if f.source == "manual"} & set(AFA_CODES)
        items = []
        if register or not by_hand:  # sonst wird die AfA noch ganz von Hand geführt
            linked = {a.invoice_id for a in register}
            missing: dict[uuid.UUID, list] = {}
            loose = ZERO
            for f in r.flows:
                if f.code != "N_AV_KAUF":
                    continue
                if f.ref_id is None:
                    loose += f.amount
                elif f.ref_id not in linked:
                    entry = missing.setdefault(f.ref_id, [f.ref, f.text, ZERO])
                    entry[2] += f.amount
            items = [
                f"{ref}{f' ({who})' if who else ''}: Kauf über {money(amount)} fehlt im "
                "Anlagenverzeichnis"
                for ref, who, amount in missing.values()
                if amount > 0
            ]
            if loose > 0 and not any(
                a.invoice_id is None and a.acquired_on.year == r.year for a in register
            ):
                items.append(
                    f"Bankbuchungen über {money(loose)} auf Anlagekonten, aber kein Zugang ohne "
                    f"Rechnung im Anlagenverzeichnis {r.year}"
                )
        checks.append(
            Check("C7", not items, "warning", "Anlagenkäufe im Anlagenverzeichnis", tuple(items))
        )

        # C13 dieselbe AfA von Hand und aus dem Verzeichnis
        codes = {f.code for f in r.flows if f.source == "assets"}
        double = by_hand & codes
        checks.append(
            Check(
                "C13",
                not double,
                "warning",
                "Abschreibung nicht doppelt erfasst",
                ("AfA steht im Anlagenverzeichnis und als Jahreswert von Hand; beides zählt",)
                if double
                else (),
            )
        )
    else:
        checks.append(
            Check(
                "C7",
                False,
                "warning",
                "Jahreswerte (AfA, Pauschalen) nicht enthalten",
                (
                    "Der Zeitraum umfasst keine zwölf Monate. Jahreswerte von Hand zählen nur "
                    "für das ganze Jahr.",
                ),
            )
        )

    # C14 Autokosten neben der Kilometerpauschale
    items = []
    if any(f.source == "trips" for f in r.flows):
        items = [
            f"{SOURCES[f.source]} {f.ref}: {money(f.amount)}"
            for f in r.flows
            if f.source != "trips" and f.code in CAR_CODES and f.amount > 0
        ]
        if items:
            items.insert(
                0,
                "Mit 0,30 € je Kilometer sind Sprit, Versicherung und Reparaturen des privaten "
                "Autos abgegolten. Diese Beträge nur ansetzen, wenn sie etwas anderes betreffen:",
            )
    checks.append(
        Check("C14", not items, "warning", "Autokosten nicht doppelt erfasst", tuple(items))
    )

    # C9 Kleinunternehmer-Einstellung
    items = []
    if b.ku_mismatch:
        items.append(
            f"{b.ku_mismatch} Zahlung(en) zu Rechnungen, deren Kleinunternehmer-Kennzeichen "
            "nicht zur Einstellung des Jahres passt (Einnahmen zählen nach der Rechnung)"
        )
    if r.year == date.today().year and (company := await core_api.company(session)):
        if r.small_business and not company.small_business:
            items.append(
                "Jahr ist als Kleinunternehmer-Jahr eingestellt, in den Firmendaten aber nicht"
            )
        elif not r.small_business and company.small_business:
            items.append(
                "Firmendaten: Kleinunternehmer, das Jahr ist aber nicht als Kleinunternehmer-Jahr "
                "eingestellt (System → Module → EÜR)"
            )
    checks.append(Check("C9", not items, "warning", "Kleinunternehmer-Einstellung", tuple(items)))

    # C11 Formular des Steuerjahres
    ok = r.form.year == r.year
    items = (
        ()
        if ok
        else (
            f"Für {r.year} liegt kein Formular vor, verwendet wird die Anlage EÜR {r.form.year}. "
            f"Zeilennummern und -texte vor der Übernahme mit dem amtlichen Vordruck {r.year} "
            "abgleichen.",
        )
    )
    checks.append(Check("C11", ok, "warning", "Formular des Steuerjahres", items))

    # C12 Module, deren Zahlungen fehlen
    items = [
        f"Modul {links.LABELS[m]} ist nicht aktiv: seine Zahlungen fehlen"
        for m, api in apis.items()
        if api is None
    ]
    checks.append(Check("C12", not items, "warning", "Quellen der Auswertung", tuple(items)))
    return checks
