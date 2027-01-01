"""Erkennung: aus einer Datei (XML oder PDF) die Angaben für einen Entwurf in den
Eingangsrechnungen gewinnen.

Reihenfolge (der erste Treffer gilt):
1. XML-Datei: E-Rechnung (XRechnung, Peppol, ZUGFeRD-XML) in CII oder UBL, exakt.
2. PDF mit eingebettetem XML (ZUGFeRD/Factur-X): wie 1.
3. PDF mit Textebene: Kopfangaben und Positionen per Heuristik (`textpdf.py`). Keine OCR.
"""

import logging
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from .. import taxcase
from . import einvoice
from .einvoice import EInvoice
from .pdf import PdfError, read_pdf

log = logging.getLogger("auvo_erp.eingangsrechnungen.import")

CENT = Decimal("0.01")
# Einheiten, die die Eingangsrechnungen kennen; andere werden ausgelassen
UNITS = {"C62", "SET", "PR", "HUR", "DAY", "MTR", "MTK", "KGM", "LTR", "LS"}
UNIT_ALIASES = {"H87": "C62", "XPP": "C62", "EA": "C62", "PCE": "C62", "XST": "C62"}
FORMATS = {
    "xrechnung_cii": "E-Rechnung (CII)",
    "xrechnung_ubl": "E-Rechnung (UBL)",
    "zugferd": "ZUGFeRD/Factur-X",
    "pdf_text": "PDF (Text)",
    "none": "nicht erkannt",
}
MAX_PDF_PAGES = 50


@dataclass
class ExtractedLine:
    name: str
    unit_price: Decimal
    tax_rate: Decimal
    quantity: Decimal = Decimal(1)
    unit: str | None = None
    supplier_item_number: str | None = None
    amount: Decimal | None = None  # Betrag laut Beleg (zur Kontrolle)
    gtin: str | None = None  # EAN laut E-Rechnung (BT-157)
    tax_case: str | None = None  # Steuerschuld laut Beleg (seit 0.97, `taxcase.py`)


@dataclass
class Extracted:
    format: str = "none"
    # Rechnung erkannt (Nummer, Datum oder Betrag); sonst kein Entwurf ohne Rückfrage
    recognized: bool = False
    kind: str = "invoice"  # invoice | credit_note
    number: str | None = None
    invoice_date: date | None = None
    service_date: date | None = None
    service_date_end: date | None = None
    due_date: date | None = None
    supplier: dict = field(default_factory=dict)  # Felder wie SupplierData
    lines: list[ExtractedLine] = field(default_factory=list)
    taxes: dict[Decimal, Decimal] = field(default_factory=dict)  # Satz → Steuer laut Beleg
    prices_gross: bool = False
    total_net: Decimal | None = None
    total_gross: Decimal | None = None
    iban: str | None = None
    payment_reference: str | None = None
    skonto_percent: Decimal | None = None
    skonto_days: int | None = None
    currency: str = "EUR"
    # Hinweise für die Notiz des Entwurfs (z. B. „Positionen nicht erkannt“)
    hints: list[str] = field(default_factory=list)


def extract(data: bytes, filename: str = "", own: frozenset[str] = frozenset()) -> Extracted:
    """Datei auswerten; wirft nie, im Zweifel `format="none"` mit Hinweis. `own`: eigene
    USt-IdNr., Steuernummer (Ziffern) und IBAN, die im Text nicht als Lieferant gelten."""
    try:
        if data.startswith(b"%PDF"):
            return _from_pdf(data, own)
        if einvoice.looks_like_xml(data):
            inv = einvoice.parse_einvoice(data)
            if inv is None:
                return Extracted(hints=["XML-Datei ist keine E-Rechnung nach EN 16931"])
            return from_einvoice(inv, f"xrechnung_{inv.syntax}")
    except PdfError as exc:
        log.warning("%s: %s", filename or "Datei", exc)
        return Extracted(hints=[str(exc)])
    except Exception as exc:  # Fehler einer Datei dürfen den Import nicht stoppen
        log.warning("Auswertung von %s gescheitert: %s", filename or "Datei", exc)
        return Extracted(hints=[f"Auswertung gescheitert: {type(exc).__name__}"])
    return Extracted(hints=["Weder PDF noch XML"])


def _from_pdf(data: bytes, own: frozenset[str]) -> Extracted:
    pdf = read_pdf(data, MAX_PDF_PAGES)
    if pdf.xml:
        inv = einvoice.parse_einvoice(pdf.xml)
        if inv is not None:
            return from_einvoice(inv, "zugferd")
    from . import textpdf

    return textpdf.extract_text(pdf.need_text(), own)


def plain_text(data: bytes, max_pages: int = MAX_PDF_PAGES) -> str:
    """Lesbarer Text einer Datei samt E-Rechnung im PDF; wirft nie, im Zweifel leer."""
    try:
        if data.startswith(b"%PDF"):
            pdf = read_pdf(data, max_pages)
            if pdf.text is None:
                log.warning("Text einer Belegdatei nicht lesbar: %s", pdf.error)
            return (pdf.text or "") + "\n" + (pdf.xml or b"").decode("utf-8", "ignore")
        if einvoice.looks_like_xml(data):
            return data.decode("utf-8", "ignore")
    except Exception as exc:
        log.warning("Text einer Belegdatei nicht lesbar: %s", type(exc).__name__)
    return ""


def embedded_xml(data: bytes) -> bytes | None:
    """Eingebettetes Factur-X/ZUGFeRD/XRechnung-XML aus einem PDF, sonst None."""
    return read_pdf(data).xml


# ---------- E-Rechnung → Entwurf ----------


def _money(value: Decimal | None) -> Decimal | None:
    return value.quantize(CENT, rounding=ROUND_HALF_UP) if value is not None else None


def _unit(code: str) -> str | None:
    code = UNIT_ALIASES.get(code.upper(), code.upper())
    return code if code in UNITS else None


def _skonto(terms: str) -> tuple[Decimal | None, int | None]:
    """Skonto im KoSIT-Format: #SKONTO#TAGE=14#PROZENT=2.00#"""
    m = re.search(r"#SKONTO#TAGE=(\d+)#PROZENT=(\d+(?:\.\d+)?)#", terms)
    if not m:
        return None, None
    return Decimal(m[2]).quantize(CENT), int(m[1])


def supplier_from_party(p: einvoice.Party | None) -> dict:
    if p is None:
        return {}
    data: dict = {"name": p.name or p.trading_name}
    if p.address:
        street = " ".join(x for x in (p.address.line1, p.address.line2) if x).strip()
        data.update(
            street=street or None,
            postal_code=p.address.postcode or None,
            city=p.address.city or None,
            country=(p.address.country or "").upper() or None,
        )
    data.update(
        vat_id=p.vat_id or None,
        tax_number=p.tax_id or None,
        email=p.email or None,
        phone=p.phone or None,
        contact_name=p.contact_name or None,
    )
    return {k: v for k, v in data.items() if v}


def from_einvoice(inv: EInvoice, fmt: str) -> Extracted:
    out = Extracted(format=fmt, recognized=True)
    out.kind = "credit_note" if inv.is_credit_note else "invoice"
    out.number = inv.number or None
    out.invoice_date = inv.issue_date
    out.due_date = inv.due_date
    out.service_date = inv.period_start or inv.delivery_date
    out.service_date_end = inv.period_end if inv.period_start else None
    out.currency = inv.currency or "EUR"
    out.supplier = supplier_from_party(inv.seller)
    means = inv.iban_means
    if means and means.iban:
        out.iban = re.sub(r"\s+", "", means.iban).upper()
        out.supplier["iban"] = out.iban
        if means.bic:
            out.supplier["bic"] = means.bic.upper()
    out.payment_reference = inv.remittance or None
    out.skonto_percent, out.skonto_days = _skonto(inv.payment_terms)

    country = taxcase.vat_country(out.supplier.get("vat_id")) or out.supplier.get("country")
    for ln in inv.lines:
        qty = ln.quantity if ln.quantity is not None else Decimal(1)
        price = ln.net_price
        if price is not None and ln.base_quantity:
            price = price / ln.base_quantity
        total = ln.net_amount
        # Zu- und Abschläge der Position stecken im Betrag, nicht im Preis: Preis aus dem Betrag
        if total is not None and qty != 0 and (price is None or abs(price * qty - total) > CENT):
            price = total / qty
        price = (price or Decimal(0)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
        name = ln.name or ln.description or "Position"
        unit = _unit(ln.unit_code) if ln.unit_code else None
        if total is not None and _money(qty * price) != _money(total):
            # Preis mit mehr als 4 Stellen: als eine Position zum Betrag übernehmen
            name = f"{name} ({_fmt(qty)} × {_fmt(ln.net_price or Decimal(0))})"
            qty, price, unit = Decimal(1), _money(total), None
        out.lines.append(
            ExtractedLine(
                name=name[:300],
                unit_price=price,
                tax_rate=ln.vat_rate if ln.vat_rate is not None else Decimal(0),
                quantity=qty,
                unit=unit,
                supplier_item_number=(ln.seller_item_id or None) and ln.seller_item_id[:60],
                amount=_money(total),
                gtin=ln.gtin[:14] or None,
                tax_case=taxcase.from_category(ln.vat_category, country),
            )
        )
    for a in inv.allowances:
        if not a.amount:
            continue
        signed = a.amount if a.is_charge else -a.amount
        out.lines.append(
            ExtractedLine(
                name=(a.reason or ("Zuschlag" if a.is_charge else "Nachlass"))[:300],
                unit_price=_money(signed),
                tax_rate=a.vat_rate if a.vat_rate is not None else Decimal(0),
                amount=_money(signed),
                tax_case=taxcase.from_category(a.vat_category, country),
            )
        )
    for row in inv.vat_breakdown:
        if row.rate is not None and row.tax is not None:
            rate = row.rate.quantize(CENT)
            out.taxes[rate] = out.taxes.get(rate, Decimal(0)) + _money(row.tax)
        if row.exemption_reason:
            out.hints.append(f"Steuerbefreiung ({row.category}): {row.exemption_reason}")
    t = inv.totals
    out.total_net = _money(t.tax_basis)
    out.total_gross = _money(t.grand_total if t.grand_total is not None else t.due_payable)
    if t.prepaid:
        out.hints.append(f"Bereits gezahlt laut Rechnung: {_fmt(_money(t.prepaid))} €")
    if out.currency != "EUR":
        out.hints.append(f"Währung {out.currency}: Beträge nicht umgerechnet")
    if inv.order_reference:
        out.hints.append(f"Bestellung: {inv.order_reference}")
    if inv.preceding_invoices and out.kind == "credit_note":
        out.hints.append("Gutschrift zu Rechnung " + ", ".join(inv.preceding_invoices))
    if inv.payment_terms and out.skonto_percent is None:
        out.hints.append("Zahlungsbedingungen: " + " ".join(inv.payment_terms.split())[:300])
    if inv.attachments:
        out.hints.append(f"Die E-Rechnung enthält {inv.attachments} Anlage(n)")
    return out


def _fmt(value: Decimal) -> str:
    text = f"{value.normalize():f}"
    return text.replace(".", ",")
