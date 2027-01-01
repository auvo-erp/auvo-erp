"""Wer schuldet die Umsatzsteuer einer Position ohne Steuerausweis (seit 0.97)?

Auf Rechnungen aus dem Ausland und nach § 13b UStG steht keine Umsatzsteuer. Meist schuldet sie
dann der Betrieb selbst, auch als Kleinunternehmer. Die Angabe (`tax_case`) und der deutsche Satz
(`case_rate`) stehen je Position. Summen und Zahlung ändern sich dadurch nicht: Steuer und
Vorsteuer entstehen nur in der Voranmeldung (Modul Buchhaltung).

Wie das Konto gehört die Angabe zur Buchung, nicht zum Beleg, und bleibt nach dem Buchen änderbar
(Trigger aus e014, jede Änderung steht im Audit-Log). Erkanntes und Gelerntes ist ein Vorschlag.
"""

import re
import uuid
from collections import Counter
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from auvo_erp import core_api
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from . import items
from .models import OWED_CASES, PurchaseInvoice, PurchaseLine

LABELS = {
    "eu_service": "Leistung aus der EU",
    "eu_goods": "Ware aus der EU",
    "third_service": "Leistung aus dem Drittland",
    "domestic": "§ 13b UStG im Inland",
    "import": "Einfuhrumsatzsteuer",
    "none": "keine Steuer geschuldet",
}
RATE = Decimal(19)
_REVERSE = re.compile(
    r"reverse[\s-]*charge|Steuerschuldnerschaft\s+des\s+Leistungsempf|"
    r"VAT\s+(?:to\s+be\s+)?(?:paid|accounted\s+for)\s+by\s+the\s+(?:recipient|customer)|"
    r"Umkehr\s+der\s+Steuerschuld",
    re.I,
)
_EU_GOODS = re.compile(
    r"innergemeinschaftliche\s+(?:Waren)?lieferung|intra[\s-]*community\s+(?:supply|delivery)", re.I
)


@dataclass(frozen=True)
class Suggestion:
    tax_case: str
    case_rate: Decimal | None
    reason: str


def reverse_case(country: str | None) -> str:
    """Fall zu „Reverse Charge“ nach dem Land des Lieferanten."""
    country = (country or "DE").upper()
    if country == "DE":
        return "domestic"
    return "eu_service" if country in core_api.EU_COUNTRIES else "third_service"


def vat_country(vat_id: str | None) -> str | None:
    """Land aus der USt-IdNr. (EL: Griechenland, XI: Nordirland)."""
    prefix = "".join((vat_id or "").split()).upper()[:2]
    if prefix == "EL":
        return "GR"
    if prefix == "XI":
        return "GB"
    return prefix if prefix == "DE" or prefix in core_api.EU_COUNTRIES else None


def from_text(text: str, country: str | None) -> str | None:
    """Fall aus dem Text einer Rechnung ohne Umsatzsteuer; ohne Land des Lieferanten keiner."""
    if country is None:
        return None
    if _REVERSE.search(text):
        return reverse_case(country)
    if _EU_GOODS.search(text) and country != "DE":
        return "eu_goods"
    return None


def from_category(category: str, country: str | None) -> str | None:
    """Fall aus der Steuerkategorie einer E-Rechnung."""
    if category == "AE":
        return reverse_case(country)
    return "eu_goods" if category == "K" else None


def supplier_country(party: core_api.PartyInfo | None, data: dict | None) -> str:
    """Land des Lieferanten: USt-IdNr. vor Anschrift, Stamm vor Beleg."""
    data = data or {}
    address = party.address() if party else None
    return (
        (vat_country(party.vat_id) if party else None)
        or (address.country if address else None)
        or vat_country(data.get("vat_id"))
        or data.get("country")
        or "DE"
    ).upper()


def undecided(inv: PurchaseInvoice) -> list[PurchaseLine]:
    """Positionen ohne Umsatzsteuer und ohne Angabe, wer sie schuldet."""
    return [ln for ln in inv.lines if ln.tax_rate == 0 and ln.amount and ln.tax_case is None]


def owed(inv: PurchaseInvoice) -> tuple[Decimal, Decimal]:
    """(Netto, geschuldete Steuer) der Positionen, für die der Betrieb die Steuer schuldet."""
    net = tax = Decimal(0)
    for ln in inv.lines:
        if ln.tax_case in OWED_CASES:
            net += ln.amount
            tax += ln.amount * ln.case_rate / 100
    return net, tax.quantize(Decimal("0.01"), ROUND_HALF_UP)


async def _last_case(session: AsyncSession, party_id: uuid.UUID, exclude: uuid.UUID):
    """Häufigster Fall des zuletzt gebuchten Belegs dieses Lieferanten, der einen hat."""
    last = await session.scalar(
        select(PurchaseInvoice)
        .where(
            PurchaseInvoice.party_id == party_id,
            PurchaseInvoice.id != exclude,
            PurchaseInvoice.status.not_in(("draft", "cancelled")),
            PurchaseInvoice.lines.any(PurchaseLine.tax_case.is_not(None)),
        )
        .order_by(PurchaseInvoice.booked_at.desc())
        .limit(1)
    )
    if last is None:
        return None
    weight: Counter = Counter()
    for ln in last.lines:
        if ln.tax_case:
            weight[ln.tax_case, ln.case_rate] += abs(ln.amount)
    (case, rate), _ = weight.most_common(1)[0]
    return Suggestion(case, rate, f"wie beim letzten Beleg {last.number}")


async def suggest(
    session: AsyncSession, inv: PurchaseInvoice, party: core_api.PartyInfo | None
) -> Suggestion | None:
    """Vorschlag für die Positionen ohne Angabe: letzter Beleg, sonst Land des Lieferanten."""
    lines = undecided(inv)
    if not lines or inv.status == "cancelled":
        return None
    if inv.party_id is not None and (found := await _last_case(session, inv.party_id, inv.id)):
        return found
    country = supplier_country(party, inv.supplier_data)
    if country == "DE":
        return None
    goods = False
    if (art := await items.artikel(session)) is not None:
        for ln in lines:
            info = await art.get_item(session, ln.item_id) if ln.item_id else None
            goods = goods or (info is not None and info.kind != "service")
    reason = f"Lieferant sitzt im Ausland ({country})"
    if not goods:
        return Suggestion(reverse_case(country), RATE, reason)
    if country in core_api.EU_COUNTRIES:
        return Suggestion("eu_goods", RATE, reason)
    # Ware aus dem Drittland: die Steuer kommt mit dem Zollbeleg
    return Suggestion("none", None, f"{reason}, die Steuer auf Waren erhebt der Zoll")


async def hints(
    session: AsyncSession, inv: PurchaseInvoice, party: core_api.PartyInfo | None
) -> list[str]:
    """Hinweise zum Beleg: geschuldete Steuer, fehlende Angabe."""
    out = []
    net, tax = owed(inv)
    if net:
        company = await core_api.company(session)
        small = company is not None and company.small_business
        out.append(
            f"Für {core_api.format_money(net)} € schuldest du selbst "
            f"{core_api.format_money(tax)} € Umsatzsteuer"
            + (
                ", auch als Kleinunternehmer und ohne Vorsteuerabzug"
                if small
                else "; sie steht mit der Vorsteuer in der Voranmeldung"
            )
        )
    if undecided(inv) and supplier_country(party, inv.supplier_data) != "DE":
        out.append(
            "Lieferant im Ausland, Positionen ohne Umsatzsteuer: bitte je Position angeben, "
            "ob du die Steuer schuldest"
        )
    return out


async def change(
    session: AsyncSession,
    inv: PurchaseInvoice,
    changes: dict[int, tuple[str | None, Decimal | None]],
    entity_type: str,
) -> None:
    """Angabe an Positionen eines gebuchten Belegs ändern, mit Eintrag im Audit-Log.
    Wirft ValueError, wenn eine Position nicht passt."""
    by_position = {ln.position: ln for ln in inv.lines}
    parts = []
    for position, (case, rate) in sorted(changes.items()):
        ln = by_position.get(position)
        if ln is None:
            raise ValueError(f"Position {position} gibt es nicht")
        if case and ln.tax_rate != 0:
            raise ValueError(f"Position {position} hat Umsatzsteuer laut Beleg")
        if (ln.tax_case, ln.case_rate) == (case, rate):
            continue
        parts.append(f"Position {position}: {text(ln.tax_case, ln.case_rate)} → {text(case, rate)}")
        ln.tax_case, ln.case_rate = case, rate
    if not parts:
        return
    await session.flush()
    core_api.record_event(
        session,
        action="eingangsrechnungen.invoice.tax_case",
        summary=f"Umsatzsteuer von {inv.number} geändert: " + "; ".join(parts),
        entity_type=entity_type,
        entity_id=inv.id,
    )


def text(case: str | None, rate: Decimal | None) -> str:
    if case is None:
        return "keine Angabe"
    return LABELS[case] + (f" {core_api.format_number(rate)} %" if rate else "")
