"""Geschäftslogik Eingangsrechnungen: Summen laut Beleg, Buchen, Stornieren, Dateien, Zahlungen
und Verrechnung. Funktionen speichern nicht selbst (Transaktion des Aufrufers)."""

import hashlib
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from auvo_erp import core_api
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from . import accounts, items, taxcase
from .models import PurchaseFile, PurchaseInvoice, PurchaseLine, PurchasePayment, PurchaseTax

ENTITY = "eingangsrechnungen.invoice"
NUMBER_RANGE = "eingangsrechnungen.beleg"
OPEN = ("open", "partial")
CENT = Decimal("0.01")
# Abweichung der Steuer laut Beleg von der gerechneten: bis hierhin nur Hinweis (Rundung beim
# Lieferanten), darüber vermutlich ein Tippfehler
VAT_TOLERANCE = Decimal("1.00")
# Grenze für Kleinbetragsrechnungen (§ 33 UStDV)
SMALL_INVOICE = Decimal("250.00")
MAX_FILE_SIZE = 20 * 1024 * 1024
TITLES = {"invoice": "Rechnung", "credit_note": "Gutschrift"}


class Conflict(Exception):
    """Passt nicht zum Zustand des Belegs (409)."""


class Invalid(Exception):
    """Ungültige Eingabe (422)."""


def today() -> date:
    return date.today()


def cents(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


# ---------- Summen laut Beleg ----------


@dataclass(frozen=True)
class LineData:
    name: str
    quantity: Decimal
    unit_price: Decimal
    tax_rate: Decimal
    unit: str | None = None
    supplier_item_number: str | None = None
    gtin: str | None = None
    item_id: uuid.UUID | None = None
    no_item: bool = False
    item_source: str | None = None
    account: str | None = None
    account_source: str | None = None
    tax_case: str | None = None
    case_rate: Decimal | None = None


@dataclass(frozen=True)
class TaxRow:
    tax_rate: Decimal
    net: Decimal
    vat: Decimal
    computed_vat: Decimal


def line_amount(quantity: Decimal, unit_price: Decimal) -> Decimal:
    return cents(quantity * unit_price)


def tax_rows(
    lines: list[LineData], prices_gross: bool, vat_given: dict[Decimal, Decimal]
) -> list[TaxRow]:
    """Netto und Steuer je Satz. Steuer laut Beleg (`vat_given`) gilt vor der gerechneten."""
    sums: dict[Decimal, Decimal] = {}
    for ln in lines:
        key = Decimal(ln.tax_rate).quantize(CENT)
        sums[key] = sums.get(key, Decimal(0)) + line_amount(ln.quantity, ln.unit_price)
    rows = []
    for rate in sorted(sums, reverse=True):
        total = sums[rate]
        if prices_gross:
            computed = cents(total * rate / (100 + rate))
        else:
            computed = cents(total * rate / 100)
        vat = vat_given.get(rate, computed)
        net = total - vat if prices_gross else total
        rows.append(TaxRow(rate, net, vat, computed))
    return rows


def apply_lines(
    inv: PurchaseInvoice,
    lines: list[LineData],
    vat_given: dict[Decimal, Decimal],
) -> None:
    """Positionen und Steuer je Satz eines Entwurfs ersetzen, Summen neu. Vorhandene Zeilen
    werden weiterverwendet (sonst kollidieren Position bzw. Satz beim Speichern)."""
    for i, ln in enumerate(lines, start=1):
        if i <= len(inv.lines):
            row = inv.lines[i - 1]
        else:
            row = PurchaseLine(position=i)
            inv.lines.append(row)
        row.name = ln.name
        row.supplier_item_number = ln.supplier_item_number
        row.gtin = ln.gtin
        row.item_id = ln.item_id
        row.no_item = ln.no_item and ln.item_id is None
        row.item_source = ln.item_source if (row.item_id or row.no_item) else None
        row.account = ln.account
        row.account_source = (ln.account_source or "manual") if ln.account else None
        row.quantity = ln.quantity
        row.unit = ln.unit
        row.unit_price = ln.unit_price
        row.tax_rate = ln.tax_rate
        row.tax_case = ln.tax_case
        row.case_rate = ln.case_rate
        row.amount = line_amount(ln.quantity, ln.unit_price)
    del inv.lines[len(lines) :]
    rows = tax_rows(lines, inv.prices_gross, vat_given)
    existing = {t.tax_rate.quantize(CENT): t for t in inv.taxes}
    for r in rows:
        tax = existing.pop(r.tax_rate, None)
        if tax is None:
            tax = PurchaseTax(tax_rate=r.tax_rate)
            inv.taxes.append(tax)
        tax.net = r.net
        tax.vat = r.vat
    for tax in existing.values():
        inv.taxes.remove(tax)
    inv.total_net = sum((r.net for r in rows), Decimal(0))
    inv.total_vat = sum((r.vat for r in rows), Decimal(0))
    inv.total_gross = inv.total_net + inv.total_vat


def vat_deviations(inv: PurchaseInvoice) -> list[tuple[Decimal, Decimal, Decimal]]:
    """(Satz, Steuer laut Beleg, gerechnete Steuer) je Satz mit Abweichung."""
    lines = [LineData(ln.name, ln.quantity, ln.unit_price, ln.tax_rate) for ln in inv.lines]
    given = {t.tax_rate: t.vat for t in inv.taxes}
    return [
        (r.tax_rate, r.vat, r.computed_vat)
        for r in tax_rows(lines, inv.prices_gross, given)
        if r.vat != r.computed_vat
    ]


def money_text(value: Decimal) -> str:
    return f"{core_api.format_money(value)} €"


def rate_text(rate: Decimal) -> str:
    return f"{rate.normalize():f}".replace(".", ",") + " %"


# ---------- Zustand ----------


def open_amount(inv: PurchaseInvoice) -> Decimal:
    if inv.status not in OPEN:
        return Decimal(0)
    return inv.total_gross - inv.paid_amount


def is_overdue(inv: PurchaseInvoice) -> bool:
    return inv.status in OPEN and inv.due_date is not None and inv.due_date < today()


def skonto_until(inv: PurchaseInvoice) -> date | None:
    if inv.skonto_days is None or inv.invoice_date is None:
        return None
    return inv.invoice_date + timedelta(days=inv.skonto_days)


def skonto_amount(inv: PurchaseInvoice) -> Decimal | None:
    if inv.skonto_percent is None:
        return None
    return cents(inv.total_gross * inv.skonto_percent / 100)


def supplier_label(inv: PurchaseInvoice, party: core_api.PartyInfo | None) -> str:
    if party is not None:
        return party.display_name
    return inv.supplier_name or ""


async def refresh_paid(session: AsyncSession, inv: PurchaseInvoice) -> None:
    """Bezahlten Betrag und Status aus den Zahlungen neu bestimmen."""
    paid = await session.scalar(
        select(func.coalesce(func.sum(PurchasePayment.amount), 0)).where(
            PurchasePayment.invoice_id == inv.id
        )
    )
    inv.paid_amount = Decimal(paid or 0)
    if inv.status in ("draft", "cancelled"):
        return
    if inv.paid_amount >= inv.total_gross:
        inv.status = "paid"
    elif inv.paid_amount > 0:
        inv.status = "partial"
    else:
        inv.status = "open"


# ---------- Prüfungen ----------


def _norm(value: str | None) -> str:
    return "".join((value or "").split()).upper()


async def duplicates(session: AsyncSession, inv: PurchaseInvoice) -> list[PurchaseInvoice]:
    """Andere, nicht stornierte Belege desselben Lieferanten mit derselben Rechnungsnummer."""
    if not inv.supplier_number or inv.party_id is None:
        return []
    candidates = await session.scalars(
        select(PurchaseInvoice).where(
            PurchaseInvoice.party_id == inv.party_id,
            PurchaseInvoice.id != inv.id,
            PurchaseInvoice.kind == inv.kind,
            PurchaseInvoice.status != "cancelled",
            PurchaseInvoice.supplier_number.is_not(None),
        )
    )
    key = _norm(inv.supplier_number)
    return [c for c in candidates if _norm(c.supplier_number) == key]


async def same_receipts(
    session: AsyncSession,
    supplier: str,
    day: date,
    gross: Decimal,
    exclude: uuid.UUID | None = None,
) -> list[PurchaseInvoice]:
    """Nicht stornierte Belege mit gleichem Händler, Datum und Betrag (seit 0.66)."""
    stmt = select(PurchaseInvoice).where(
        func.lower(func.trim(PurchaseInvoice.supplier_name)) == supplier.strip().lower(),
        PurchaseInvoice.invoice_date == day,
        PurchaseInvoice.total_gross == gross,
        PurchaseInvoice.kind == "invoice",
        PurchaseInvoice.status != "cancelled",
    )
    if exclude is not None:
        stmt = stmt.where(PurchaseInvoice.id != exclude)
    return list(await session.scalars(stmt.order_by(PurchaseInvoice.created_at)))


async def warnings(session: AsyncSession, inv: PurchaseInvoice) -> list[str]:
    """Hinweise zum Beleg; sie verhindern das Buchen nicht."""
    out = []
    for rate, given, computed in vat_deviations(inv):
        out.append(
            f"Umsatzsteuer {rate_text(rate)}: laut Beleg {money_text(given)}, gerechnet "
            f"{money_text(computed)} (Abweichung {money_text(given - computed)})"
        )
    if inv.lines and inv.total_gross == 0:
        out.append(
            "Beleg über 0,00 €: bitte prüfen, ob der Betrag richtig erkannt ist; gebucht gilt er "
            "gleich als bezahlt"
        )
    for dup in await duplicates(session, inv):
        what = f"Beleg {dup.number}" if dup.number else "ein Entwurf"
        out.append(
            f"Rechnungsnummer {inv.supplier_number} dieses Lieferanten gibt es schon ({what}, "
            f"{money_text(dup.total_gross)})"
        )
    if inv.paid_with and inv.supplier_name and inv.invoice_date:
        for dup in await same_receipts(
            session, inv.supplier_name, inv.invoice_date, inv.total_gross, inv.id
        ):
            what = f"Beleg {dup.number}" if dup.number else "ein Entwurf"
            out.append(f"Gleicher Händler, Tag und Betrag wie {what}: vielleicht doppelt erfasst")
    if inv.paid_with and inv.total_gross > SMALL_INVOICE:
        out.append(
            f"Über {money_text(SMALL_INVOICE)} reicht ein Kassenbon für den Vorsteuerabzug nicht: "
            "Dafür braucht es eine vollständige Rechnung mit deiner Anschrift"
        )
    party = await core_api.get_party(session, inv.party_id) if inv.party_id else None
    return out + await taxcase.hints(session, inv, party)


async def booking_errors(session: AsyncSession, inv: PurchaseInvoice) -> list[str]:
    """Was dem Buchen entgegensteht, als deutsche Sätze."""
    errors = []
    if inv.party_id is None and not (inv.supplier_name or "").strip():
        errors.append("Lieferant fehlt")
    if inv.party_id is not None and not (inv.supplier_number or "").strip():
        errors.append("Rechnungsnummer des Lieferanten fehlt")
    if inv.invoice_date is None:
        errors.append("Rechnungsdatum fehlt")
    if not inv.lines:
        errors.append("Mindestens eine Position fehlt")
    elif inv.total_gross < 0:
        # 0,00 € geht seit 0.44 (z. B. kostenloser Monat): gebucht gleich „bezahlt“
        errors.append("Der Betrag darf nicht negativ sein (dafür eine Gutschrift erfassen)")
    if positions := await accounts.missing(session, inv):
        errors.append("Konto fehlt in Position " + ", ".join(str(p) for p in positions))
    if not any(f.role == "original" for f in inv.files):
        errors.append("Belegdatei fehlt (ohne Beleg keine Buchung)")
    for rate, given, computed in vat_deviations(inv):
        if abs(given - computed) > VAT_TOLERANCE:
            errors.append(
                f"Umsatzsteuer {rate_text(rate)} weicht um mehr als "
                f"{money_text(VAT_TOLERANCE)} von der gerechneten ab; bitte prüfen"
            )
    if inv.service_date_end and inv.service_date and inv.service_date_end < inv.service_date:
        errors.append("Leistungszeitraum: Ende liegt vor dem Beginn")
    if any(d.status != "draft" for d in await duplicates(session, inv)):
        errors.append(
            f"Rechnungsnummer {inv.supplier_number} dieses Lieferanten ist schon gebucht "
            "(doppelte Rechnung?)"
        )
    if inv.credit_for_id is not None:
        base = await session.get(PurchaseInvoice, inv.credit_for_id)
        if base is None or base.kind != "invoice" or base.party_id != inv.party_id:
            errors.append("Die Gutschrift gehört zu keiner Rechnung dieses Lieferanten")
    return errors


# ---------- Buchen und Stornieren ----------


async def book(session: AsyncSession, inv: PurchaseInvoice, user_id: uuid.UUID | None) -> None:
    if inv.status != "draft":
        raise Conflict("Der Beleg ist schon gebucht")
    errors = await booking_errors(session, inv)
    if errors:
        raise Invalid("; ".join(errors))
    # Kleinbelege sind schon bezahlt, sie werden nie fällig
    if inv.due_date is None and inv.paid_with is None:
        inv.due_date = inv.invoice_date
    if inv.service_date is None:
        inv.service_date = inv.invoice_date
    inv.number = await core_api.issue_number(session, NUMBER_RANGE)
    inv.booked_at = datetime.now(UTC)
    inv.booked_by = user_id
    inv.status = "open"
    await session.flush()
    await refresh_paid(session, inv)
    await items.learn(session, inv)
    await accounts.learn(session, inv)
    core_api.record_event(
        session,
        action="eingangsrechnungen.invoice.booked",
        summary=f"{TITLES[inv.kind]} {inv.supplier_number or ''} als {inv.number} gebucht".replace(
            "  ", " "
        ),
        entity_type=ENTITY,
        entity_id=inv.id,
    )


async def cancel(session: AsyncSession, inv: PurchaseInvoice, reason: str) -> None:
    """Gebuchten Beleg stornieren (Erfassungsfehler); bleibt mit Grund erhalten."""
    if inv.status == "draft":
        raise Conflict("Entwürfe werden gelöscht, nicht storniert")
    if inv.status == "cancelled":
        raise Conflict("Der Beleg ist schon storniert")
    if inv.payments:
        raise Conflict("Erst die Zahlungen und Verrechnungen entfernen, dann stornieren")
    credits = await session.scalar(
        select(func.count())
        .select_from(PurchaseInvoice)
        .where(PurchaseInvoice.credit_for_id == inv.id, PurchaseInvoice.status != "cancelled")
    )
    if credits:
        raise Conflict("Zu dieser Rechnung gibt es eine Gutschrift; diese zuerst stornieren")
    inv.status = "cancelled"
    inv.cancelled_at = datetime.now(UTC)
    inv.cancel_reason = reason


async def delete_draft(session: AsyncSession, inv: PurchaseInvoice) -> None:
    if inv.status != "draft":
        raise Conflict("Gebuchte Belege lassen sich nicht löschen, nur stornieren")
    file_ids = [f.file_id for f in inv.files]
    await session.delete(inv)
    await session.flush()
    for file_id in file_ids:
        await core_api.delete_file(session, file_id)


# ---------- Dateien ----------


def sniff(data: bytes) -> str | None:
    """Erlaubte Belegformate am Inhalt erkennen: PDF, XML (E-Rechnung), PNG, JPEG."""
    head = data[:16]
    if head.startswith(b"%PDF-"):
        return "application/pdf"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    text_head = data[:200].lstrip(b"\xef\xbb\xbf").lstrip()
    if text_head.startswith(b"<?xml") or text_head.startswith(b"<"):
        return "application/xml"
    return None


async def file_owner(
    session: AsyncSession, sha256: str, exclude: uuid.UUID
) -> PurchaseInvoice | None:
    """Nicht stornierter Beleg, zu dem diese Datei schon gehört."""
    return await session.scalar(
        select(PurchaseInvoice)
        .join(PurchaseFile, PurchaseFile.invoice_id == PurchaseInvoice.id)
        .where(
            PurchaseFile.sha256 == sha256,
            PurchaseInvoice.id != exclude,
            PurchaseInvoice.status != "cancelled",
        )
        .limit(1)
    )


async def add_file(
    session: AsyncSession,
    settings,
    inv: PurchaseInvoice,
    *,
    filename: str,
    data: bytes,
    role: str | None = None,
    user_id: uuid.UUID | None = None,
) -> PurchaseFile:
    if inv.status != "draft":
        raise Conflict("Dateien lassen sich nur an Entwürfe anhängen")
    if not data:
        raise Invalid("Die Datei ist leer")
    if len(data) > MAX_FILE_SIZE:
        raise Invalid("Die Datei ist größer als 20 MB")
    content_type = sniff(data)
    if content_type is None:
        raise Invalid("Nur PDF, XML (E-Rechnung), PNG oder JPEG")
    sha = hashlib.sha256(data).hexdigest()
    if any(f.sha256 == sha for f in inv.files):
        raise Conflict("Diese Datei hängt schon an diesem Beleg")
    other = await file_owner(session, sha, inv.id)
    if other is not None:
        where = f"Beleg {other.number}" if other.number else "einem Entwurf"
        raise Conflict(f"Diese Datei gehört schon zu {where} ({supplier_hint(other)})")
    if role is None:
        role = "attachment" if any(f.role == "original" for f in inv.files) else "original"
    name = (filename or "beleg").strip()[-200:] or "beleg"
    stored = await core_api.save_file(
        session, settings, filename=name, data=data, content_type=content_type, created_by=user_id
    )
    row = PurchaseFile(
        file_id=stored.id,
        role=role,
        filename=name,
        content_type=content_type,
        size=len(data),
        sha256=sha,
    )
    inv.files.append(row)
    await session.flush()
    return row


async def supplier_matches(session: AsyncSession, data: dict) -> list[core_api.PartyMatch]:
    """Partner im Stamm zu den erkannten Lieferantendaten (seit 0.2)."""
    return await core_api.find_parties(
        session,
        vat_id=data.get("vat_id"),
        tax_number=data.get("tax_number"),
        iban=data.get("iban"),
        name=data.get("name"),
        emails=[data["email"]] if data.get("email") else [],
    )


def _split_name(full: str) -> tuple[str | None, str]:
    parts = full.split()
    return (" ".join(parts[:-1]) or None, parts[-1])


def supplier_party_data(data: dict) -> tuple[dict, list[dict], list[dict]]:
    """Erkannte Lieferantendaten → (Partner, Ansprechpartner, Bankverbindungen) für
    `core_api.create_party`. Unvollständige Anschrift wird ausgelassen."""
    party: dict = {
        "kind": "company",
        "company_name": data["name"],
        "is_customer": False,
        "is_supplier": True,
    }
    for key in ("vat_id", "tax_number", "email", "phone"):
        if data.get(key):
            party[key] = data[key]
    if all(data.get(k) for k in ("street", "postal_code", "city")):
        party["addresses"] = [
            {
                "kind": "billing",
                "street": data["street"],
                "postal_code": data["postal_code"],
                "city": data["city"],
                "country": (data.get("country") or "DE").upper(),
            }
        ]
    contacts = []
    if (contact := (data.get("contact_name") or "").strip()) and contact != data["name"]:
        first, last = _split_name(contact)
        contacts.append({"first_name": first, "last_name": last, "is_primary": True})
    banks = [{"iban": data["iban"], "bic": data.get("bic")}] if data.get("iban") else []
    return party, contacts, banks


def supplier_hint(inv: PurchaseInvoice) -> str:
    parts = [inv.supplier_name, inv.supplier_number, money_text(inv.total_gross)]
    return ", ".join(p for p in parts if p)


async def remove_file(session: AsyncSession, inv: PurchaseInvoice, row: PurchaseFile) -> None:
    if inv.status != "draft":
        raise Conflict("Dateien gebuchter Belege sind unveränderbar")
    file_id = row.file_id
    was_original = row.role == "original"
    inv.files.remove(row)
    await session.flush()
    await core_api.delete_file(session, file_id)
    if was_original:
        rest = [f for f in inv.files if f.role == "attachment"]
        if rest:
            rest[0].role = "original"


# ---------- Zahlungen ----------


async def add_payment(
    session: AsyncSession,
    inv: PurchaseInvoice,
    *,
    paid_on: date,
    amount: Decimal,
    method: str,
    note: str | None = None,
    source: str | None = None,
    source_ref: str | None = None,
    user_id: uuid.UUID | None = None,
) -> PurchasePayment:
    if inv.status not in OPEN:
        raise Conflict("Zahlungen nur für offene oder teilweise bezahlte Belege")
    if method == "offset":
        raise Invalid("Verrechnungen über „Mit Gutschrift verrechnen“")
    if amount <= 0:
        raise Invalid("Der Betrag muss größer als 0 sein")
    rest = open_amount(inv)
    if amount > rest:
        raise Invalid(f"Höchstens der offene Betrag ({money_text(rest)})")
    payment = PurchasePayment(
        invoice_id=inv.id,
        paid_on=paid_on,
        amount=amount,
        method=method,
        note=note,
        source=source,
        source_ref=source_ref,
        created_by=user_id,
    )
    session.add(payment)
    await session.flush()
    await refresh_paid(session, inv)
    return payment


async def offset(
    session: AsyncSession,
    credit: PurchaseInvoice,
    target: PurchaseInvoice,
    on: date,
    user_id: uuid.UUID | None = None,
) -> Decimal:
    """Gutschrift mit einer offenen Rechnung desselben Lieferanten verrechnen (paarweise)."""
    if credit.kind != "credit_note" or target.kind != "invoice":
        raise Invalid("Verrechnet wird eine Gutschrift mit einer Rechnung")
    if credit.party_id is None or credit.party_id != target.party_id:
        raise Invalid("Gutschrift und Rechnung müssen vom selben Lieferanten sein")
    if credit.status not in OPEN or target.status not in OPEN:
        raise Conflict("Beide Belege müssen gebucht und offen sein")
    amount = min(open_amount(credit), open_amount(target))
    for inv, other in ((credit, target), (target, credit)):
        session.add(
            PurchasePayment(
                invoice_id=inv.id,
                paid_on=on,
                amount=amount,
                method="offset",
                related_invoice_id=other.id,
                note=f"Verrechnet mit {other.number}",
                created_by=user_id,
            )
        )
    await session.flush()
    await refresh_paid(session, credit)
    await refresh_paid(session, target)
    return amount


async def delete_payment(session: AsyncSession, payment: PurchasePayment) -> None:
    """Zahlung entfernen; bei Verrechnungen auch die Gegenbuchung."""
    touched = {payment.invoice_id}
    if payment.method == "offset" and payment.related_invoice_id is not None:
        partner = await session.scalar(
            select(PurchasePayment).where(
                PurchasePayment.invoice_id == payment.related_invoice_id,
                PurchasePayment.related_invoice_id == payment.invoice_id,
                PurchasePayment.method == "offset",
                PurchasePayment.amount == payment.amount,
            )
        )
        if partner is not None:
            touched.add(partner.invoice_id)
            await session.delete(partner)
    await session.delete(payment)
    await session.flush()
    for invoice_id in touched:
        inv = await session.get(PurchaseInvoice, invoice_id)
        if inv is not None:
            await session.refresh(inv, ["payments"])
            await refresh_paid(session, inv)


# ---------- Kontierung gebuchter Belege ----------


def change_due_date(
    session: AsyncSession, inv: PurchaseInvoice, due_date: date, reason: str | None
) -> None:
    """Fälligkeit eines gebuchten Belegs ändern (seit 0.43), mit Eintrag im Audit-Log. Die
    Fälligkeit ist Zahlungsplanung, kein Inhalt des Belegs; die Datenbank lässt sie zu."""
    if inv.status == "draft":
        raise Conflict("Entwürfe werden über das Formular geändert")
    if inv.status == "cancelled":
        raise Conflict("Stornierte Belege werden nicht mehr geändert")
    if inv.invoice_date is not None and due_date < inv.invoice_date:
        raise Invalid("Die Fälligkeit liegt vor dem Rechnungsdatum")
    if inv.due_date == due_date:
        return
    old = f"{inv.due_date:%d.%m.%Y}" if inv.due_date else "–"
    inv.due_date = due_date
    why = f" ({reason.strip()})" if reason and reason.strip() else ""
    core_api.record_event(
        session,
        action="eingangsrechnungen.invoice.due_date",
        summary=f"Fälligkeit von {inv.number} geändert: {old} → {due_date:%d.%m.%Y}{why}",
        entity_type=ENTITY,
        entity_id=inv.id,
    )


async def change_accounts(
    session: AsyncSession, inv: PurchaseInvoice, changes: dict[int, str]
) -> None:
    """Konten von Positionen eines gebuchten Belegs ändern, mit Eintrag im Audit-Log."""
    if inv.status == "draft":
        raise Conflict("Entwürfe werden über das Formular kontiert")
    if inv.status == "cancelled":
        raise Conflict("Stornierte Belege werden nicht mehr kontiert")
    by_position = {ln.position: ln for ln in inv.lines}
    if unknown := sorted(set(changes) - set(by_position)):
        raise Invalid("Position " + ", ".join(map(str, unknown)) + " gibt es nicht")
    parts = []
    for position, account in sorted(changes.items()):
        ln = by_position[position]
        if ln.account == account:
            continue
        parts.append(f"Position {position}: {ln.account or '–'} → {account}")
        ln.account, ln.account_source = account, "manual"
    if not parts:
        return
    await session.flush()
    await accounts.learn(session, inv)
    core_api.record_event(
        session,
        action="eingangsrechnungen.invoice.accounts",
        summary=f"Kontierung von {inv.number} geändert: " + "; ".join(parts),
        entity_type=ENTITY,
        entity_id=inv.id,
    )
