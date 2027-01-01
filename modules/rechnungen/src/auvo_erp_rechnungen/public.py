"""Öffentliche Schnittstelle für andere Module (E-Rechnung, Mahnwesen, Dolibarr-Import, Bank).

Stabil innerhalb einer Hauptversion. Beträge brutto, Steuer herausgerechnet. Funktionen, die
etwas ändern, speichern nicht selbst (Transaktion des Aufrufers).
"""

import hashlib
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal

from auvo_erp import core_api
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from . import service
from .hooks import (
    CheckResult,
    SealFile,
    SealHook,
    SealOutcome,
    SealRefused,
    register_seal_hook,
    unregister_seal_hook,
)
from .models import WRITE_OFFS, Invoice, InvoiceLine, Payment
from .vat import VatEvent, vat_events

__all__ = [
    "CashPayment",
    "CheckResult",
    "DeductionInfo",
    "InvoiceInfo",
    "InvoiceLineInfo",
    "LegacyLine",
    "LegacyPayment",
    "PaymentError",
    "PaymentInfo",
    "SealFile",
    "cash_payments",
    "SealHook",
    "SealOutcome",
    "SealRefused",
    "VatEvent",
    "delete_payment",
    "dolibarr_invoice_ids",
    "draft_count",
    "find_payments",
    "get_invoice",
    "import_legacy",
    "import_offset",
    "invoices_for_order",
    "invoices_for_party",
    "open_invoices",
    "payments_by_ids",
    "read_pdf",
    "record_payment",
    "register_seal_hook",
    "set_payment_source",
    "unregister_seal_hook",
    "vat_events",
]


@dataclass(frozen=True)
class InvoiceLineInfo:
    position: int
    kind: str  # item | free | text | heading | subtotal
    item_id: uuid.UUID | None
    item_number: str | None
    name: str | None
    description: str | None
    quantity: Decimal
    unit: str | None  # UN/ECE-Code, z. B. C62
    unit_price_gross: Decimal
    discount_percent: Decimal
    tax_rate: Decimal
    total_gross: Decimal | None
    is_service: bool = False  # seit 0.96


@dataclass(frozen=True)
class DeductionInfo:
    """In einer Schlussrechnung abgezogene Abschlagsrechnung (seit 0.8)."""

    advance_id: uuid.UUID
    advance_number: str
    advance_date: date
    gross: Decimal
    net: Decimal
    vat: Decimal


@dataclass(frozen=True)
class InvoiceInfo:
    id: uuid.UUID
    number: str | None  # None bei Entwürfen
    kind: str  # invoice | advance | final | cancellation
    status: str  # draft | open | partial | paid | cancelled
    party_id: uuid.UUID
    contact_id: uuid.UUID | None
    invoice_date: date
    service_date: date
    service_date_end: date | None
    due_date: date
    payment_terms_days: int
    customer_reference: str | None
    subject: str | None
    discount_percent: Decimal
    total_gross: Decimal
    total_net: Decimal
    total_vat: Decimal
    deducted_gross: Decimal
    amount_due: Decimal
    paid_amount: Decimal
    overdue: bool
    small_business: bool
    order_id: uuid.UUID | None
    order_number: str | None
    cancels_id: uuid.UUID | None
    legacy: bool
    finalized_at: datetime | None
    sent_at: datetime | None
    lines: tuple[InvoiceLineInfo, ...] = ()
    # Mahnwesen (seit 0.2): erreichte Stufe (0 = nicht gemahnt), letzte Mahnung, Mahnsperre
    dunning_level: int = 0
    last_dunned_at: date | None = None
    dunning_block: str | None = None
    # Skonto (seit 0.5): Satz, Frist, Betrag vom zu zahlenden Betrag und letzter Tag
    skonto_percent: Decimal | None = None
    skonto_days: int | None = None
    skonto_amount: Decimal | None = None
    skonto_until: date | None = None
    # E-Rechnung (seit 0.8): Format für diese Rechnung (None = wie beim Kunden), abweichende
    # Leitweg-ID, abgezogene Abschläge (nur mit Positionen), Rabatt auf alles in %
    einvoice_format: str | None = None
    leitweg_id: str | None = None
    deductions: tuple[DeductionInfo, ...] = ()
    # ohne Umsatzsteuer (seit 0.96): eu | export | reverse | exempt (mit Grund); die
    # Einzelpreise bleiben brutto mit ihrem Satz, die Summen sind netto
    tax_case: str | None = None
    tax_reason: str | None = None


@dataclass(frozen=True)
class LegacyLine:
    """Position eines Altbelegs (z. B. aus Dolibarr)."""

    name: str | None
    quantity: Decimal
    unit_price_gross: Decimal
    tax_rate: Decimal
    kind: str = "free"
    description: str | None = None
    unit: str | None = "C62"
    discount_percent: Decimal = Decimal(0)
    item_number: str | None = None
    item_id: uuid.UUID | None = None


@dataclass(frozen=True)
class LegacyPayment:
    """Zahlung zu einem Altbeleg (seit 0.3); Erstattungen negativ."""

    paid_on: date
    amount: Decimal
    # transfer | cash | card | paypal | other; Ausbuchung (seit 0.4): skonto | bad_debt | write_off
    method: str = "other"
    note: str | None = "aus Altsystem übernommen"


@dataclass(frozen=True)
class PaymentInfo:
    """Zahlung oder Ausbuchung an einer Rechnung (seit 0.5)."""

    id: uuid.UUID
    invoice_id: uuid.UUID
    invoice_number: str | None
    party_id: uuid.UUID
    paid_on: date
    amount: Decimal
    # transfer | cash | card | paypal | other | offset; Ausbuchung: skonto | bad_debt | write_off
    method: str
    note: str | None
    source: str | None
    source_ref: str | None


@dataclass(frozen=True)
class CashPayment:
    """Zahlung, die Geld bewegt hat (seit 0.9, für die EÜR): Eingang positiv, Erstattung
    negativ, anteilig in Netto und Umsatzsteuer der Rechnung geteilt (`net + vat = amount`)."""

    id: uuid.UUID
    invoice_id: uuid.UUID
    invoice_number: str | None
    invoice_kind: str
    invoice_date: date
    party_id: uuid.UUID
    paid_on: date
    amount: Decimal
    net: Decimal
    vat: Decimal
    method: str
    small_business: bool
    source: str | None
    source_ref: str | None
    # seit 0.89.1: übernommener Altbeleg ohne ausgewiesene Steuer. Ihm fehlt das Kennzeichen
    # `small_business`, und nach dem Festschreiben lässt es sich nicht nachtragen.
    legacy_untaxed: bool = False
    # ohne Umsatzsteuer (seit 0.96): Steuerfall und Anteil für Leistungen am Betrag
    tax_case: str | None = None
    services: Decimal = Decimal(0)


class PaymentError(ValueError):
    """Zahlung nicht möglich; Text auf Deutsch für die Oberfläche."""


def _info(inv: Invoice, with_lines: bool) -> InvoiceInfo:
    lines = tuple(
        InvoiceLineInfo(
            position=ln.position,
            kind=ln.kind,
            item_id=ln.item_id,
            item_number=ln.item_number,
            name=ln.name,
            description=ln.description,
            quantity=ln.quantity,
            unit=ln.unit,
            unit_price_gross=ln.unit_price_gross,
            discount_percent=ln.discount_percent,
            tax_rate=ln.tax_rate,
            total_gross=ln.total_gross,
            is_service=ln.is_service,
        )
        for ln in (inv.lines if with_lines else ())
    )
    return InvoiceInfo(
        id=inv.id,
        number=inv.number,
        kind=inv.kind,
        status=inv.status,
        party_id=inv.party_id,
        contact_id=inv.contact_id,
        invoice_date=inv.invoice_date,
        service_date=inv.service_date,
        service_date_end=inv.service_date_end,
        due_date=inv.due_date,
        payment_terms_days=inv.payment_terms_days,
        customer_reference=inv.customer_reference,
        subject=inv.subject,
        discount_percent=inv.discount_percent,
        total_gross=inv.total_gross,
        total_net=inv.total_net,
        total_vat=inv.total_vat,
        deducted_gross=inv.deducted_gross,
        amount_due=inv.amount_due,
        paid_amount=inv.paid_amount,
        overdue=service.is_overdue(inv),
        small_business=inv.small_business,
        tax_case=inv.tax_case,
        tax_reason=inv.tax_reason,
        order_id=inv.order_id,
        order_number=inv.order_number,
        cancels_id=inv.cancels_id,
        legacy=inv.legacy,
        finalized_at=inv.finalized_at,
        sent_at=inv.sent_at,
        lines=lines,
        dunning_level=inv.dunning_level,
        last_dunned_at=inv.last_dunned_at,
        dunning_block=inv.dunning_block,
        skonto_percent=inv.skonto_percent,
        skonto_days=inv.skonto_days,
        skonto_amount=service.skonto_amount(inv),
        skonto_until=service.skonto_until(inv),
        einvoice_format=inv.einvoice_format,
        leitweg_id=inv.leitweg_id,
        deductions=tuple(
            DeductionInfo(
                advance_id=d.advance_id,
                advance_number=d.advance_number,
                advance_date=d.advance_date,
                gross=d.gross,
                net=d.net,
                vat=d.vat,
            )
            for d in (inv.deductions if with_lines else ())
        ),
    )


def invoice_info(inv: Invoice) -> InvoiceInfo:
    """Rechnung mit Positionen und Abzügen (für die Haken beim Festschreiben)."""
    return _info(inv, with_lines=True)


async def get_invoice(session: AsyncSession, invoice_id: uuid.UUID) -> InvoiceInfo | None:
    """Rechnung mit Positionen und Abzügen."""
    inv = await session.scalar(
        select(Invoice)
        .where(Invoice.id == invoice_id)
        .options(selectinload(Invoice.lines), selectinload(Invoice.deductions))
    )
    return _info(inv, with_lines=True) if inv else None


async def invoices_for_party(
    session: AsyncSession, party_id: uuid.UUID, *, only_open: bool = False
) -> list[InvoiceInfo]:
    """Festgeschriebene Rechnungen eines Kunden, neueste zuerst, ohne Positionen;
    `only_open`: nur offene und teilweise bezahlte (z. B. für Mahnungen)."""
    stmt = select(Invoice).where(Invoice.party_id == party_id, Invoice.status != "draft")
    if only_open:
        stmt = stmt.where(Invoice.status.in_(service.OPEN))
    stmt = stmt.order_by(Invoice.invoice_date.desc(), Invoice.number.desc())
    return [_info(inv, with_lines=False) for inv in await session.scalars(stmt)]


async def invoices_for_order(session: AsyncSession, order_id: uuid.UUID) -> list[InvoiceInfo]:
    """Alle Rechnungen zu einem Auftrag, auch Entwürfe und Stornos (seit 0.52), ohne
    Positionen; z. B. bevor eine Testbestellung entfernt wird."""
    stmt = select(Invoice).where(Invoice.order_id == order_id).order_by(Invoice.created_at)
    return [_info(inv, with_lines=False) for inv in await session.scalars(stmt)]


async def read_pdf(session: AsyncSession, settings, invoice_id: uuid.UUID) -> bytes:
    """Das aufbewahrte PDF (z. B. zum Einbetten der E-Rechnung); prüft die Prüfsumme.
    LookupError ohne PDF, ValueError bei falscher Prüfsumme."""
    inv = await session.get(Invoice, invoice_id)
    if inv is None or inv.pdf_file_id is None:
        raise LookupError(f"Kein PDF zur Rechnung {invoice_id}")
    _, data = await core_api.read_file(session, settings, inv.pdf_file_id)
    if hashlib.sha256(data).hexdigest() != inv.pdf_sha256:
        raise ValueError(f"Prüfsumme des PDFs zur Rechnung {inv.number} stimmt nicht")
    return data


async def import_legacy(
    session: AsyncSession,
    settings,
    *,
    number: str,
    party_id: uuid.UUID,
    invoice_date: date,
    lines: Sequence[LegacyLine],
    pdf: bytes,
    service_date: date | None = None,
    due_date: date | None = None,
    kind: str = "invoice",
    subject: str | None = None,
    customer_reference: str | None = None,
    discount_percent: Decimal = Decimal(0),
    small_business: bool = False,
    totals: tuple[Decimal, Decimal, Decimal] | None = None,
    paid_amount: Decimal = Decimal(0),
    paid_on: date | None = None,
    cancelled: bool = False,
    dolibarr_id: int | None = None,
    created_by: uuid.UUID | None = None,
    corrects_id: uuid.UUID | None = None,
    payments: Sequence[LegacyPayment] = (),
) -> uuid.UUID:
    """Altbeleg übernehmen: festgeschrieben mit alter Nummer und Original-PDF (Prüfsumme), ohne
    den Nummernkreis zu verbrauchen; dessen Startwert stellt der Mandant passend ein.

    Wiederholbar: mit gleicher `dolibarr_id` kommt die schon übernommene Rechnung zurück.
    totals: (brutto, netto, Steuer) aus dem Altsystem, sonst aus den Positionen berechnet.
    paid_amount: bereits bezahlt (eine Zahlung „aus Altsystem übernommen“); genauer mit
    `payments` (je Zahlung Datum, Betrag, Art; seit 0.3).
    kind "credit_note": Rechnungskorrektur (negative Beträge), `corrects_id` = korrigierte
    Rechnung bzw. bei "cancellation" die stornierte. Verrechnungen mit `import_offset`.
    ValueError: Nummer vergeben, Art unbekannt, Kunde fehlt.
    """
    if dolibarr_id is not None:
        existing = await session.scalar(
            select(Invoice.id).where(Invoice.dolibarr_id == dolibarr_id)
        )
        if existing is not None:
            return existing
    if kind not in ("invoice", "advance", "final", "cancellation", "credit_note"):
        raise ValueError(f"Unbekannte Rechnungsart: {kind}")
    if await session.scalar(select(Invoice.id).where(Invoice.number == number)):
        raise ValueError(f"Rechnungsnummer {number} ist schon vergeben")
    if await core_api.get_party(session, party_id) is None:
        raise ValueError(f"Kunde {party_id} nicht gefunden")
    inv = Invoice(
        id=uuid.uuid4(),
        kind=kind,
        status="draft",
        party_id=party_id,
        invoice_date=invoice_date,
        service_date=service_date or invoice_date,
        payment_terms_days=(due_date - invoice_date).days if due_date else 0,
        due_date=due_date or invoice_date,
        subject=subject,
        customer_reference=customer_reference,
        discount_percent=discount_percent,
        custom={},
        legacy=True,
        dolibarr_id=dolibarr_id,
        created_by=created_by,
        cancels_id=corrects_id,
    )
    inv.lines = [
        InvoiceLine(
            position=i + 1,
            kind=ln.kind,
            item_number=ln.item_number,
            name=ln.name,
            description=ln.description,
            quantity=ln.quantity,
            unit=ln.unit,
            unit_price_gross=ln.unit_price_gross,
            item_id=ln.item_id,
            price_manual=True,
            discount_percent=ln.discount_percent,
            tax_rate=ln.tax_rate,
        )
        for i, ln in enumerate(lines)
    ]
    inv.deductions = []
    await service.recalc(session, inv, small_business=small_business)
    if totals is not None:
        inv.total_gross, inv.total_net, inv.total_vat = totals
        inv.amount_due = inv.total_gross
    session.add(inv)
    await session.flush()  # Positionen vor dem Festschreiben speichern (Trigger)
    stored = await core_api.save_file(
        session,
        settings,
        filename=f"{service.FILENAMES[kind]}_{number}.pdf",
        data=pdf,
        content_type="application/pdf",
        created_by=created_by,
    )
    inv.number = number
    inv.finalized_at = service.now()
    inv.pdf_file_id = stored.id
    inv.pdf_sha256 = hashlib.sha256(pdf).hexdigest()
    inv.status = "cancelled" if cancelled or kind == "cancellation" else "open"
    if cancelled:
        inv.cancelled_at = service.now()
    if paid_amount and not payments:
        payments = [LegacyPayment(paid_on or invoice_date, paid_amount)]
    for p in () if cancelled else payments:  # stornierte Belege ohne Zahlungen
        if p.amount == 0:
            continue
        if p.method not in ("transfer", "cash", "card", "paypal", "other", *WRITE_OFFS):
            raise ValueError(f"Unbekannte Zahlungsart: {p.method}")
        session.add(
            Payment(
                invoice_id=inv.id,
                paid_on=p.paid_on,
                amount=p.amount,
                method=p.method,
                note=p.note,
                created_by=created_by,
            )
        )
    if not cancelled and kind != "cancellation":
        await service.update_paid(session, inv)
    core_api.record_event(
        session,
        action="rechnungen.invoice.imported",
        summary=f"Altbeleg {number} übernommen",
        entity_type=service.ENTITY,
        entity_id=inv.id,
    )
    await session.flush()
    return inv.id


async def import_offset(
    session: AsyncSession,
    *,
    credit_id: uuid.UUID,
    invoice_id: uuid.UUID,
    amount: Decimal,
    paid_on: date,
    created_by: uuid.UUID | None = None,
) -> bool:
    """Verrechnung aus dem Altsystem: Rechnungskorrektur mindert eine Rechnung um `amount`
    (positiv). Wiederholbar: gibt es zwischen beiden schon eine Verrechnung, passiert nichts.
    True, wenn gebucht wurde. ValueError, wenn ein Beleg fehlt oder keine Korrektur ist."""
    credit = await session.get(Invoice, credit_id)
    original = await session.get(Invoice, invoice_id)
    if credit is None or original is None:
        raise ValueError("Beleg für die Verrechnung nicht gefunden")
    if credit.kind != "credit_note":
        raise ValueError(f"{credit.number} ist keine Rechnungskorrektur")
    exists = await session.scalar(
        select(Payment.id).where(
            Payment.invoice_id == original.id,
            Payment.related_invoice_id == credit.id,
            Payment.method == "offset",
        )
    )
    if exists is not None or amount <= 0:
        return False
    await service.offset(session, credit, original, amount, created_by, paid_on)
    return True


async def dolibarr_invoice_ids(session: AsyncSession) -> dict[int, uuid.UUID]:
    """Zuordnung Dolibarr-ID → Rechnung (für Bezüge bei Korrekturen und Verrechnungen)."""
    rows = await session.execute(
        select(Invoice.dolibarr_id, Invoice.id).where(Invoice.dolibarr_id.is_not(None))
    )
    return {d: i for d, i in rows.all()}


# ---------- Zahlungen für andere Module (seit 0.5, z. B. Bank) ----------


def _payment_info(p: Payment, inv: Invoice) -> PaymentInfo:
    return PaymentInfo(
        id=p.id,
        invoice_id=p.invoice_id,
        invoice_number=inv.number,
        party_id=inv.party_id,
        paid_on=p.paid_on,
        amount=p.amount,
        method=p.method,
        note=p.note,
        source=p.source,
        source_ref=p.source_ref,
    )


async def open_invoices(
    session: AsyncSession, *, party_id: uuid.UUID | None = None
) -> list[InvoiceInfo]:
    """Offene und teilweise bezahlte Belege (alle Arten), älteste zuerst, ohne Positionen.
    Offen ist `amount_due - paid_amount`."""
    stmt = select(Invoice).where(Invoice.status.in_(service.OPEN))
    if party_id is not None:
        stmt = stmt.where(Invoice.party_id == party_id)
    stmt = stmt.order_by(Invoice.invoice_date, Invoice.number)
    return [_info(inv, with_lines=False) for inv in await session.scalars(stmt)]


async def record_payment(
    session: AsyncSession,
    invoice_id: uuid.UUID,
    *,
    paid_on: date,
    amount: Decimal,
    source: str,
    source_ref: str,
    method: str = "transfer",
    note: str | None = None,
    write_off_rest: str | None = None,
    created_by: uuid.UUID | None = None,
) -> list[PaymentInfo]:
    """Zahlung mit Herkunft eintragen (z. B. source="bank", source_ref=ID der Bankbuchung);
    `write_off_rest` ("skonto", "bad_debt", "write_off") bucht einen verbleibenden Rest gleich
    aus, mit derselben Herkunft. Rückgabe: angelegte Zeilen. PaymentError mit deutschem Text,
    wenn die Rechnung keine Zahlung annimmt."""
    if method not in ("transfer", "cash", "card", "paypal", "other"):
        raise PaymentError(f"Unbekannte Zahlungsart {method}")
    if write_off_rest is not None and write_off_rest not in WRITE_OFFS:
        raise PaymentError(f"Unbekannter Grund zum Ausbuchen {write_off_rest}")
    inv = await session.get(Invoice, invoice_id)
    if inv is None:
        raise PaymentError("Rechnung nicht gefunden")
    try:
        created = await service.add_payment(
            session,
            inv,
            paid_on=paid_on,
            amount=amount,
            method=method,
            note=note,
            write_off_rest=write_off_rest,
            user_id=created_by,
            source=source,
            source_ref=source_ref,
        )
    except (service.Conflict, service.Invalid) as exc:
        raise PaymentError(str(exc)) from exc
    return [_payment_info(p, inv) for p in created]


async def _with_invoices(session: AsyncSession, stmt) -> list[PaymentInfo]:
    rows = await session.execute(
        stmt.join(Invoice, Invoice.id == Payment.invoice_id).add_columns(Invoice)
    )
    return [_payment_info(p, inv) for p, inv in rows.all()]


async def find_payments(
    session: AsyncSession,
    *,
    amount: Decimal,
    around: date,
    days: int = 3,
    without_source: bool = True,
) -> list[PaymentInfo]:
    """Schon erfasste Zahlungen (keine Ausbuchungen und Verrechnungen) mit genau diesem Betrag
    und Datum ± `days`, z. B. um eine von Hand erfasste Zahlung einer Bankbuchung zuzuordnen.
    `without_source`: nur Zahlungen, die noch keiner Herkunft zugeordnet sind."""
    stmt = select(Payment).where(
        Payment.amount == amount,
        Payment.paid_on.between(around - timedelta(days=days), around + timedelta(days=days)),
        Payment.method.not_in((*WRITE_OFFS, "offset")),
    )
    if without_source:
        stmt = stmt.where(Payment.source.is_(None))
    return await _with_invoices(session, stmt.order_by(Payment.paid_on, Payment.id))


async def payments_by_ids(session: AsyncSession, ids: Sequence[uuid.UUID]) -> list[PaymentInfo]:
    """Die noch vorhandenen Zahlungen aus `ids` (eine in den Rechnungen entfernte fehlt)."""
    if not ids:
        return []
    return await _with_invoices(session, select(Payment).where(Payment.id.in_(list(ids))))


async def set_payment_source(
    session: AsyncSession,
    payment_id: uuid.UUID,
    source: str | None,
    source_ref: str | None,
) -> PaymentInfo:
    """Herkunft einer erfassten Zahlung setzen (zuordnen) oder mit None entfernen.
    PaymentError, wenn sie fehlt oder schon einer anderen Herkunft gehört."""
    payment = await session.get(Payment, payment_id)
    if payment is None:
        raise PaymentError("Zahlung nicht gefunden")
    if (source is None) != (source_ref is None):
        raise PaymentError("Herkunft und Bezug nur gemeinsam")
    if (
        source is not None
        and payment.source is not None
        and (payment.source, payment.source_ref) != (source, source_ref)
    ):
        raise PaymentError("Zahlung ist schon einer anderen Buchung zugeordnet")
    payment.source, payment.source_ref = source, source_ref
    await session.flush()
    inv = await session.get(Invoice, payment.invoice_id)
    return _payment_info(payment, inv)


async def delete_payment(session: AsyncSession, payment_id: uuid.UUID) -> bool:
    """Zahlung entfernen (z. B. Zuordnung rückgängig); False, wenn es sie nicht mehr gibt."""
    payment = await session.get(Payment, payment_id)
    if payment is None:
        return False
    await service.delete_payment(session, payment)
    return True


def _split(amount: Decimal, inv: Invoice) -> tuple[Decimal, Decimal]:
    """Zahlung anteilig in Netto und Steuer teilen: Verhältnis des noch zu zahlenden Betrags
    (bei Schlussrechnungen ohne die abgezogenen Abschläge, deren Steuer schon gezahlt ist)."""
    gross = inv.total_gross - sum((d.gross for d in inv.deductions), Decimal(0))
    vat = inv.total_vat - sum((d.vat for d in inv.deductions), Decimal(0))
    if inv.small_business or gross == 0 or vat == 0:
        return amount, Decimal("0.00")
    tax = (amount * vat / gross).quantize(Decimal("0.01"))
    return amount - tax, tax


def _services(amount: Decimal, inv: Invoice) -> Decimal:
    """Anteil der Zahlung, der auf Leistungen entfällt; nur bei EU und Drittland von Belang."""
    if inv.tax_case not in core_api.BY_SUPPLY or not inv.total_gross:
        return Decimal("0.00")
    groups = service.totals_of(inv).vat_groups
    services = sum((g.gross for g in groups if g.is_service), Decimal(0))
    return (amount * services / inv.total_gross).quantize(Decimal("0.01"))


async def cash_payments(session: AsyncSession, date_from: date, date_to: date) -> list[CashPayment]:
    """Zahlungen mit Geldfluss im Zeitraum (Zahltag, beide Tage eingeschlossen), für die EÜR
    nach dem Zuflussprinzip. Ausbuchungen (Skonto, Forderungsausfall) und Verrechnungen mit
    Gutschriften bewegen kein Geld und fehlen."""
    rows = await session.execute(
        select(Payment, Invoice)
        .join(Invoice, Invoice.id == Payment.invoice_id)
        .where(
            Payment.paid_on.between(date_from, date_to),
            Payment.method.not_in((*WRITE_OFFS, "offset")),
        )
        .options(selectinload(Invoice.deductions), selectinload(Invoice.lines))
        .order_by(Payment.paid_on, Payment.id)
    )
    out = []
    for p, inv in rows.all():
        net, vat = _split(p.amount, inv)
        out.append(
            CashPayment(
                id=p.id,
                invoice_id=inv.id,
                invoice_number=inv.number,
                invoice_kind=inv.kind,
                invoice_date=inv.invoice_date,
                party_id=inv.party_id,
                paid_on=p.paid_on,
                amount=p.amount,
                net=net,
                vat=vat,
                method=p.method,
                small_business=inv.small_business,
                source=p.source,
                source_ref=p.source_ref,
                legacy_untaxed=inv.legacy and inv.total_vat == 0,
                tax_case=inv.tax_case,
                services=_services(p.amount, inv),
            )
        )
    return out


async def draft_count(session: AsyncSession, until: date) -> int:
    """Entwürfe mit Datum bis `until`, für den Jahresabschluss (seit 0.69)."""
    return await session.scalar(
        select(func.count())
        .select_from(Invoice)
        .where(Invoice.status == "draft", Invoice.invoice_date <= until)
    )
