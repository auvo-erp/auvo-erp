"""Umsätze für die Umsatzsteuer-Voranmeldung (seit 0.94): wann welcher Betrag zu welchem
Steuersatz zählt (§§ 13, 17, 20 UStG).

- Ist-Versteuerung: jede Zahlung am Zahltag.
- Soll-Versteuerung: die Rechnung am Ende der Leistung. Was vorher bezahlt wurde, zählt schon am
  Zahltag (§ 13 Abs. 1 Nr. 1 Buchst. a Satz 4), am Leistungstag nur noch der Rest. Skonto und
  Ausbuchungen mindern am Tag der Ausbuchung, Rechnungskorrekturen an ihrem Datum.
- Storno: am Datum des Stornos. Ersetzt eine neue Rechnung mit demselben Leistungsdatum die
  stornierte, am Leistungstag, sonst zählte die Leistung dort doppelt.
- Welche Art gilt, richtet sich nach dem Jahr der Leistung: Beim Wechsel wird so nichts doppelt
  und nichts gar nicht versteuert (§ 20 Satz 3).
- Lieferungen und Leistungen an Unternehmen in der EU (seit 0.96) zählen unabhängig von Zahlung
  und Versteuerungsart (§ 18b): Leistungen am Leistungstag, Waren mit der Rechnung, spätestens am
  Ende des Monats nach der Lieferung. Abschläge zählen erst mit der Schlussrechnung.
- Kleinunternehmer (§ 19): Anzahlungen zählen erst mit der Leistung (Anleitung zu Zeile 23).
"""

import uuid
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from . import service
from .models import WRITE_OFFS, Deduction, Invoice, Payment

CENT = Decimal("0.01")
ZERO = Decimal("0.00")
# je Steuersatz (ohne Umsatzsteuer auch nach Ware und Leistung): [brutto, Steuer]
Key = tuple[Decimal, bool]
Sums = dict[Key, list[Decimal]]


@dataclass(frozen=True)
class VatEvent:
    """Umsatz (oder Minderung, dann negativ) an einem Tag zu einem Steuersatz."""

    day: date
    invoice_id: uuid.UUID
    invoice_number: str
    party_id: uuid.UUID
    tax_rate: Decimal
    net: Decimal
    vat: Decimal
    # payment | service | write_off | cancellation | credit_note
    reason: str
    # ohne Umsatzsteuer nach § 19 UStG
    small_business: bool
    # Altbeleg ohne Steuer, ob als Kleinunternehmer weiß nur der Aufrufer
    legacy_untaxed: bool
    invoice_date: date
    # Forderungsausfall (§ 17 Abs. 2 Nr. 1 Satz 1), gehört zusätzlich in Kennzahl 50
    uncollectible: bool = False
    # ohne Umsatzsteuer (seit 0.96): eu | export | reverse | exempt, bei EU und Drittland getrennt
    # nach Ware und Leistung
    tax_case: str | None = None
    is_service: bool = False
    # USt-IdNr. des Kunden laut Rechnung (seit 0.98, für die Zusammenfassende Meldung)
    vat_id: str | None = None


def _service_end(inv: Invoice) -> date:
    return inv.service_date_end or inv.service_date


def _total(inv: Invoice) -> Sums:
    """Ganzer Beleg je Steuersatz."""
    if inv.small_business:
        return {(ZERO, False): [inv.total_gross, ZERO]}
    groups = service.totals_of(inv).vat_groups
    if sum((g.gross for g in groups), ZERO) != inv.total_gross:  # Altbeleg, Summen vom Original
        rate = max(groups, key=lambda g: abs(g.gross)).rate if groups else ZERO
        return {(rate if inv.total_vat else ZERO, False): [inv.total_gross, inv.total_vat]}
    return {(g.rate, g.is_service): [g.gross, g.vat] for g in groups}


def _eu_day(inv: Invoice, service: bool) -> date:
    """Tag, an dem ein Umsatz mit einem Unternehmen in der EU zu melden ist (§ 18b UStG)."""
    end = _service_end(inv)
    if service:
        return end
    after_next = (end.replace(day=1) + timedelta(days=62)).replace(day=1)
    return max(end, min(inv.invoice_date, after_next - timedelta(days=1)))


def _add(sums: Sums, other: Sums, sign: int = 1) -> Sums:
    out = {key: list(v) for key, v in sums.items()}
    for key, (gross, vat) in other.items():
        entry = out.setdefault(key, [ZERO, ZERO])
        entry[0] += sign * gross
        entry[1] += sign * vat
    return out


def _split(amount: Decimal, sums: Sums) -> Sums:
    """Betrag im Verhältnis der Steuersätze teilen; Rundungsrest beim größten Satz."""
    total = sum((g for g, _ in sums.values()), ZERO)
    if total == 0:
        return {next(iter(sums), (ZERO, False)): [amount, ZERO]}
    out = {
        key: [(amount * g / total).quantize(CENT), (amount * v / total).quantize(CENT)]
        for key, (g, v) in sums.items()
    }
    biggest = max(out, key=lambda k: abs(out[k][0]))
    out[biggest][0] += amount - sum((g for g, _ in out.values()), ZERO)
    return out


class _Events:
    def __init__(self, finals: dict[uuid.UUID, Invoice], on_payment: Callable[[int], bool]):
        self.finals = finals  # Abschlag → Schlussrechnung, die ihn abzieht
        self.on_payment = on_payment
        self.out: list[VatEvent] = []

    def add(self, inv: Invoice, day: date, sums: Sums, reason: str, bad: bool = False) -> None:
        for (rate, is_service), (gross, vat) in sums.items():
            if gross == 0 and vat == 0:
                continue
            self.out.append(
                VatEvent(
                    day=day,
                    invoice_id=inv.id,
                    invoice_number=inv.number or "",
                    party_id=inv.party_id,
                    tax_rate=rate,
                    net=gross - vat,
                    vat=vat,
                    reason=reason,
                    small_business=inv.small_business,
                    legacy_untaxed=inv.legacy and inv.total_vat == 0,
                    invoice_date=inv.invoice_date,
                    uncollectible=bad,
                    tax_case=inv.tax_case,
                    is_service=is_service,
                    vat_id=inv.vat_id,
                )
            )

    def due(self, inv: Invoice) -> Sums:
        """Zu zahlender Teil: Beleg ohne die abgezogenen Abschläge."""
        sums = _total(inv)
        for d in inv.deductions:
            sums = _add(sums, _total(self.advances[d.advance_id]), -1)
        return sums

    advances: dict[uuid.UUID, Invoice]

    def rest(self, inv: Invoice) -> Sums:
        """Was am Leistungstag noch zu versteuern ist: ganzer Beleg ohne alles davor."""
        end = _service_end(inv)
        sums = _total(inv)
        parts = [(self.advances[d.advance_id], True) for d in inv.deductions] + [(inv, False)]
        for doc, advance in parts:
            shares = _total(doc) if advance else self.due(doc)
            for p in doc.payments:
                if p.method != "offset" and p.paid_on < end:
                    sums = _add(sums, _split(p.amount, shares), -1)
        return sums

    def cash(self, inv: Invoice, sums: Sums, before: date | None, not_before: date | None) -> None:
        """Zahlungen am Zahltag; `before`: nur davor, `not_before`: steuerfreie frühestens hier."""
        for p in inv.payments:
            if p.method in (*WRITE_OFFS, "offset") or (before and p.paid_on >= before):
                continue
            day = max(p.paid_on, not_before) if not_before else p.paid_on
            self.add(inv, day, _split(p.amount, sums), "payment")

    def write_offs(self, inv: Invoice, sums: Sums, since: date) -> None:
        for p in inv.payments:
            if p.method in WRITE_OFFS and p.paid_on >= since:
                bad = p.method == "bad_debt"
                self.add(inv, p.paid_on, _split(-p.amount, sums), "write_off", bad)

    def eu(self, inv: Invoice, original: Invoice | None, replaced: bool) -> None:
        """Belege an Unternehmen in der EU: ganzer Betrag am Meldetag, Zahlungen zählen nicht."""
        if (original or inv).kind == "advance":
            return  # zählt mit der Schlussrechnung
        for key, value in _total(inv).items():
            day = _eu_day(original or inv, key[1])
            if original is not None and not replaced:  # Änderung zählt, wenn sie eintritt (§ 17)
                day = max(day, inv.invoice_date)
            self.add(inv, day, {key: value}, "service" if original is None else inv.kind)
        self.write_offs(inv, self.due(inv), _service_end(inv))

    def advance(self, inv: Invoice) -> None:
        final = self.finals.get(inv.id)
        end = _service_end(final) if final else None
        if inv.small_business and final is None:
            return  # steuerfrei, zählt erst mit der Leistung
        start = end if inv.small_business else None
        if final is None or self.on_payment(end.year):
            self.cash(inv, _total(inv), None, start)
        else:
            self.cash(inv, _total(inv), end, start)
            self.write_offs(inv, _total(inv), end)

    def invoice(self, inv: Invoice) -> None:
        end = _service_end(inv)
        sums = self.due(inv)
        start = end if inv.small_business else None
        if self.on_payment(end.year):
            self.cash(inv, sums, None, start)
            return
        self.cash(inv, sums, end, start)
        self.add(inv, end, self.rest(inv), "service")
        self.write_offs(inv, sums, end)

    def correction(self, inv: Invoice, original: Invoice | None, replaced: bool) -> None:
        """Storno und Rechnungskorrektur."""
        end = _service_end(original or inv)
        if (original is not None and original.kind == "advance") or self.on_payment(end.year):
            self.cash(inv, _total(inv), None, None)
            return
        day = end if replaced else max(inv.invoice_date, end)
        if inv.kind == "cancellation" and original is not None:
            self.add(inv, day, _add({}, self.rest(original), -1), "cancellation")
        else:
            self.add(inv, day, _total(inv), inv.kind)


_LOAD = (
    selectinload(Invoice.lines),
    selectinload(Invoice.deductions),
    selectinload(Invoice.payments),
)


async def _load(session: AsyncSession, ids: Iterable[uuid.UUID | None]) -> dict:
    wanted = {i for i in ids if i is not None}
    if not wanted:
        return {}
    rows = await session.scalars(select(Invoice).where(Invoice.id.in_(wanted)).options(*_LOAD))
    return {i.id: i for i in rows}


async def vat_events(
    session: AsyncSession,
    date_from: date,
    date_to: date,
    on_payment: Callable[[int], bool],
) -> list[VatEvent]:
    """Umsätze im Zeitraum (beide Tage eingeschlossen). `on_payment(Jahr der Leistung)` sagt, ob
    nach vereinnahmten Entgelten versteuert wird."""
    end = func.coalesce(Invoice.service_date_end, Invoice.service_date)
    paid = select(Payment.invoice_id).where(Payment.paid_on.between(date_from, date_to))
    sealed = Invoice.finalized_at.is_not(None)
    ids = set(
        await session.scalars(
            select(Invoice.id).where(
                sealed,
                or_(
                    end.between(date_from, date_to),
                    Invoice.invoice_date.between(date_from, date_to),
                    Invoice.id.in_(paid),
                ),
            )
        )
    )
    # Abschläge einer Schlussrechnung, deren Leistung im Zeitraum liegt (steuerfreie zählen dort)
    ids |= set(
        await session.scalars(select(Deduction.advance_id).where(Deduction.invoice_id.in_(ids)))
    )
    docs = await _load(session, ids)
    originals = await _load(session, (d.cancels_id for d in docs.values()))
    rows = await session.execute(
        select(Deduction.advance_id, Deduction.invoice_id)
        .join(Invoice, Invoice.id == Deduction.invoice_id)
        .where(
            Deduction.advance_id.in_([d.id for d in docs.values() if d.kind == "advance"]),
            sealed,
            Invoice.kind == "final",
            Invoice.status != "cancelled",
        )
    )
    links = dict(rows.tuples().all())
    finals = await _load(session, links.values())
    everything = [*docs.values(), *originals.values(), *finals.values()]

    b = _Events({a: finals[f] for a, f in links.items()}, on_payment)
    b.advances = await _load(session, (d.advance_id for i in everything for d in i.deductions))
    replaced: dict[uuid.UUID, bool] = defaultdict(bool)
    for d in docs.values():
        original = originals.get(d.cancels_id)
        if d.kind == "cancellation" and original is not None:
            replaced[d.id] = await session.scalar(
                select(
                    select(Invoice.id)
                    .where(
                        Invoice.party_id == d.party_id,
                        Invoice.kind.in_(("invoice", "final")),
                        Invoice.status != "cancelled",
                        end == _service_end(original),
                        Invoice.finalized_at > d.finalized_at,
                    )
                    .exists()
                )
            )
    for d in docs.values():
        if d.tax_case == "eu":
            b.eu(d, originals.get(d.cancels_id), replaced[d.id])
        elif d.kind == "advance":
            b.advance(d)
        elif d.kind in ("invoice", "final"):
            b.invoice(d)
        else:
            b.correction(d, originals.get(d.cancels_id), replaced[d.id])
    return sorted(
        (e for e in b.out if date_from <= e.day <= date_to),
        key=lambda e: (e.day, e.invoice_number, e.tax_rate),
    )
