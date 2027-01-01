"""Semantisches Modell einer Rechnung nach EN 16931 (BT-/BG-Nummern), ohne Datenbank.

Übertragen aus dem Dolibarr-Modul AuVo E-Rechnung (`auvoerechnung_build_model`). Alle
fachlichen Entscheidungen (Belegart, Steuerkategorien, Kennungen, Rundung) fallen hier; `cii.py`
schreibt das Modell nur noch als XML.

AuVo rechnet brutto (`core_api.compute_totals`), die E-Rechnung netto. Umrechnung:
- Je Steuersatz gelten Brutto, Steuer und Netto des Belegs (wie auf dem PDF): Steuer =
  brutto × Satz / (100 + Satz) auf Cent, Netto = brutto − Steuer. Damit stimmen Gesamtbetrag
  (BT-112) und Steuer (BT-110) mit dem PDF überein.
- Positionen: Netto = brutto × 100 / (100 + Satz) auf Cent. Die Rundungsdifferenz zum Netto
  des Steuersatzes (vor Gesamtrabatt) bekommt die größte Position dieses Satzes.
- Negative Positionen werden Nachlässe auf Belegebene (BG-20, BR-27: kein negativer Preis),
  der Gesamtrabatt je Steuersatz ebenso.
- Storno und Rechnungskorrektur (negative Beträge) werden Gutschriften (381) mit positiven
  Beträgen und Verweis auf die Rechnung (BG-3).
- Schlussrechnung: abgezogene Abschläge brutto als Vorauszahlung (BT-113), dazu Liste der
  Teilentgelte in BT-22 (BMF-Schreiben vom 15.10.2026, Rn. 3; zulässig bis 30.06.2030).
"""

import re
import uuid
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from auvo_erp import core_api

from ..public import InvoiceInfo

XRECHNUNG_VERSION = "3.0"
SPEC_EN16931 = "urn:cen.eu:en16931:2017"
SPEC_XRECHNUNG = f"{SPEC_EN16931}#compliant#urn:xeinkauf.de:kosit:xrechnung_{XRECHNUNG_VERSION}"
PEPPOL_PROCESS = "urn:fdc:peppol.eu:2017:poacc:billing:01:1.0"  # BT-23 (Pflicht in XRechnung)

FORMATS = ("zugferd", "xrechnung")
FORMAT_LABELS = {
    "zugferd": "ZUGFeRD 2.5 (Profil EN 16931)",
    "xrechnung": "XRechnung 3.0.2 (CII)",
}

SMALL_BUSINESS_REASON = "Kein Ausweis von Umsatzsteuer, da Kleinunternehmer gemäß § 19 UStG"
CENT = Decimal("0.01")
PLACEHOLDER_NUMBER = "ENTWURF"


def cents(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def is_vat_id(value: str | None) -> bool:
    """USt-IdNr. mit Länderkennung (BR-CO-09); eine Steuernummer im falschen Feld zählt nicht."""
    v = re.sub(r"[\s.\-]", "", value or "")
    return bool(re.fullmatch(r"[A-Za-z]{2}[0-9A-Za-z+*]{2,13}", v))


def leitweg_id_valid(value: str) -> bool:
    """Leitweg-ID: Grobadressierung, optional Feinadressierung, Prüfziffer (ISO 7064 Mod 97-10)."""
    if not re.fullmatch(r"[0-9]{2,12}(-[A-Za-z0-9]{1,30})?-[0-9]{2}", value):
        return False
    digits = "".join(str(int(c, 36)) for c in value.replace("-", "").upper())
    return int(digits) % 97 == 1


# ---------- Modell ----------


@dataclass(frozen=True)
class Contact:  # BG-6
    name: str
    phone: str
    email: str


@dataclass(frozen=True)
class Party:  # BG-4 / BG-7
    name: str  # BT-27 / BT-44
    street: str
    street2: str
    postal_code: str
    city: str
    country: str
    vat_id: str = ""  # BT-31 / BT-48
    tax_number: str = ""  # BT-32 (nur Verkäufer)
    legal_id: str = ""  # BT-30 Handelsregister
    seller_id: str = ""  # BT-29 ohne Schema
    contact: Contact | None = None
    endpoint: tuple[str, str] | None = None  # BT-34 / BT-49 (Schema, Wert)


@dataclass(frozen=True)
class Line:  # BG-25
    id: str
    name: str  # BT-153
    description: str  # BT-154
    seller_item_id: str  # BT-155
    gtin: str  # BT-157
    quantity: Decimal  # BT-129
    unit_code: str  # BT-130
    net_price: Decimal  # BT-146 (bis 4 Nachkommastellen)
    net_amount: Decimal  # BT-131
    category: str  # BT-151
    rate: Decimal  # BT-152


@dataclass(frozen=True)
class Allowance:  # BG-20
    amount: Decimal
    reason: str
    category: str
    rate: Decimal


@dataclass(frozen=True)
class VatBreakdown:  # BG-23
    category: str
    rate: Decimal
    basis: Decimal
    tax: Decimal
    exemption_reason: str = ""
    exemption_code: str = ""


@dataclass(frozen=True)
class Totals:  # BG-22
    line_total: Decimal  # BT-106
    allowance_total: Decimal  # BT-107
    tax_basis: Decimal  # BT-109
    tax_total: Decimal  # BT-110
    grand_total: Decimal  # BT-112
    prepaid: Decimal  # BT-113
    due_payable: Decimal  # BT-115


@dataclass(frozen=True)
class EInvoice:
    format: str  # zugferd | xrechnung
    number: str  # BT-1
    issue_date: date  # BT-2
    type_code: str  # BT-3
    specification: str  # BT-24
    business_process: str  # BT-23
    buyer_reference: str  # BT-10
    order_reference: str  # BT-13
    notes: tuple[tuple[str, str], ...]  # BG-1 (Betreffcode, Text)
    seller: Party
    buyer: Party
    delivery_date: date  # BT-72
    ship_to_country: str  # BT-80 (Pflicht bei innergemeinschaftlicher Lieferung, BR-IC-12)
    ship_to_city: str  # BT-77, BT-78 (mit BT-80 Pflicht in XRechnung, BR-DE-10 und BR-DE-11)
    ship_to_postal_code: str
    period: tuple[date, date] | None  # BG-14
    payment_means: str  # BT-81 ("" = keine Angabe)
    iban: str  # BT-84
    account_name: str  # BT-85
    bic: str  # BT-86
    payment_terms: str  # BT-20
    due_date: date  # BT-9 (BR-CO-25: bei Zahlbetrag > 0 Pflicht ohne BT-20)
    lines: tuple[Line, ...]
    allowances: tuple[Allowance, ...]
    vat: tuple[VatBreakdown, ...]
    totals: Totals
    preceding: tuple[tuple[str, date], ...]  # BG-3
    currency: str = "EUR"


# ---------- Eingaben ----------


@dataclass(frozen=True)
class SellerContact:
    """Ansprechpartner aus den Einstellungen (leer: Rückfall auf die Firmendaten)."""

    name: str = ""
    phone: str = ""
    email: str = ""


@dataclass(frozen=True)
class ItemData:
    kind: str  # product | service
    ean: str | None = None


@dataclass
class Inputs:
    """Alles, was für eine E-Rechnung gelesen wird (aus der Datenbank oder im Test erfunden)."""

    invoice: InvoiceInfo
    party: core_api.PartyInfo
    company: core_api.CompanyInfo
    contact: SellerContact = field(default_factory=SellerContact)
    # Bezug für Storno und Rechnungskorrektur (Nummer, Datum der Rechnung)
    corrected: tuple[str, date] | None = None
    items: dict[uuid.UUID, ItemData] = field(default_factory=dict)


class BuildError(ValueError):
    """Daten passen nicht für eine E-Rechnung; Text auf Deutsch."""


# ---------- Hilfen ----------


def resolve_format(inv: InvoiceInfo, party: core_api.PartyInfo, default: str) -> str:
    """Format dieser Rechnung: eigene Angabe, sonst die am Kunden, sonst `default` (Einstellung
    der Rechnungen, beim Kunden „standard“); „pdf“ = keine E-Rechnung."""
    fmt = inv.einvoice_format or party.invoice_format
    return default if fmt in (None, "", "standard") else fmt


def billing_address(party: core_api.PartyInfo) -> core_api.AddressInfo | None:
    billing = [a for a in party.addresses if a.kind == "billing"]
    for pool in (billing, party.addresses):
        for a in pool:
            if a.is_default:
                return a
        if pool:
            return pool[0]
    return None


def leitweg_id(inp: Inputs) -> str:
    """Leitweg-ID der Rechnung, sonst des Kunden; nur für Kunden in Deutschland."""
    addr = billing_address(inp.party)
    if addr is not None and addr.country.upper() != "DE":
        return ""
    return (inp.invoice.leitweg_id or inp.party.leitweg_id or "").strip()


def buyer_email(party: core_api.PartyInfo) -> str:
    if party.invoice_email:
        return party.invoice_email
    if party.email:
        return party.email
    for c in sorted(party.contacts, key=lambda c: not c.is_primary):
        if c.email:
            return c.email
    return ""


def seller_contact(inp: Inputs) -> Contact:
    c = inp.contact
    phone = c.phone or inp.company.phone or ""
    return Contact(
        name=c.name.strip(),
        phone=re.sub(r"[^0-9()+\- ]", "", phone).strip(),
        email=(c.email or inp.company.email or "").strip(),
    )


def money(value: Decimal) -> str:
    q = f"{cents(value):,.2f}"
    return q.replace(",", "X").replace(".", ",").replace("X", ".")


def _rate_text(rate: Decimal) -> str:
    return f"{rate.normalize():f}".replace(".", ",")


# ---------- Prüfung vor dem Erzeugen ----------


def precheck(inp: Inputs, fmt: str) -> list[str]:
    """Pflichtangaben, die vor dem Festschreiben feststehen müssen. Leer = alles da."""
    errors: list[str] = []
    co, party, inv = inp.company, inp.party, inp.invoice
    missing = [
        label
        for label, value in (
            ("Firmenname", co.name),
            ("Straße", co.street),
            ("PLZ", co.postal_code),
            ("Ort", co.city),
            ("Land", co.country),
        )
        if not (value or "").strip()
    ]
    if missing:
        errors.append("Firmendaten unvollständig: " + ", ".join(missing))
    if not is_vat_id(co.vat_id) and not (co.tax_number or "").strip():
        errors.append("Firmendaten: Steuernummer oder USt-IdNr. fehlt")
    if co.vat_id and not is_vat_id(co.vat_id):
        errors.append(f"Firmendaten: USt-IdNr. „{co.vat_id}“ ohne Länderkennung (z. B. DE…)")

    addr = billing_address(party)
    if addr is None:
        errors.append(f"Kunde {party.number}: Rechnungsanschrift fehlt")
    else:
        missing = [
            label
            for label, value in (
                ("Straße", addr.street),
                ("PLZ", addr.postal_code),
                ("Ort", addr.city),
            )
            if not (value or "").strip()
        ]
        if missing:
            errors.append(f"Kunde {party.number}: Rechnungsanschrift ohne " + ", ".join(missing))

    categories = {
        _category(inp, Decimal(0) if inv.tax_case else Decimal(ln.tax_rate), ln)[0]
        for ln in inv.lines
        if ln.kind in ("item", "free") and ln.total_gross
    }
    if categories & {"K", "G"} and not is_vat_id(co.vat_id):
        errors.append("Firmendaten: USt-IdNr. fehlt (Pflicht in E-Rechnungen für EU und Ausfuhr)")
    if "O" in categories and not (co.tax_number or "").strip():
        errors.append("Firmendaten: Steuernummer fehlt (Pflicht bei Leistungen ins Drittland)")
    if "AE" in categories and not is_vat_id(party.vat_id):
        errors.append(
            f"Kunde {party.number}: USt-IdNr. fehlt (Pflicht in E-Rechnungen, wenn der Kunde die "
            "Steuer schuldet)"
        )

    if not any(ln.kind in ("item", "free") and ln.total_gross for ln in inv.lines):
        errors.append("Die Rechnung hat keine Position mit Betrag")
    if inv.kind in ("cancellation", "credit_note") and inp.corrected is None:
        errors.append("Bezug auf die ursprüngliche Rechnung fehlt")

    if fmt == "xrechnung":
        lw = leitweg_id(inp)
        if not lw and not (inv.customer_reference or "").strip():
            errors.append(
                "XRechnung: Leitweg-ID (am Kunden oder an der Rechnung) oder Kundenreferenz "
                "(„Ihr Zeichen“) fehlt (BT-10)"
            )
        if lw and not leitweg_id_valid(lw):
            errors.append(f"XRechnung: Leitweg-ID „{lw}“ ist ungültig (Aufbau oder Prüfziffer)")
        contact = seller_contact(inp)
        if not contact.name:
            errors.append(
                "XRechnung: Ansprechpartner fehlt (System → Module → E-Rechnung → Einstellungen)"
            )
        if not re.search(r"([0-9].*){3,}", contact.phone):
            errors.append("XRechnung: Telefonnummer des Ansprechpartners fehlt")
        if not re.fullmatch(r"[^@\s]+@([^@.\s]+\.)+[^@.\s]+", contact.email):
            errors.append("XRechnung: E-Mail des Ansprechpartners fehlt")
        if not (co.email or "").strip():
            errors.append("XRechnung: E-Mail-Adresse in den Firmendaten fehlt (BT-34)")
        if not lw and not buyer_email(party):
            errors.append(
                f"XRechnung: Kunde {party.number} braucht eine Leitweg-ID oder eine "
                "E-Mail-Adresse (BT-49)"
            )
        if not (co.iban or "").strip():
            errors.append("XRechnung: IBAN in den Firmendaten fehlt (BG-16)")
    return errors


# ---------- Aufbau ----------


def _type_code(inv: InvoiceInfo, fmt: str) -> str:
    if inv.kind in ("cancellation", "credit_note"):
        return "381"
    if inv.kind == "advance":
        # XRechnung erlaubt 386 nicht (BR-DE-17): Teilrechnung 326 wie von der KoSIT empfohlen
        return "326" if fmt == "xrechnung" else "386"
    return "380"


def _tax_case(inp: Inputs, ln) -> tuple[str | None, bool]:
    """Steuerfall und „Leistung statt Ware“ einer Position ohne Umsatzsteuer. Rechnungen von vor
    0.96 (und ihre Stornos) haben keinen: Er folgt dann aus Land, USt-IdNr. und Artikel."""
    if inp.invoice.tax_case:
        return inp.invoice.tax_case, ln.is_service
    item = inp.items.get(ln.item_id) if ln.item_id else None
    service = item is not None and item.kind == "service"
    seller = (inp.company.country or "DE").upper()
    buyer = core_api.party_country(inp.party)
    if buyer not in core_api.EU_COUNTRIES:
        return "export", service
    if buyer != seller and is_vat_id(inp.party.vat_id):
        return "eu", service
    return None, service


# (Steuerfall, Leistung) → Kategorie und Code des Grundes (VATEX)
CATEGORIES = {
    ("eu", False): ("K", "VATEX-EU-IC"),
    ("eu", True): ("AE", "VATEX-EU-AE"),
    ("export", False): ("G", "VATEX-EU-G"),
    ("export", True): ("O", "VATEX-EU-O"),
    ("reverse", False): ("AE", "VATEX-EU-AE"),
    ("reverse", True): ("AE", "VATEX-EU-AE"),
}


def _category(inp: Inputs, rate: Decimal, ln) -> tuple[str, str, str]:
    """(Kategorie, Befreiungsgrund, VATEX-Code) einer Position."""
    if inp.invoice.small_business:
        return "E", inp.company.small_business_note or SMALL_BUSINESS_REASON, ""
    if rate > 0:
        return "S", "", ""
    case, service = _tax_case(inp, ln)
    if case is None:
        return "E", "Umsatzsteuerfrei", ""
    category, code = CATEGORIES.get((case, service), ("E", ""))
    return category, core_api.tax_case_reason(case, service, inp.invoice.tax_reason), code


def _unit_price(
    ln, rate: Decimal, qty: Decimal, net_amount: Decimal, untaxed: bool = False
) -> Decimal:
    """Nettopreis (BT-146): Preis nach Positionsrabatt, wenn Menge × Preis die Position auf
    den Cent ergibt (wie auf dem PDF), sonst Position / Menge."""
    if qty == 0:
        return net_amount
    gross = ln.unit_price_gross
    if untaxed:  # Preise ohne Umsatzsteuer, wie auf dem PDF gerundet
        gross = core_api.net_price(gross, ln.tax_rate)
    price = abs(gross * (100 - ln.discount_percent) / 100 * 100 / (100 + rate)).quantize(
        Decimal("0.0001"), rounding=ROUND_HALF_UP
    )
    if cents(price * qty) == net_amount:
        return price
    return (net_amount / qty).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def _seller(inp: Inputs, fmt: str) -> Party:
    co = inp.company
    vat = co.vat_id.replace(" ", "") if is_vat_id(co.vat_id) else ""
    register = " ".join(x for x in (co.register_court, co.register_number) if x).strip()
    legal = (co.register_number or "").strip()
    tax_number = (co.tax_number or "").strip()
    contact = seller_contact(inp)
    has_contact = contact.name or contact.phone or contact.email
    return Party(
        name=co.name,
        street=co.street,
        street2=co.street2 or "",
        postal_code=co.postal_code,
        city=co.city,
        country=(co.country or "DE").upper(),
        vat_id=vat,
        tax_number=tax_number,
        legal_id=register if legal else "",
        # BR-CO-26: ohne USt-IdNr. und Register die Steuernummer als Kennung
        seller_id=tax_number if not vat and not legal else "",
        contact=contact if (fmt == "xrechnung" or has_contact) else None,
        endpoint=("EM", co.email) if co.email else None,
    )


def _buyer(inp: Inputs, fmt: str) -> Party:
    p = inp.party
    addr = billing_address(p)
    lw = leitweg_id(inp)
    email = buyer_email(p)
    if fmt == "xrechnung" and lw:
        endpoint: tuple[str, str] | None = ("0204", lw)
    else:
        endpoint = ("EM", email) if email else None
    return Party(
        name=p.company_name or p.display_name,
        street=addr.street if addr else "",
        street2=(addr.street2 or "") if addr else "",
        postal_code=addr.postal_code if addr else "",
        city=addr.city if addr else "",
        country=(addr.country if addr else "DE").upper(),
        vat_id=p.vat_id.replace(" ", "") if is_vat_id(p.vat_id) else "",
        endpoint=endpoint,
    )


def _ship_to(party: core_api.PartyInfo) -> core_api.AddressInfo | None:
    """Ort der innergemeinschaftlichen Lieferung: Lieferanschrift im Ausland, sonst
    Rechnungsanschrift (eine in Deutschland passt nicht zur steuerfreien Lieferung)."""
    address = party.address("shipping")
    if address is not None and (address.country or "DE").upper() != "DE":
        return address
    return billing_address(party)


def _deposit_note(inv: InvoiceInfo, sign: int) -> str:
    """BT-22: Teilentgelte einer Schlussrechnung mit Netto, Satz und Steuer je Abschlag."""
    if not inv.deductions:
        return ""
    rows = ["Bereits vereinnahmte Teilentgelte (Abschlagsrechnungen):"]
    for d in inv.deductions:
        rate = (d.vat * 100 / d.net).quantize(Decimal("0.1")) if d.net else Decimal(0)
        rows.append(
            f"{d.advance_number} vom {d.advance_date:%d.%m.%Y}: netto {money(sign * d.net)} €, "
            f"USt {_rate_text(rate)} % {money(sign * d.vat)} €, brutto {money(sign * d.gross)} €"
        )
    return "\n".join(rows)


def build(inp: Inputs, fmt: str, *, number: str | None = None) -> tuple[EInvoice, list[str]]:
    """Modell und Hinweise (nicht blockierend). `number`: für Entwürfe ein Platzhalter.
    BuildError, wenn sich die Rechnung so nicht abbilden lässt."""
    if fmt not in FORMATS:
        raise BuildError(f"Unbekanntes Format: {fmt}")
    inv = inp.invoice
    warnings: list[str] = []
    type_code = _type_code(inv, fmt)
    sign = -1 if type_code == "381" else 1

    # Positionen je Schlüssel (Kategorie, Satz)
    keyed: dict[tuple[str, Decimal], dict] = {}
    pos = 0
    for ln in inv.lines:
        if ln.kind not in ("item", "free") or not ln.total_gross:
            continue
        untaxed = inv.small_business or inv.tax_case
        rate = Decimal(0) if untaxed else Decimal(ln.tax_rate)
        cat, reason, code = _category(inp, rate, ln)
        g = keyed.setdefault(
            (cat, rate),
            {"gross": Decimal(0), "lines": [], "allowances": [], "reason": reason, "code": code},
        )
        if reason and reason not in g["reason"]:
            g["reason"] = f"{g['reason']}; {reason}"
        gross = sign * ln.total_gross
        g["gross"] += gross
        net = cents(gross * 100 / (100 + rate))
        name = (ln.name or ln.description or "Position").strip()
        if net < 0:
            g["allowances"].append([-net, name])
            continue
        pos += 1
        item = inp.items.get(ln.item_id) if ln.item_id else None
        ean = (item.ean or "") if item else ""
        g["lines"].append(
            {
                "id": str(pos),
                "src": ln,
                "name": name,
                "description": (ln.description or "").strip() if ln.name else "",
                "seller_item_id": ln.item_number or "",
                "gtin": ean if _is_gtin(ean) else "",
                "qty": abs(ln.quantity) or Decimal(1),
                "unit": ln.unit or "C62",
                "net": net,
            }
        )
    if not keyed:
        raise BuildError("Die Rechnung hat keine Position mit Betrag")
    not_taxable = any(cat == "O" for cat, _ in keyed)
    if not_taxable and len(keyed) > 1:  # BR-O-11 bis BR-O-14
        raise BuildError(
            "Leistungen ins Drittland dürfen in einer E-Rechnung nicht mit Waren zusammenstehen: "
            "bitte getrennte Rechnungen stellen"
        )
    seller, buyer = _seller(inp, fmt), _buyer(inp, fmt)
    if not_taxable:  # nicht steuerbar: ohne USt-IdNrn. (BR-O-02), Kennung ist die Steuernummer
        seller = replace(seller, vat_id="", seller_id="" if seller.legal_id else seller.tax_number)
        buyer = replace(buyer, vat_id="")
    if all(not g["lines"] for g in keyed.values()):
        raise BuildError(
            "Nur negative Positionen: als Gutschrift über „Rechnung korrigieren“ erstellen"
        )

    lines: list[Line] = []
    allowances: list[Allowance] = []
    breakdown: list[VatBreakdown] = []
    discount = Decimal(inv.discount_percent or 0)
    for (cat, rate), g in sorted(keyed.items(), key=lambda kv: (-kv[0][1], kv[0][0])):
        # Netto des Satzes vor Gesamtrabatt wie im Kern; Rundungsrest an die größte Position
        vat_before = cents(g["gross"] * rate / (100 + rate)) if rate else Decimal("0.00")
        net_before = g["gross"] - vat_before
        current = sum((x["net"] for x in g["lines"]), Decimal(0)) - sum(
            (a[0] for a in g["allowances"]), Decimal(0)
        )
        if g["lines"] and current != net_before:
            biggest = max(g["lines"], key=lambda x: x["net"])
            biggest["net"] += net_before - current
        # nach Gesamtrabatt: Brutto, Steuer und Netto des Satzes wie auf dem PDF
        gross_after = cents(g["gross"] * (100 - discount) / 100)
        tax = cents(gross_after * rate / (100 + rate)) if rate else Decimal("0.00")
        basis = gross_after - tax
        for x in g["lines"]:
            lines.append(
                Line(
                    id=x["id"],
                    name=x["name"],
                    description=x["description"],
                    seller_item_id=x["seller_item_id"],
                    gtin=x["gtin"],
                    quantity=x["qty"],
                    unit_code=x["unit"],
                    net_price=_unit_price(x["src"], rate, x["qty"], x["net"], bool(inv.tax_case)),
                    net_amount=x["net"],
                    category=cat,
                    rate=rate,
                )
            )
        for amount, reason in g["allowances"]:
            allowances.append(Allowance(amount, reason, cat, rate))
        rest = net_before - basis
        if rest:
            if rest < 0:
                raise BuildError("Rabatt führt zu einem Aufschlag; bitte Rabatt prüfen")
            allowances.append(
                Allowance(rest, f"Rabatt {_rate_text(discount)} %", cat, rate)
                if discount
                else Allowance(rest, "Rundung", cat, rate)
            )
        breakdown.append(
            VatBreakdown(
                category=cat,
                rate=rate,
                basis=basis,
                tax=tax,
                exemption_reason=g["reason"] if cat != "S" else "",
                exemption_code=g["code"],
            )
        )
    lines.sort(key=lambda ln: int(ln.id))

    line_total = sum((ln.net_amount for ln in lines), Decimal("0.00"))
    allowance_total = sum((a.amount for a in allowances), Decimal("0.00"))
    tax_basis = line_total - allowance_total
    tax_total = sum((b.tax for b in breakdown), Decimal("0.00"))
    grand = tax_basis + tax_total
    prepaid = sign * inv.deducted_gross
    totals = Totals(
        line_total=line_total,
        allowance_total=allowance_total,
        tax_basis=tax_basis,
        tax_total=tax_total,
        grand_total=grand,
        prepaid=prepaid,
        due_payable=grand - prepaid,
    )
    if grand != sign * inv.total_gross or tax_total != sign * inv.total_vat:
        raise BuildError(
            f"Summen weichen vom Beleg ab (E-Rechnung {money(grand)} €, Rechnung "
            f"{money(sign * inv.total_gross)} €)"
        )
    if grand <= 0:
        raise BuildError("Der Gesamtbetrag muss größer als null sein")

    notes: list[tuple[str, str]] = []
    deposit = _deposit_note(inv, sign)
    if deposit:
        notes.append(("AAI", deposit))

    lw = leitweg_id(inp)
    ref = (inv.customer_reference or "").strip()
    buyer_reference = lw or ref
    order_reference = ref if lw else ""

    # BG-3: CII D16B erlaubt nur einen Verweis. Storno/Korrektur: die Rechnung; Schlussrechnung
    # mit genau einem Abschlag: dieser; mit mehreren stehen alle in BT-22.
    preceding: list[tuple[str, date]] = []
    if inp.corrected is not None:
        preceding.append(inp.corrected)
    elif len(inv.deductions) == 1:
        d = inv.deductions[0]
        preceding.append((d.advance_number, d.advance_date))

    terms = ""
    if type_code != "381":
        if inv.skonto_percent and inv.skonto_days:
            terms = (
                f"Zahlbar bis {inv.due_date:%d.%m.%Y} ohne Abzug, innerhalb von "
                f"{inv.skonto_days} Tagen {_rate_text(inv.skonto_percent)} % Skonto.\n"
                f"#SKONTO#TAGE={inv.skonto_days}#PROZENT={inv.skonto_percent:.2f}#\n"
            )
        elif totals.due_payable > 0:
            terms = f"Zahlbar bis {inv.due_date:%d.%m.%Y} ohne Abzug."

    co = inp.company
    iban = (co.iban or "").replace(" ", "")
    if not iban:
        warnings.append("Keine IBAN in den Firmendaten: Zahlungsangaben fehlen in der E-Rechnung")

    period = (
        (inv.service_date, inv.service_date_end)
        if inv.service_date_end and inv.service_date_end >= inv.service_date
        else None
    )
    ship_to = _ship_to(inp.party) if any(b.category == "K" for b in breakdown) else None
    model = EInvoice(
        format=fmt,
        number=number or inv.number or PLACEHOLDER_NUMBER,
        issue_date=inv.invoice_date,
        type_code=type_code,
        specification=SPEC_XRECHNUNG if fmt == "xrechnung" else SPEC_EN16931,
        business_process=PEPPOL_PROCESS if fmt == "xrechnung" else "",
        buyer_reference=buyer_reference,
        order_reference=order_reference,
        notes=tuple(notes),
        seller=seller,
        buyer=buyer,
        delivery_date=inv.service_date,
        ship_to_country=(ship_to.country or "").upper() if ship_to else "",
        ship_to_city=(ship_to.city or "").strip() if ship_to else "",
        ship_to_postal_code=(ship_to.postal_code or "").strip() if ship_to else "",
        period=period,
        payment_means="58" if iban else "",
        iban=iban,
        account_name=(co.bank_holder or "").strip(),
        bic=(co.bic or "").replace(" ", ""),
        payment_terms=terms,
        due_date=inv.due_date,
        lines=tuple(lines),
        allowances=tuple(allowances),
        vat=tuple(breakdown),
        totals=totals,
        preceding=tuple(preceding),
    )
    return model, warnings


def _is_gtin(code: str) -> bool:
    """EAN-8, UPC-A, EAN-13 oder GTIN-14 mit gültiger Prüfziffer (Schema 0160)."""
    if not re.fullmatch(r"\d{8}|\d{12}|\d{13}|\d{14}", code):
        return False
    digits = [int(c) for c in reversed(code)]
    total = sum(d * (3 if i % 2 == 0 else 1) for i, d in enumerate(digits[1:]))
    return (10 - total % 10) % 10 == digits[0]
