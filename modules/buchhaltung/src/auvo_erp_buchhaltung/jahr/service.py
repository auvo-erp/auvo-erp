"""Jahresabschluss-Check: offene Punkte aus Bank, Belegen und EÜR für ein Jahr."""

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Literal

from auvo_erp import core_api
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..eur import links
from ..eur.compute import Report, compute, money
from ..eur.models import EurManualValue
from ..eur.service import latest_closing
from ..settings import BuchhaltungSettings
from .models import KEYS, YearItem
from .rechner import Value

# § 19 Abs. 1 UStG in der Fassung ab 2025: Vorjahr und laufendes Jahr
KU_PREVIOUS, KU_CURRENT = Decimal(25000), Decimal(100000)
KU_CODES = ("E_KU", "E_UMS_STPFL", "E_UMS_FREI")
# Ausgaben, die typischerweise regelmäßig wiederkehren (§ 11 Abs. 2 Satz 2 EStG)
RECURRING = (
    "A_RAUM",
    "A_TELEKOM",
    "A_BEITRAEGE",
    "A_MIETE_BEW",
    "A_EDV",
    "A_ZINS",
    "A_ZINS_AV",
    "A_KFZ_LEAS",
    "A_KFZ_STEUVERS",
)
MONTHS = "Jan Feb Mär Apr Mai Jun Jul Aug Sep Okt Nov Dez".split()

State = Literal["ok", "open", "hint"]


@dataclass
class Item:
    """Ein Punkt der Liste. `key`: selbst abhaken; `open`: muss noch getan werden, `hint`: ansehen,
    hält den Abschluss aber nicht auf."""

    id: str
    title: str
    state: State
    details: list[str] = field(default_factory=list)
    link: str | None = None
    link_label: str | None = None
    key: str | None = None
    done: bool = False


@dataclass
class Section:
    key: str
    title: str
    items: list[Item]


def deadline(year: int) -> date | None:
    """Abgabe ohne Steuerberater: 31. Juli des Folgejahres (§ 149 Abs. 2 AO), am Wochenende der
    Montag danach (§ 108 Abs. 3 AO). Bis 2024 galten andere Fristen."""
    if year < 2025:
        return None
    day = date(year + 1, 7, 31)
    return day + timedelta(days=max(7 - day.weekday(), 0) if day.weekday() >= 5 else 0)


async def items_of(session: AsyncSession, year: int) -> dict[str, YearItem]:
    rows = await session.scalars(select(YearItem).where(YearItem.year == year))
    return {i.key: i for i in rows}


async def _item(session: AsyncSession, year: int, key: str) -> YearItem:
    item = (await items_of(session, year)).get(key)
    if item is None:
        item = YearItem(year=year, key=key)
        session.add(item)
    return item


async def set_done(session: AsyncSession, year: int, key: str, done: bool) -> None:
    item = await _item(session, year, key)
    if done != (item.done_at is not None):
        item.done_at = datetime.now(UTC) if done else None


async def store(
    session: AsyncSession, year: int, key: str, helpers: tuple[str, ...], data, values: list[Value]
) -> None:
    """Ergebnis eines Rechners als Jahreswerte ablegen (ersetzt die bisherigen) und den Punkt
    abhaken; ohne `data` alles wieder entfernen."""
    old = await session.scalars(
        select(EurManualValue).where(
            EurManualValue.year == year, EurManualValue.helper.in_(helpers)
        )
    )
    for value in old:
        await session.delete(value)  # einzeln, damit das Audit-Log es festhält
    for v in values:
        session.add(
            EurManualValue(year=year, code=v.code, amount=v.amount, note=v.note, helper=v.helper)
        )
    item = await _item(session, year, key)
    item.data = data
    item.done_at = datetime.now(UTC) if data else None


# ---------- Abschnitte ----------


def _count(id: str, n: int, one: str, many: str, none: str, link: str, label: str) -> Item:
    title = none if n == 0 else one if n == 1 else many.format(n=n)
    if n == 0:
        return Item(id, title, "ok")
    return Item(id, title, "open", link=link, link_label=label)


def _missing_months(months: frozenset[int], last: int) -> str:
    return ", ".join(MONTHS[m - 1] for m in range(1, last + 1) if m not in months)


async def _documents(session: AsyncSession, r: Report, today: date) -> Section:
    end = min(r.date_to, today)
    items: list[Item] = []
    if bank := await links.bank(session):
        n = await bank.unsettled_count(session, r.date_from, r.date_to)
        items.append(
            _count(
                "bank",
                n,
                "1 Bankbuchung ist offen oder ohne Konto",
                "{n} Bankbuchungen sind offen oder ohne Konto",
                "Alle Bankbuchungen sind zugeordnet",
                "/bank",
                "Zur Bank",
            )
        )
        behind, gaps = [], []
        for a in await bank.statement_coverage(session, r.year):
            if a.covered_until is None:
                behind.append(f"{a.name}: noch kein Auszug eingelesen")
            elif a.covered_until < end:
                behind.append(f"{a.name}: bis {core_api.format_date(a.covered_until)}")
            last = min(a.covered_until or end, end)
            if a.months and last.year == r.year:
                if missing := _missing_months(a.months, last.month):
                    gaps.append(f"{a.name}: {missing}")
        title = "Kontoauszüge reichen bis zum Jahresende"
        if end < r.date_to:
            title = f"Kontoauszüge reichen bis {core_api.format_date(end)}"
        if behind:
            # im laufenden Jahr fehlt immer etwas
            state: State = "open" if end == r.date_to else "hint"
            title = "Kontoauszüge fehlen noch"
            items.append(Item("auszuege", title, state, behind, "/bank/konten", "Zu den Konten"))
        else:
            items.append(Item("auszuege", title, "ok"))
        if gaps:
            details = [*gaps, "Private Buchungen zählen hier nicht. Fehlt ein Auszug, nachladen."]
            title = "Monate ohne geschäftliche Buchung"
            items.append(Item("monate", title, "hint", details, "/bank/konten", "Zu den Konten"))
    if purchases := await links.purchases(session):
        items.append(
            _count(
                "eingang_entwuerfe",
                await purchases.draft_count(session, r.date_to),
                "1 Eingangsrechnung oder Kleinbeleg ist noch ein Entwurf",
                "{n} Eingangsrechnungen und Kleinbelege sind noch Entwürfe",
                "Alle Eingangsrechnungen und Kleinbelege sind gebucht",
                "/eingangsrechnungen?status=draft",
                "Zu den Entwürfen",
            )
        )
        items.append(
            _count(
                "import",
                await purchases.pending_import_count(session),
                "1 Beleg im Rechnungsimport ist nicht bearbeitet",
                "{n} Belege im Rechnungsimport sind nicht bearbeitet",
                "Rechnungsimport ist abgearbeitet",
                "/eingangsrechnungen/import",
                "Zum Import",
            )
        )
    if sales := await links.sales(session):
        items.append(
            _count(
                "ausgang_entwuerfe",
                await sales.draft_count(session, r.date_to),
                "1 Rechnung ist noch ein Entwurf",
                "{n} Rechnungen sind noch Entwürfe",
                "Keine Rechnungsentwürfe",
                "/rechnungen?status=draft",
                "Zu den Entwürfen",
            )
        )
    if orders := await links.orders(session):
        items.append(
            _count(
                "auftraege",
                await orders.uninvoiced_count(session, r.date_to),
                "1 erledigter Auftrag ist nicht abgerechnet",
                "{n} erledigte Aufträge sind nicht abgerechnet",
                "Alle erledigten Aufträge sind abgerechnet",
                "/auftraege?status=uninvoiced",
                "Zu den Aufträgen",
            )
        )
    unpaid = []
    for api, noun in ((sales, "Kunden"), (purchases, "Lieferanten")):
        if api is None:
            continue
        rows = [
            x
            for x in await api.open_invoices(session)
            if x.invoice_date and r.date_from <= x.invoice_date <= r.date_to
        ]
        if rows:
            unpaid.append(f"{noun}: {len(rows)} aus {r.year} noch nicht bezahlt")
    if unpaid:
        unpaid.append("In der EÜR zählen sie erst im Jahr der Zahlung.")
        items.append(Item("unbezahlt", "Offene Rechnungen", "hint", unpaid))
    return Section("belege", "Belege und Bank", items)


CHECK_LINKS = {
    "C7": ("/buchhaltung/anlagen", "Zum Anlagenverzeichnis"),
    "C13": ("/buchhaltung/anlagen", "Zum Anlagenverzeichnis"),
    "C14": ("/buchhaltung/fahrten", "Zu den Fahrten"),
}


async def _turn_of_year(session: AsyncSession, r: Report, mine: dict[str, YearItem]) -> Item:
    """Regelmäßige Ausgaben kurz vor oder nach Silvester (§ 11 Abs. 2 Satz 2 EStG)."""
    y = r.year
    around = (
        (r, date(y, 1, 1), date(y, 1, 10), f"gehört es zu {y - 1}?"),
        (r, date(y, 12, 22), date(y, 12, 31), f"gehört es zu {y + 1}?"),
        (
            await compute(session, y - 1, date(y - 1, 12, 22), date(y - 1, 12, 31)),
            date(y - 1, 12, 22),
            date(y - 1, 12, 31),
            f"gehört es zu {y}?",
        ),
        (
            await compute(session, y + 1, date(y + 1, 1, 1), date(y + 1, 1, 10)),
            date(y + 1, 1, 1),
            date(y + 1, 1, 10),
            f"gehört es zu {y}?",
        ),
    )
    found = [
        (f.date, f"{core_api.format_date(f.date)} {f.text or f.ref}, {money(f.amount)}: {question}")
        for report, start, end, question in around
        for f in report.flows
        if f.code in RECURRING and f.date and start <= f.date <= end
    ]
    title = "Regelmäßige Zahlungen um den Jahreswechsel"
    if not found:
        return Item("zehn_tage", "Keine regelmäßigen Zahlungen um den Jahreswechsel", "ok")
    done = "zehn_tage" in mine and mine["zehn_tage"].done_at is not None
    details = [text for _, text in sorted(found)]
    details.append(
        "Miete, Versicherung und Ähnliches zählen in dem Jahr, für das sie gelten, wenn sie "
        "höchstens zehn Tage vor oder nach Silvester fällig waren und bezahlt wurden. Gehört eine "
        "Zahlung ins andere Jahr, in beiden Jahren einen Jahreswert von Hand eintragen."
    )
    return Item(
        "zehn_tage",
        title,
        "ok" if done else "hint",
        details,
        f"/buchhaltung?jahr={y}",
        "Zu den Jahreswerten",
        key="zehn_tage",
        done=done,
    )


async def _assignment(session: AsyncSession, r: Report, mine: dict[str, YearItem]) -> Section:
    # C4 (offene Bankbuchungen) steht schon bei den Belegen
    failed = [c for c in r.checks if not c.ok and c.id != "C4"]
    items = [
        Item(
            c.id,
            c.title,
            "open" if c.level == "error" else "hint",
            list(c.items),
            *CHECK_LINKS.get(c.id, (f"/buchhaltung?jahr={r.year}", "Zur EÜR")),
        )
        for c in failed
    ]
    if not failed:
        items.append(Item("pruefungen", "Prüfungen der EÜR ohne Befund", "ok"))
    items.append(await _turn_of_year(session, r, mine))
    return Section("zuordnung", "Zuordnung", items)


def _own_points(r: Report, mine: dict[str, YearItem]) -> Section:
    def total(*codes: str) -> Decimal:
        return sum((f.amount for f in r.flows if f.code in codes), Decimal(0))

    def booked(code: str) -> Decimal:
        """Schon über Belege oder Bank gebucht: dann zählte der Rechner doppelt."""
        return sum(
            (f.amount for f in r.flows if f.code == code and f.source != "manual"), Decimal(0)
        )

    details: dict[str, list[str]] = {
        "fahrten": [f"Eingetragen: {money(total('A_FREMDFZG'))}, 0,30 € je Kilometer"],
        "raeume": ["Büro, Werkstatt oder Lager in der eigenen Wohnung oder im eigenen Haus."],
        "telefon": ["Laufen die Verträge privat, zählt der betriebliche Anteil."],
        "privat_bezahlt": [
            "Betriebliche Einkäufe von privatem Konto oder privat bar bezahlt? Als Kleinbeleg "
            "oder Eingangsrechnung erfassen."
        ],
        "entnahmen": [
            "Geld oder Ware privat entnommen? Entnahmen auf dem Geschäftskonto beim Zuordnen auf "
            "„Privatentnahme“ buchen. Ware für private Zwecke zählt als Einnahme (Zeile 21)."
        ],
    }
    if amount := total("A_ARBZI", "A_HOMEOFFICE"):
        details["raeume"].append(f"Büro: {money(amount)}")
    if amount := total("A_RAUM"):
        details["raeume"].append(f"Räume (Zeile 40): {money(amount)}")
    if amount := total("A_TELEKOM"):
        details["telefon"].append(f"In der EÜR (Zeile 44): {money(amount)}")
    for key, code in (("telefon", "A_TELEKOM"), ("raeume", "A_RAUM")):
        if (amount := booked(code)) and key in mine and mine[key].data:
            details[key].append(
                f"Achtung: {money(amount)} sind schon über Belege oder Bank gebucht. Nicht doppelt "
                "ansetzen."
            )
    goto = {
        "fahrten": (f"/buchhaltung/fahrten?jahr={r.year}", "Zu den Fahrten"),
        "privat_bezahlt": ("/eingangsrechnungen/kleinbelege", "Zu den Kleinbelegen"),
        "entnahmen": (f"/buchhaltung?jahr={r.year}", "Zur EÜR"),
    }
    items = []
    for key, texts in details.items():
        done = key in mine and mine[key].done_at is not None
        link, label = goto.get(key, (None, None))
        items.append(
            Item(key, KEYS[key], "ok" if done else "open", texts, link, label, key=key, done=done)
        )
    return Section("selbst", "An alles gedacht?", items)


async def _small_business(session: AsyncSession, r: Report, today: date) -> Section:
    settings = await core_api.module_settings(session, "buchhaltung", BuchhaltungSettings)
    following = r.year + 1
    turnover = sum((f.amount for f in r.flows if f.code in KU_CODES), Decimal(0))
    running = today <= r.date_to
    so_far = " (Stand heute)" if running else ""
    details = [
        f"Umsatz {r.year}{so_far}: {money(turnover)} von höchstens {money(KU_PREVIOUS)}. Es zählt, "
        "was in dem Jahr bezahlt wurde."
    ]
    ku_next = settings.small_business(following)
    title = f"Kleinunternehmer {following}"
    state: State = "ok"
    link = label = None
    if not r.small_business:
        title = f"{r.year} nicht als Kleinunternehmer eingetragen"
    elif turnover > KU_PREVIOUS:
        state = "open"
        title = f"Ab 1.1.{following} mit Umsatzsteuer"
        details.append(
            f"Die Grenze ist überschritten. Rechnungen ab dem 1.1.{following} brauchen "
            "Umsatzsteuer. Vor der ersten Rechnung den Haken „Kleinunternehmer“ in den Firmendaten "
            "entfernen und mit dem Finanzamt klären, wie oft Voranmeldungen nötig sind."
        )
        company = await core_api.company(session)
        if company is not None and not company.small_business and not ku_next:
            state = "ok"
        link, label = "/system/firma", "Zu den Firmendaten"
    else:
        if running and turnover > KU_PREVIOUS * Decimal("0.9"):
            state = "hint"
            details.append(f"Bis zur Grenze fehlen nur noch {money(KU_PREVIOUS - turnover)}.")
        details.append(
            f"{following} gilt die Regelung weiter, bis der Umsatz im Jahr {money(KU_CURRENT)} "
            "überschreitet."
        )
        if not ku_next:
            state = "hint" if running else "open"
            details.append(
                f"In den Einstellungen des Moduls Buchhaltung fehlt {following} bei "
                "„Kleinunternehmer in den Jahren“."
            )
            link, label = "/system/module", "Zu den Modulen"
    items = [Item("ku", title, state, details, link, label)]
    if not r.small_business:
        items.append(await _returns(session, r.year, today))
    return Section("umsatzsteuer", "Umsatzsteuer", items)


async def _returns(session: AsyncSession, year: int, today: date) -> Item:
    """Voranmeldungen des Jahres (seit 0.94)."""
    from ..ustva import compute as ustva
    from ..ustva import service as ustva_service

    data = await ustva.load(session, year)
    link = f"/buchhaltung/voranmeldung?jahr={year}"
    if data.config is None:
        text = "Versteuerung und Zeitraum sind noch nicht festgelegt."
        return Item("ustva", "Voranmeldungen", "hint", [text], link, "Zur Voranmeldung")
    found = await ustva_service.states(session, data, today)
    if not found:
        text = "Vom Finanzamt befreit, die Steuer gehört nur in die Jahreserklärung."
        return Item("ustva", "Voranmeldungen", "ok", [text], None, None)
    done = [s for s in found if s.state == "filed"]
    late = [s for s in found if s.state in ("open", "overdue", "changed")]
    details = [f"{len(done)} von {len(found)} Voranmeldungen als abgegeben festgehalten."]
    if late:
        details.append("Offen: " + ", ".join(s.period.label for s in late))
    state: State = "open" if late else "ok" if len(done) == len(found) else "hint"
    return Item("ustva", "Voranmeldungen", state, details, link, "Zur Voranmeldung")


async def build(session: AsyncSession, year: int, today: date) -> dict:
    r = await compute(session, year)
    mine = await items_of(session, year)
    sections = [
        await _documents(session, r, today),
        await _assignment(session, r, mine),
        _own_points(r, mine),
        await _small_business(session, r, today),
    ]
    items = [i for s in sections for i in s.items]
    closing = await latest_closing(session, year)
    return {
        "year": year,
        "ended": today > r.date_to,
        "small_business": r.small_business,
        "profit": r.profit,
        "open": sum(1 for i in items if i.state == "open"),
        "ok": sum(1 for i in items if i.state == "ok"),
        "total": len(items),
        "sections": sections,
        "deadline": deadline(year),
        "closed_at": closing.closed_at if closing else None,
        "phone": mine["telefon"].data if "telefon" in mine else None,
        "rooms": mine["raeume"].data if "raeume" in mine else None,
    }
