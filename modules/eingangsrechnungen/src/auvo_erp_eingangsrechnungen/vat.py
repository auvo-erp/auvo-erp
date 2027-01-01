"""Vorsteuer für die Umsatzsteuer-Voranmeldung (seit 0.94): Sie zählt, sobald Leistung und
Rechnung vorliegen (§ 15 Abs. 1 Satz 1 Nr. 1 UStG), nicht erst mit der Zahlung. Wird vor der
Leistung bezahlt, zählt der bezahlte Teil, sobald auch die Rechnung da ist (Satz 3). Skonto
mindert am Tag des Abzugs (§ 17). Stornierte Belege fehlen ganz: Sie waren falsch erfasst.

Schuldet der Betrieb die Steuer selbst (seit 0.97, `taxcase.py`), zählt der Tag, an dem sie
entsteht, Steuer und Vorsteuer zusammen:
- Leistungen aus der EU: mit der Leistung (§ 13b Abs. 1).
- Waren aus der EU, Leistungen aus dem Drittland und § 13b im Inland: mit der Rechnung, spätestens
  am Ende des Monats nach der Leistung (§ 13 Abs. 1 Nr. 6, § 13b Abs. 2).
- Vorauszahlungen auf Leistungen: am Zahltag (§ 13b Abs. 4)."""

import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import OWED_CASES, PurchaseInvoice, PurchasePayment

CENT = Decimal("0.01")
# Konto, Steuersatz laut Beleg, Steuerschuld (`tax_case`) und deutscher Satz dafür
Key = tuple[str | None, Decimal, str | None, Decimal | None]


@dataclass(frozen=True)
class PurchaseVatEvent:
    """Bezogene Leistung an einem Tag, je Konto und Steuersatz; Minderungen negativ."""

    day: date
    invoice_id: uuid.UUID
    invoice_number: str | None
    party_id: uuid.UUID | None
    supplier_name: str | None
    account: str | None
    tax_rate: Decimal
    net: Decimal
    vat: Decimal
    reason: str  # invoice | payment | skonto | credit_note
    # seit 0.97: eu_service | eu_goods | third_service | domestic (Steuer schuldet der Betrieb,
    # `case_rate` ist der deutsche Satz) | import (`vat` ist die Einfuhrumsatzsteuer) | none
    tax_case: str | None = None
    case_rate: Decimal | None = None


def shares(inv: PurchaseInvoice) -> list[tuple[Key, Decimal, Decimal]]:
    """Ganzer Beleg nach Konto, Satz und Steuerschuld: (Schlüssel, Netto, Steuer). Netto und
    Steuer je Satz laut Beleg (`ei_taxes`), innerhalb eines Satzes nach dem Netto der Positionen
    verteilt. Eine Position „Einfuhrumsatzsteuer“ zählt ganz als Steuer."""
    groups = {t.tax_rate: (t.net, t.vat) for t in inv.taxes}
    by_rate: dict[Decimal, list[tuple[Key, Decimal]]] = {}
    for ln in inv.lines:
        net = ln.amount / (1 + ln.tax_rate / 100) if inv.prices_gross else ln.amount
        by_rate.setdefault(ln.tax_rate, []).append(
            ((ln.account, ln.tax_rate, ln.tax_case, ln.case_rate), net)
        )
    out = []
    for rate in sorted(set(groups) | set(by_rate), reverse=True):
        lines = by_rate.get(rate, [])
        net, vat = groups.get(rate, (sum((n for _, n in lines), Decimal(0)), Decimal(0)))
        weight = sum((n for _, n in lines), Decimal(0))
        if not lines or weight == 0:
            out.append(((None, rate, None, None), net, vat))
            continue
        for key, n in lines:
            part = (net * n / weight, vat * n / weight)
            out.append((key, *(part if key[2] != "import" else (Decimal(0), sum(part)))))
    return out


def _part(inv: PurchaseInvoice, factor: Decimal) -> dict[Key, list[Decimal]]:
    """Anteil des Belegs in Cent; der Rundungsrest eines Satzes geht an das größte Konto."""
    exact: dict[Key, list[Decimal]] = {}
    for key, net, vat in shares(inv):
        entry = exact.setdefault(key, [Decimal(0), Decimal(0)])
        entry[0] += net * factor
        entry[1] += vat * factor
    out = {k: [n.quantize(CENT), v.quantize(CENT)] for k, (n, v) in exact.items()}
    for rate in {k[1] for k in exact}:
        keys = [k for k in exact if k[1] == rate]
        biggest = max(keys, key=lambda k: abs(sum(exact[k])))
        for i in (0, 1):
            total = sum((exact[k][i] for k in keys), Decimal(0)).quantize(CENT)
            out[biggest][i] += total - sum((out[k][i] for k in keys), Decimal(0))
    return out


def _month_after(day: date) -> date:
    """Letzter Tag des Monats nach `day`."""
    return (day.replace(day=1) + timedelta(days=62)).replace(day=1) - timedelta(days=1)


def _events(inv: PurchaseInvoice) -> list[PurchaseVatEvent]:
    invoiced = inv.invoice_date or inv.booked_at.astimezone().date()
    supplied = inv.service_date_end or inv.service_date or invoiced
    day = max(supplied, invoiced)

    def due(case: str | None) -> date:
        if case == "eu_service":
            return supplied
        if case in OWED_CASES:
            return max(supplied, min(invoiced, _month_after(supplied)))
        return day

    sign = -1 if inv.kind == "credit_note" else 1
    out: list[PurchaseVatEvent] = []

    def add(on: date, part: dict[Key, list[Decimal]], reason: str, factor: int = 1) -> None:
        for (account, rate, case, case_rate), (net, vat) in part.items():
            if net or vat:
                out.append(
                    PurchaseVatEvent(
                        day=on,
                        invoice_id=inv.id,
                        invoice_number=inv.number,
                        party_id=inv.party_id,
                        supplier_name=inv.supplier_name,
                        account=account,
                        tax_rate=rate,
                        net=sign * factor * net,
                        vat=sign * factor * vat,
                        reason=reason,
                        tax_case=case,
                        case_rate=case_rate,
                    )
                )

    rest = _part(inv, Decimal(1))
    for p in inv.payments:
        if p.method == "offset" or not inv.total_gross:
            continue
        for k, value in _part(inv, p.amount / inv.total_gross).items():
            owed = k[2] in OWED_CASES
            on = p.paid_on if owed else max(p.paid_on, invoiced)
            # Anzahlungen auf Waren aus der EU lösen noch keine Steuer aus
            if on < due(k[2]) and (k[2] != "eu_goods" or p.method == "skonto"):
                rest[k][0] -= value[0]
                rest[k][1] -= value[1]
                if p.method != "skonto":
                    add(on, {k: value}, "payment")
            elif p.method == "skonto":
                add(p.paid_on, {k: value}, "skonto", -1)
    for k, value in rest.items():
        add(due(k[2]), {k: value}, inv.kind)
    return out


async def vat_events(
    session: AsyncSession, date_from: date, date_to: date
) -> list[PurchaseVatEvent]:
    """Bezogene Leistungen im Zeitraum (beide Tage eingeschlossen), auch ohne Steuer."""
    supplied = func.coalesce(PurchaseInvoice.service_date_end, PurchaseInvoice.service_date)
    day = func.greatest(supplied, PurchaseInvoice.invoice_date)
    paid = select(PurchasePayment.invoice_id).where(
        PurchasePayment.paid_on.between(date_from, date_to)
    )
    rows = await session.scalars(
        select(PurchaseInvoice).where(
            PurchaseInvoice.status.not_in(("draft", "cancelled")),
            or_(
                day.between(date_from, date_to),
                # geschuldete Steuer entsteht mit der Leistung oder im Monat danach
                supplied.between(date_from - timedelta(days=62), date_to),
                PurchaseInvoice.invoice_date.between(date_from, date_to),
                PurchaseInvoice.invoice_date.is_(None),
                PurchaseInvoice.id.in_(paid),
            ),
        )
    )
    return sorted(
        (e for inv in rows for e in _events(inv) if date_from <= e.day <= date_to),
        key=lambda e: (e.day, e.invoice_number or ""),
    )
