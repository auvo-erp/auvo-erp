"""Öffentliche Schnittstelle für andere Module (Bank, Rechnungsimport, EÜR).

Stabil innerhalb einer Hauptversion. Beträge laut Beleg, immer positiv (auch bei Gutschriften).
Funktionen, die etwas ändern, speichern nicht selbst (Transaktion des Aufrufers).
"""

import asyncio
import uuid
from collections.abc import Callable, Collection, Sequence
from dataclasses import asdict, dataclass
from datetime import date, datetime
from decimal import Decimal

from auvo_erp import core_api
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from . import accounts, items, sepa, service, taxcase, transfers
from .hooks import InvoiceHook, register_invoice_hook, unregister_invoice_hook
from .models import (
    OWED_CASES,
    PurchaseFile,
    PurchaseInvoice,
    PurchaseLine,
    PurchasePayment,
    PurchaseTransfer,
)
from .transfers import TransferError
from .vat import PurchaseVatEvent, vat_events
from .vat import shares as vat_shares

__all__ = [
    "PurchaseVatEvent",
    "set_transfer_state",
    "transfer_batch",
    "transfer_info",
    "transfer_order",
    "transfer_orders",
    "transfer_xml",
    "transfers_xml",
    "valid_invoices",
    "CashPart",
    "CashPayment",
    "DraftLine",
    "DraftTax",
    "InvoiceHook",
    "InvoiceInfo",
    "InvoiceLineInfo",
    "PaymentError",
    "PaymentInfo",
    "SupplierData",
    "TransferError",
    "TransferOrder",
    "booked_invoices",
    "cash_payments",
    "create_draft",
    "delete_payment",
    "document_text",
    "draft_count",
    "find_invoices",
    "find_payments",
    "get_invoice",
    "invoice_by_file",
    "invoices_by_accounts",
    "open_invoices",
    "payments_by_ids",
    "pending_import_count",
    "record_payment",
    "register_invoice_hook",
    "set_payment_source",
    "unregister_invoice_hook",
    "vat_events",
]


@dataclass(frozen=True)
class InvoiceLineInfo:
    position: int
    name: str
    supplier_item_number: str | None
    quantity: Decimal
    unit: str | None
    unit_price: Decimal
    tax_rate: Decimal
    amount: Decimal  # netto oder brutto, je nach `prices_gross` des Belegs
    gtin: str | None = None  # seit 0.4
    item_id: uuid.UUID | None = None  # Artikel aus dem Modul Artikel (seit 0.4)
    no_item: bool = False  # ausdrücklich kein Artikel (seit 0.4)
    account: str | None = None  # Konto aus dem Modul Buchhaltung (seit 0.5)
    tax_case: str | None = None  # wer die Umsatzsteuer schuldet, siehe PurchaseVatEvent (0.97)
    case_rate: Decimal | None = None


@dataclass(frozen=True)
class InvoiceInfo:
    id: uuid.UUID
    number: str | None  # interne Belegnummer, None bei Entwürfen
    kind: str  # invoice | credit_note
    status: str  # draft | open | partial | paid | cancelled
    party_id: uuid.UUID | None
    supplier_name: str | None
    supplier_number: str | None
    invoice_date: date | None
    service_date: date | None
    due_date: date | None
    total_net: Decimal
    total_vat: Decimal
    total_gross: Decimal
    paid_amount: Decimal
    open_amount: Decimal
    iban: str | None
    payment_reference: str | None
    skonto_percent: Decimal | None
    skonto_until: date | None
    skonto_amount: Decimal | None
    booked_at: datetime | None
    taxes: tuple[tuple[Decimal, Decimal, Decimal], ...] = ()  # (Satz, Netto, Steuer)
    lines: tuple[InvoiceLineInfo, ...] = ()
    prices_gross: bool = False  # Positionen brutto (seit 0.6)
    # Kleinbeleg: schon bezahlt mit cash | card | paypal, None = normale Rechnung (seit 0.66)
    paid_with: str | None = None


@dataclass(frozen=True)
class PaymentInfo:
    id: uuid.UUID
    invoice_id: uuid.UUID
    invoice_number: str | None
    party_id: uuid.UUID | None
    paid_on: date
    amount: Decimal
    method: str  # transfer | cash | card | paypal | other | offset | skonto
    note: str | None
    source: str | None
    source_ref: str | None


@dataclass(frozen=True)
class CashPart:
    """Anteil einer Zahlung an einem Konto und Steuersatz (seit 0.6)."""

    account: str | None  # None: Position ohne Konto (oder Beleg ohne Positionen)
    tax_rate: Decimal
    net: Decimal
    vat: Decimal


@dataclass(frozen=True)
class CashPayment:
    """Zahlung, die Geld bewegt hat (seit 0.6, für die EÜR). Anders als sonst in dieser
    Schnittstelle mit Vorzeichen: Ausgabe positiv, Erstattung einer Gutschrift negativ. Die
    Teile sind anteilig nach Konto und Steuersatz der Positionen aufgeteilt und ergeben
    zusammen genau `amount`."""

    id: uuid.UUID
    invoice_id: uuid.UUID
    invoice_number: str | None
    invoice_kind: str
    invoice_date: date | None
    party_id: uuid.UUID | None
    supplier_name: str | None
    paid_on: date
    amount: Decimal
    method: str
    source: str | None
    source_ref: str | None
    parts: tuple[CashPart, ...]


@dataclass(frozen=True)
class DraftLine:
    name: str
    unit_price: Decimal
    tax_rate: Decimal
    quantity: Decimal = Decimal(1)
    unit: str | None = None
    supplier_item_number: str | None = None
    gtin: str | None = None  # EAN laut Beleg (seit 0.4), dient der Artikelzuordnung
    # Steuerschuld laut Beleg (seit 0.97), nur bei 0 %; gerechnet wird mit 19 %, wenn sie der
    # Betrieb schuldet
    tax_case: str | None = None


@dataclass(frozen=True)
class DraftTax:
    """Steuer laut Beleg für einen Satz."""

    tax_rate: Decimal
    vat: Decimal


@dataclass(frozen=True)
class SupplierData:
    """Lieferant laut Beleg, wie ihn z. B. der Rechnungsimport erkannt hat (seit 0.2)."""

    name: str
    street: str | None = None
    postal_code: str | None = None
    city: str | None = None
    country: str | None = None  # ISO 3166-1, z. B. DE
    vat_id: str | None = None
    tax_number: str | None = None
    iban: str | None = None
    bic: str | None = None
    email: str | None = None
    phone: str | None = None
    contact_name: str | None = None  # Ansprechpartner, z. B. aus XRechnung BT-41

    def as_dict(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v not in (None, "")}


class PaymentError(ValueError):
    """Zahlung nicht möglich; Text auf Deutsch für die Oberfläche."""


def _gtin(value: str | None) -> str | None:
    value = (value or "").replace(" ", "")
    return value if value.isdigit() and 8 <= len(value) <= 14 else None


def _info(inv: PurchaseInvoice, with_lines: bool = False) -> InvoiceInfo:
    return InvoiceInfo(
        id=inv.id,
        number=inv.number,
        kind=inv.kind,
        status=inv.status,
        party_id=inv.party_id,
        supplier_name=inv.supplier_name,
        supplier_number=inv.supplier_number,
        invoice_date=inv.invoice_date,
        service_date=inv.service_date,
        due_date=inv.due_date,
        total_net=inv.total_net,
        total_vat=inv.total_vat,
        total_gross=inv.total_gross,
        paid_amount=inv.paid_amount,
        open_amount=service.open_amount(inv),
        iban=inv.iban,
        payment_reference=inv.payment_reference,
        skonto_percent=inv.skonto_percent,
        skonto_until=service.skonto_until(inv),
        skonto_amount=service.skonto_amount(inv),
        booked_at=inv.booked_at,
        taxes=tuple((t.tax_rate, t.net, t.vat) for t in inv.taxes),
        lines=tuple(
            InvoiceLineInfo(
                ln.position,
                ln.name,
                ln.supplier_item_number,
                ln.quantity,
                ln.unit,
                ln.unit_price,
                ln.tax_rate,
                ln.amount,
                ln.gtin,
                ln.item_id,
                ln.no_item,
                ln.account,
                ln.tax_case,
                ln.case_rate,
            )
            for ln in (inv.lines if with_lines else ())
        ),
        paid_with=inv.paid_with,
        prices_gross=inv.prices_gross,
    )


def _payment_info(p: PurchasePayment, inv: PurchaseInvoice) -> PaymentInfo:
    return PaymentInfo(
        p.id,
        p.invoice_id,
        inv.number,
        inv.party_id,
        p.paid_on,
        p.amount,
        p.method,
        p.note,
        p.source,
        p.source_ref,
    )


async def get_invoice(session: AsyncSession, invoice_id: uuid.UUID) -> InvoiceInfo | None:
    inv = await session.get(PurchaseInvoice, invoice_id)
    return _info(inv, with_lines=True) if inv else None


async def document_text(
    session: AsyncSession, settings, invoice_id: uuid.UUID, *, max_pages: int = 5
) -> str:
    """Text der Belegdateien (PDF mit Textebene, E-Rechnung), um z. B. eine Bestellnummer zu
    suchen (seit 0.73). Nicht lesbare Dateien und Bilder fehlen einfach."""
    from .intake import extract

    rows = await session.scalars(
        select(PurchaseFile)
        .where(PurchaseFile.invoice_id == invoice_id)
        .order_by(PurchaseFile.created_at)
        .limit(5)
    )
    texts = []
    for row in rows.all():
        _meta, data = await core_api.read_file(session, settings, row.file_id)
        texts.append(await asyncio.to_thread(extract.plain_text, data, max_pages))
    return "\n".join(texts)


async def invoice_by_file(session: AsyncSession, sha256: str) -> InvoiceInfo | None:
    """Nicht stornierter Beleg, an dem eine Datei mit dieser Prüfsumme hängt (seit 0.3)."""
    inv = await session.scalar(
        select(PurchaseInvoice)
        .join(PurchaseFile, PurchaseFile.invoice_id == PurchaseInvoice.id)
        .where(PurchaseFile.sha256 == sha256.lower(), PurchaseInvoice.status != "cancelled")
        .order_by(PurchaseInvoice.created_at)
        .limit(1)
    )
    return _info(inv) if inv else None


async def find_invoices(
    session: AsyncSession,
    *,
    supplier_number: str,
    total_gross: Decimal | None = None,
    party_id: uuid.UUID | None = None,
    kind: str | None = None,
) -> list[InvoiceInfo]:
    """Nicht stornierte Belege mit dieser Rechnungsnummer des Lieferanten (seit 0.3), z. B. für
    die Dublettenprüfung beim Import. Die Nummer wird ohne Leerzeichen, Groß-/Kleinschreibung
    verglichen; `total_gross` und `party_id` grenzen weiter ein (Beleg ohne Lieferant zählt bei
    `party_id` mit)."""
    key = service._norm(supplier_number)
    if not key:
        return []
    stmt = select(PurchaseInvoice).where(
        PurchaseInvoice.status != "cancelled", PurchaseInvoice.supplier_number.is_not(None)
    )
    if total_gross is not None:
        stmt = stmt.where(PurchaseInvoice.total_gross == total_gross)
    if party_id is not None:
        stmt = stmt.where(
            (PurchaseInvoice.party_id == party_id) | PurchaseInvoice.party_id.is_(None)
        )
    if kind is not None:
        stmt = stmt.where(PurchaseInvoice.kind == kind)
    found = (await session.scalars(stmt.order_by(PurchaseInvoice.created_at))).all()
    return [_info(i) for i in found if service._norm(i.supplier_number) == key]


async def open_invoices(
    session: AsyncSession, party_id: uuid.UUID | None = None
) -> list[InvoiceInfo]:
    """Gebuchte, offene oder teilweise bezahlte Belege (Rechnungen und Gutschriften)."""
    stmt = select(PurchaseInvoice).where(PurchaseInvoice.status.in_(service.OPEN))
    if party_id is not None:
        stmt = stmt.where(PurchaseInvoice.party_id == party_id)
    rows = await session.scalars(stmt.order_by(PurchaseInvoice.due_date, PurchaseInvoice.number))
    return [_info(x) for x in rows]


async def booked_invoices(
    session: AsyncSession,
    party_id: uuid.UUID,
    *,
    with_lines: bool = False,
    limit: int = 50,
) -> list[InvoiceInfo]:
    """Gebuchte, nicht stornierte Rechnungen (keine Gutschriften) eines Lieferanten, neueste
    zuerst (seit 0.8), z. B. zum Verknüpfen mit einem Wareneingang im Lager."""
    stmt = select(PurchaseInvoice).where(
        PurchaseInvoice.party_id == party_id,
        PurchaseInvoice.kind == "invoice",
        PurchaseInvoice.status.not_in(("draft", "cancelled")),
    )
    rows = await session.scalars(
        stmt.order_by(PurchaseInvoice.invoice_date.desc(), PurchaseInvoice.number.desc()).limit(
            limit
        )
    )
    return [_info(x, with_lines=with_lines) for x in rows]


async def invoices_by_accounts(
    session: AsyncSession, accounts: set[str], *, limit: int = 200
) -> list[InvoiceInfo]:
    """Gebuchte, nicht stornierte Rechnungen mit Positionen auf einem dieser Konten, neueste
    zuerst (seit 0.64), z. B. Käufe für das Anlagenverzeichnis."""
    if not accounts:
        return []
    stmt = select(PurchaseInvoice).where(
        PurchaseInvoice.kind == "invoice",
        PurchaseInvoice.status.not_in(("draft", "cancelled")),
        PurchaseInvoice.lines.any(PurchaseLine.account.in_(accounts)),
    )
    rows = await session.scalars(
        stmt.order_by(PurchaseInvoice.invoice_date.desc(), PurchaseInvoice.number.desc()).limit(
            limit
        )
    )
    return [_info(x, with_lines=True) for x in rows]


async def record_payment(
    session: AsyncSession,
    invoice_id: uuid.UUID,
    *,
    paid_on: date,
    amount: Decimal,
    method: str = "transfer",
    note: str | None = None,
    source: str | None = None,
    source_ref: str | None = None,
    user_id: uuid.UUID | None = None,
) -> PaymentInfo:
    """Zahlung erfassen, z. B. aus dem Kontoauszug (`source="bank"`, `source_ref` = Buchung)."""
    inv = await session.get(PurchaseInvoice, invoice_id)
    if inv is None:
        raise PaymentError("Beleg nicht gefunden")
    try:
        p = await service.add_payment(
            session,
            inv,
            paid_on=paid_on,
            amount=amount,
            method=method,
            note=note,
            source=source,
            source_ref=source_ref,
            user_id=user_id,
        )
    except (service.Conflict, service.Invalid) as exc:
        raise PaymentError(str(exc)) from exc
    return _payment_info(p, inv)


async def delete_payment(session: AsyncSession, payment_id: uuid.UUID) -> None:
    """Zahlung entfernen (Verrechnungen paarweise); fehlt sie, passiert nichts."""
    payment = await session.get(PurchasePayment, payment_id)
    if payment is not None:
        await service.delete_payment(session, payment)


async def set_payment_source(
    session: AsyncSession, payment_id: uuid.UUID, source: str | None, source_ref: str | None
) -> None:
    """Herkunft einer von Hand erfassten Zahlung setzen oder lösen."""
    payment = await session.get(PurchasePayment, payment_id)
    if payment is None:
        raise PaymentError("Zahlung nicht gefunden")
    if (source is None) != (source_ref is None):
        raise PaymentError("Herkunft und Bezug gehören zusammen")
    if source is not None and payment.source not in (None, source):
        raise PaymentError("Die Zahlung stammt schon aus einem anderen Modul")
    payment.source = source
    payment.source_ref = source_ref


async def payments_by_ids(
    session: AsyncSession, payment_ids: Sequence[uuid.UUID]
) -> list[PaymentInfo]:
    if not payment_ids:
        return []
    rows = (
        await session.execute(
            select(PurchasePayment, PurchaseInvoice)
            .join(PurchaseInvoice, PurchaseInvoice.id == PurchasePayment.invoice_id)
            .where(PurchasePayment.id.in_(list(payment_ids)))
        )
    ).all()
    return [_payment_info(p, inv) for p, inv in rows]


async def find_payments(
    session: AsyncSession,
    *,
    amount: Decimal | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    without_source: bool = True,
) -> list[PaymentInfo]:
    """Von Hand erfasste Zahlungen (ohne Herkunft), z. B. um sie einem Kontoauszug zuzuordnen.
    Verrechnungen und Skonto-Abzüge sind kein Geldabfluss und fehlen."""
    stmt = (
        select(PurchasePayment, PurchaseInvoice)
        .join(PurchaseInvoice, PurchaseInvoice.id == PurchasePayment.invoice_id)
        .where(PurchasePayment.method.not_in(("offset", "skonto")))
    )
    if amount is not None:
        stmt = stmt.where(PurchasePayment.amount == amount)
    if date_from is not None:
        stmt = stmt.where(PurchasePayment.paid_on >= date_from)
    if date_to is not None:
        stmt = stmt.where(PurchasePayment.paid_on <= date_to)
    if without_source:
        stmt = stmt.where(PurchasePayment.source.is_(None))
    rows = (await session.execute(stmt.order_by(PurchasePayment.paid_on))).all()
    return [_payment_info(p, inv) for p, inv in rows]


async def create_draft(
    session: AsyncSession,
    settings,
    *,
    kind: str = "invoice",
    party_id: uuid.UUID | None = None,
    supplier_name: str | None = None,
    supplier_number: str | None = None,
    invoice_date: date | None = None,
    service_date: date | None = None,
    service_date_end: date | None = None,
    due_date: date | None = None,
    prices_gross: bool = False,
    iban: str | None = None,
    payment_reference: str | None = None,
    skonto_percent: Decimal | None = None,
    skonto_days: int | None = None,
    notes: str | None = None,
    lines: Sequence[DraftLine] = (),
    taxes: Sequence[DraftTax] = (),
    files: Sequence[tuple[str, bytes]] = (),
    user_id: uuid.UUID | None = None,
    source: str | None = None,
    source_ref: str | None = None,
    supplier: SupplierData | None = None,
) -> InvoiceInfo:
    """Entwurf anlegen, z. B. aus dem Rechnungsimport; die erste Datei wird das Original.

    source/source_ref (seit 0.2): Herkunft, z. B. ("rechnungsimport", Message-ID der Mail).
    Positionen ordnet 0.4 den Artikeln zu, wenn das Modul Artikel aktiv ist (Artikelnummer des
    Lieferanten, `DraftLine.gtin`, gelernte Bezeichnung).

    supplier (seit 0.2): Lieferant laut Beleg. Ohne `party_id` wird er im Stamm gesucht
    (USt-IdNr., Steuernummer, IBAN, genauer Name); bei genau einem Treffer ist er zugeordnet,
    sonst bietet die Oberfläche „Als Lieferant anlegen“ bzw. die Auswahl an.

    Wirft `ValueError` mit deutschem Text, wenn eine Datei nicht passt (Format, Größe, schon
    zu einem anderen Beleg gehörend).
    """
    if kind not in ("invoice", "credit_note"):
        raise ValueError("Art muss Rechnung oder Gutschrift sein")
    if (skonto_percent is None) != (skonto_days is None):
        raise ValueError("Skonto: Satz und Frist gehören zusammen")
    supplier_data = supplier.as_dict() if supplier else None
    if party_id is None and supplier_data:
        matches = await service.supplier_matches(session, supplier_data)
        if len(matches) == 1:
            party_id = matches[0].party.id
    inv = PurchaseInvoice(
        kind=kind,
        party_id=party_id,
        supplier_name=supplier_name or (supplier.name if supplier else None),
        source=source,
        source_ref=source_ref,
        supplier_data=supplier_data,
        supplier_number=supplier_number,
        invoice_date=invoice_date,
        service_date=service_date,
        service_date_end=service_date_end,
        due_date=due_date,
        prices_gross=prices_gross,
        iban=iban,
        payment_reference=payment_reference,
        skonto_percent=skonto_percent,
        skonto_days=skonto_days,
        notes=notes,
        created_by=user_id,
        lines=[],
        taxes=[],
        files=[],
    )
    service.apply_lines(
        inv,
        [
            service.LineData(
                ln.name,
                ln.quantity,
                ln.unit_price,
                ln.tax_rate,
                ln.unit,
                ln.supplier_item_number,
                _gtin(ln.gtin),
                tax_case=(case := ln.tax_case if ln.tax_rate == 0 else None),
                case_rate=taxcase.RATE if case in OWED_CASES else None,
            )
            for ln in lines
        ],
        {t.tax_rate.quantize(service.CENT): t.vat for t in taxes},
    )
    session.add(inv)
    await session.flush()
    await items.assign(session, inv)
    await accounts.assign(session, inv)
    for filename, data in files:
        try:
            await service.add_file(
                session, settings, inv, filename=filename, data=data, user_id=user_id
            )
        except (service.Conflict, service.Invalid) as exc:
            raise ValueError(str(exc)) from exc
    return _info(inv, with_lines=True)


CENT = Decimal("0.01")


def _parts(inv: PurchaseInvoice, amount: Decimal) -> tuple[CashPart, ...]:
    """Zahlung anteilig auf Konten und Sätze verteilen; Rundungsrest an den größten Teil."""
    shares = vat_shares(inv)
    total = sum((n + v for _, n, v in shares), Decimal(0))
    if not shares or total == 0:
        return (CashPart(None, Decimal(0), amount, Decimal("0.00")),)
    merged: dict[tuple[str | None, Decimal], list[Decimal]] = {}
    for (account, rate, *_), net, vat in shares:
        part = merged.setdefault((account, rate), [Decimal(0), Decimal(0)])
        part[0] += net * amount / total
        part[1] += vat * amount / total
    parts = [[k, n.quantize(CENT), v.quantize(CENT)] for k, (n, v) in merged.items()]
    rest = amount - sum((n + v for _, n, v in parts), Decimal(0))
    if rest:
        biggest = max(parts, key=lambda x: abs(x[1]))
        biggest[1] += rest
    return tuple(CashPart(k[0], k[1], n, v) for k, n, v in parts)


async def cash_payments(session: AsyncSession, date_from: date, date_to: date) -> list[CashPayment]:
    """Zahlungen mit Geldfluss im Zeitraum (Zahltag, beide Tage eingeschlossen), für die EÜR
    nach dem Zuflussprinzip. Skonto-Abzüge und Verrechnungen mit Gutschriften bewegen kein Geld
    und fehlen; ein Skonto mindert so die Ausgabe von selbst."""
    rows = await session.execute(
        select(PurchasePayment, PurchaseInvoice)
        .join(PurchaseInvoice, PurchaseInvoice.id == PurchasePayment.invoice_id)
        .where(
            PurchasePayment.paid_on.between(date_from, date_to),
            PurchasePayment.method.not_in(("offset", "skonto")),
        )
        .order_by(PurchasePayment.paid_on, PurchasePayment.id)
    )
    out = []
    for p, inv in rows.all():
        amount = -p.amount if inv.kind == "credit_note" else p.amount
        out.append(
            CashPayment(
                id=p.id,
                invoice_id=inv.id,
                invoice_number=inv.number,
                invoice_kind=inv.kind,
                invoice_date=inv.invoice_date,
                party_id=inv.party_id,
                supplier_name=inv.supplier_name,
                paid_on=p.paid_on,
                amount=amount,
                method=p.method,
                source=p.source,
                source_ref=p.source_ref,
                parts=_parts(inv, amount),
            )
        )
    return out


async def draft_count(session: AsyncSession, until: date) -> int:
    """Entwürfe (auch Kleinbelege) ohne Datum oder mit Datum bis `until` (seit 0.69)."""
    return await session.scalar(
        select(func.count())
        .select_from(PurchaseInvoice)
        .where(
            PurchaseInvoice.status == "draft",
            or_(PurchaseInvoice.invoice_date.is_(None), PurchaseInvoice.invoice_date <= until),
        )
    )


async def pending_import_count(session: AsyncSession) -> int:
    """Belege im Rechnungsimport, aus denen noch keine Eingangsrechnung wurde (seit 0.69)."""
    from .intake.models import PurchaseImport

    return await session.scalar(
        select(func.count())
        .select_from(PurchaseImport)
        .where(PurchaseImport.status.in_(("pending", "unrecognized", "error")))
    )


async def valid_invoices(session: AsyncSession, ids: Collection[uuid.UUID]) -> set[uuid.UUID]:
    """Welche dieser Belege es gibt und die nicht storniert sind, Entwürfe zählen mit; ohne
    Gutschriften (seit 0.75)."""
    rows = await session.scalars(
        select(PurchaseInvoice.id).where(
            PurchaseInvoice.id.in_(ids),
            PurchaseInvoice.status != "cancelled",
            PurchaseInvoice.kind == "invoice",
        )
    )
    return set(rows)


# ---------- Überweisungen über FinTS (seit 0.88) ----------


@dataclass(frozen=True)
class TransferOrder:
    """Vorbereitete Überweisung an einen Lieferanten."""

    id: uuid.UUID
    party_id: uuid.UUID | None
    recipient: str
    iban: str
    amount: Decimal
    reference: str
    state: str | None  # pending (bei der Bank oder unklar) | accepted | None


async def transfer_info(session: AsyncSession, transfer_id: uuid.UUID) -> TransferOrder | None:
    t = await session.get(PurchaseTransfer, transfer_id)
    return _order(t) if t else None


async def transfer_order(session: AsyncSession, transfer_id: uuid.UUID) -> TransferOrder:
    """Überweisung zum Senden: sperrt Vermerk und Belege bis zum Ende der Transaktion und prüft,
    ob alles noch stimmt. `LookupError`, wenn es sie nicht gibt, sonst `TransferError`."""
    (order,) = await transfer_orders(session, [transfer_id])
    return order


async def transfer_batch(session: AsyncSession, batch_id: uuid.UUID) -> list[TransferOrder]:
    """Überweisungen eines Sammelauftrags (seit 0.95), leer, wenn es ihn nicht gibt."""
    return [_order(t) for t in await transfers.batch_transfers(session, batch_id)]


async def transfer_orders(
    session: AsyncSession, transfer_ids: list[uuid.UUID]
) -> list[TransferOrder]:
    """Wie `transfer_order` für mehrere Überweisungen (seit 0.95): alle oder keine."""
    return [_order(t) for t in await transfers.orders_for_sending(session, transfer_ids)]


def _order(t: PurchaseTransfer) -> TransferOrder:
    return TransferOrder(
        t.id, t.party_id, t.recipient, t.iban, t.amount, t.reference, t.order_state
    )


async def set_transfer_state(
    session: AsyncSession, transfer_id: uuid.UUID, state: str | None
) -> None:
    """Stand beim Senden vermerken: `pending`, `accepted` oder None (nicht ausgeführt)."""
    t = await session.get(PurchaseTransfer, transfer_id, with_for_update=True)
    if t is not None:
        t.order_state = state


async def transfer_xml(
    session: AsyncSession, transfer_id: uuid.UUID, *, debtor_iban: str
) -> Callable[[str, str], bytes]:
    """Auftrag über eine Überweisung, siehe `transfers_xml`."""
    return await transfers_xml(session, [transfer_id], debtor_iban=debtor_iban)


async def transfers_xml(
    session: AsyncSession, transfer_ids: list[uuid.UUID], *, debtor_iban: str
) -> Callable[[str, str], bytes]:
    """Auftrag für FinTS als pain.001: Funktion mit Format und BIC des eigenen Kontos. Als
    Ausführungsdatum steht 1999-01-01, das heißt laut DK „sofort“. Die Ende-zu-Ende-Referenz ist
    die Kennung der Überweisung (`id.hex`)."""
    rows = [await session.get(PurchaseTransfer, i) for i in transfer_ids]
    if not rows or None in rows:
        raise LookupError("Überweisung nicht gefunden")
    company = await core_api.company(session)
    name = (company.bank_holder or company.name) if company else ""
    if not name:
        raise TransferError("Der eigene Name fehlt (System → Firmendaten)")
    for t in rows:
        session.expunge(t)  # der Auftrag entsteht später in einem anderen Thread
    msg_id = sepa.new_msg_id()

    def build(version: str, bic: str) -> bytes:
        return sepa.pain001(
            rows,
            msg_id=msg_id,
            execution_date=date(1999, 1, 1),
            debtor_name=name,
            debtor_iban=debtor_iban,
            debtor_bic=bic or None,
            version=version,
        )

    return build
