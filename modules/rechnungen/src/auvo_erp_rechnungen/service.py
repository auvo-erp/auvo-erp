"""Geschäftslogik für Rechnungen: Positionen, Summen, Abzüge, Festschreiben, Storno, Zahlungen.

Festschreiben (GoBD): Nummer aus dem Nummernkreis, PDF einmal erzeugen und mit SHA-256
aufbewahren, danach ändern sich nur Zahlungsstand, Versand, Storno und Notizen (Trigger in der
Datenbank). Scheitert etwas, rollt der Aufrufer zurück; die Nummer wird dann wieder frei.
"""

import hashlib
import uuid
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from auvo_erp import core_api
from auvo_erp_artikel import public as artikel
from auvo_erp_auftraege import public as auftraege
from sqlalchemy import Integer, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from . import partial, proofs
from .hooks import CheckResult
from .models import Deduction, Dunning, DunningItem, Invoice, InvoiceFile, InvoiceLine, Payment
from .schemas import (
    CreditRef,
    DeductionOut,
    DunningRef,
    InvoiceOut,
    LineIn,
    PaymentOut,
    VatOut,
)

KIND = "rechnungen.rechnung"
NUMBER_RANGE = "rechnungen.rechnung"
ENTITY = "rechnungen.invoice"
DEFAULT_TAX = Decimal(19)
PRICED = ("item", "free")
TITLES = {
    "invoice": "Rechnung",
    "advance": "Abschlagsrechnung",
    "final": "Schlussrechnung",
    "cancellation": "Stornorechnung",
    # nicht „Gutschrift“: das ist umsatzsteuerlich die Abrechnung durch den Kunden
    # (§ 14 Abs. 2 Satz 2 UStG)
    "credit_note": "Rechnungskorrektur",
}
FILENAMES = dict(TITLES)


def title(inv: Invoice) -> str:
    """Bezeichnung des Belegs; eine Teilrechnung ist eine Rechnung über einen Teil des Auftrags."""
    return "Teilrechnung" if inv.partial else TITLES[inv.kind]


# Arten, die sich korrigieren lassen (Rechnungskorrektur mit Bezug)
CORRECTABLE = ("invoice", "advance", "final")
OPEN = ("open", "partial")
METHODS = {
    "transfer": "Überweisung",
    "cash": "Bar",
    "card": "Karte",
    "paypal": "PayPal",
    "other": "Sonstige",
    "offset": "Verrechnung",
    "skonto": "Skonto",
    "bad_debt": "Forderungsausfall",
    "write_off": "Ausgebucht",
}
# Arten mit Skonto (nicht Storno und Rechnungskorrektur)
SKONTO_KINDS = ("invoice", "advance", "final")


class Conflict(Exception):
    """Geht im aktuellen Zustand nicht (HTTP 409)."""


class Invalid(Exception):
    """Inhaltlich unvollständig oder falsch (HTTP 422)."""


def now() -> datetime:
    return datetime.now(UTC)


def today() -> date:
    return datetime.now().date()


def money(value: Decimal) -> str:
    """1.234,56 € bzw. −1.234,56 €."""
    text = core_api.format_money(abs(value))
    return f"−{text} €" if value < 0 else f"{text} €"


async def is_small_business(session: AsyncSession) -> bool:
    company = await core_api.company(session)
    return bool(company and company.small_business)


async def check_party(
    session: AsyncSession, party_id: uuid.UUID, contact_id: uuid.UUID | None
) -> core_api.PartyInfo:
    party = await core_api.get_party(session, party_id)
    if party is None:
        core_api.raise_errors([(("body", "party_id"), "Kunde nicht gefunden")])
    assert party is not None
    if contact_id is not None and all(c.id != contact_id for c in party.contacts):
        core_api.raise_errors(
            [(("body", "contact_id"), "Ansprechpartner gehört nicht zu diesem Kunden")]
        )
    return party


def check_dates(inv: Invoice) -> None:
    errors = skonto_errors(inv)
    if inv.service_date_end is not None and inv.service_date_end < inv.service_date:
        errors.append((("body", "service_date_end"), "Ende liegt vor dem Beginn der Leistung"))
    if inv.due_date < inv.invoice_date:
        errors.append((("body", "due_date"), "Fälligkeit liegt vor dem Rechnungsdatum"))
    core_api.raise_errors(errors)


def due_date(invoice_date: date, days: int) -> date:
    return invoice_date + timedelta(days=days)


# ---------- Skonto ----------


async def default_skonto(
    session: AsyncSession, settings, party: core_api.PartyInfo
) -> tuple[Decimal, int] | None:
    """Skonto des Kunden, sonst der Standard aus den Moduleinstellungen, sonst keiner."""
    if party.skonto_percent is not None and party.skonto_days is not None:
        return party.skonto_percent, party.skonto_days
    from .settings import RechnungenEinstellungen

    s = await core_api.module_settings(session, settings, RechnungenEinstellungen)
    if s.skonto_percent is not None and s.skonto_days is not None:
        return s.skonto_percent, s.skonto_days
    return None


def apply_skonto(inv: Invoice, skonto: tuple[Decimal, int] | None) -> None:
    """Vorgabe übernehmen, wenn sie zur Rechnung passt (Art, Frist kürzer als Zahlungsziel)."""
    if skonto is None or inv.kind not in SKONTO_KINDS or skonto[1] >= inv.payment_terms_days:
        inv.skonto_percent, inv.skonto_days = None, None
    else:
        inv.skonto_percent, inv.skonto_days = skonto


def skonto_errors(inv: Invoice) -> list[tuple[tuple, str]]:
    percent, days = inv.skonto_percent, inv.skonto_days
    if percent is None and days is None:
        return []
    if percent is None:
        return [(("body", "skonto_percent"), "Skontosatz fehlt (oder Frist leeren)")]
    if days is None:
        return [(("body", "skonto_days"), "Skontofrist fehlt (oder Satz leeren)")]
    if inv.kind not in SKONTO_KINDS:
        return [(("body", "skonto_percent"), "Kein Skonto bei Storno und Rechnungskorrektur")]
    if days >= inv.payment_terms_days:
        return [
            (
                ("body", "skonto_days"),
                "Skontofrist muss kürzer sein als das Zahlungsziel "
                f"({inv.payment_terms_days} Tage)",
            )
        ]
    return []


def skonto_amount(inv: Invoice) -> Decimal | None:
    """Skontobetrag vom zu zahlenden Betrag (nach Abschlägen), kaufmännisch gerundet."""
    if inv.skonto_percent is None or inv.amount_due <= 0:
        return None
    return (inv.amount_due * inv.skonto_percent / 100).quantize(Decimal("0.01"), ROUND_HALF_UP)


def skonto_until(inv: Invoice) -> date | None:
    if inv.skonto_days is None:
        return None
    return inv.invoice_date + timedelta(days=inv.skonto_days)


# ---------- Positionen ----------


async def build_lines(session: AsyncSession, data: list[LineIn]) -> list[InvoiceLine]:
    """Eingaben prüfen und als Positionen anlegen; Artikelangaben werden kopiert, Preise ohne
    eigene Angabe kommen aus dem Artikel (Staffel über alle Varianten eines Grundartikels)."""
    errors: list[tuple[tuple, str]] = []
    lines: list[InvoiceLine] = []
    auto: list[tuple[InvoiceLine, uuid.UUID]] = []
    for i, d in enumerate(data):
        loc = ("body", "lines", i)
        line = InvoiceLine(
            position=i + 1,
            kind=d.kind,
            name=d.name,
            description=d.description,
            quantity=Decimal(0),
            unit=None,
            unit_price_gross=Decimal(0),
            price_manual=True,
            discount_percent=Decimal(0),
            tax_rate=DEFAULT_TAX,
            is_service=False,
        )
        if d.kind in PRICED:
            line.quantity = d.quantity
            line.discount_percent = d.discount_percent
            line.unit = d.unit
            line.tax_rate = Decimal(d.tax_rate) if d.tax_rate is not None else DEFAULT_TAX
            line.is_service = bool(d.is_service)
        if d.kind == "item":
            info = await artikel.get_item(session, d.item_id) if d.item_id else None
            if info is None:
                errors.append(((*loc, "item_id"), "Artikel nicht gefunden"))
                continue
            line.item_id, line.item_number = info.id, info.number
            line.name = d.name or info.display_name
            line.description = d.description  # Artikelbeschreibung nicht auf Belege
            line.unit = d.unit or info.unit
            line.tax_rate = Decimal(d.tax_rate) if d.tax_rate is not None else info.tax_rate
            line.is_service = info.kind == "service" if d.is_service is None else d.is_service
            if d.unit_price_gross is None:
                line.price_manual = False
                auto.append((line, info.id))
            else:
                line.unit_price_gross = d.unit_price_gross
        elif d.kind == "free":
            if not d.name:
                errors.append(((*loc, "name"), "Bezeichnung fehlt"))
            line.unit = d.unit or "C62"
            line.unit_price_gross = d.unit_price_gross or Decimal(0)
        elif d.kind in ("text", "heading") and not (d.name or d.description):
            errors.append(((*loc, "name"), "Text fehlt"))
        if d.kind != "item" and d.item_id is not None:
            errors.append(((*loc, "item_id"), "Nur bei Artikelpositionen"))
        lines.append(line)
    core_api.raise_errors(errors)
    if auto:
        prices = await artikel.line_prices(session, [(i, ln.quantity) for ln, i in auto])
        for (line, _), price in zip(auto, prices, strict=True):
            line.unit_price_gross = price
    return lines


def totals_of(inv: Invoice) -> core_api.Totals:
    """Summen nach den Regeln des Kerns (mit dem gespeicherten Kleinunternehmer-Stand)."""
    return core_api.compute_totals(
        inv.lines,
        inv.discount_percent,
        small_business=inv.small_business,
        tax_case=inv.tax_case,
    )


async def recalc(
    session: AsyncSession, inv: Invoice, small_business: bool | None = None
) -> core_api.Totals:
    """Summen neu berechnen (nur Entwürfe)."""
    if small_business is None:
        # Korrektur einer Rechnung ohne Umsatzsteuer: rechnet wie sie, auch nach einem Wechsel
        # in die Kleinunternehmerregelung
        follows = inv.cancels_id is not None and inv.tax_case is not None
        small_business = not follows and await is_small_business(session)
    inv.small_business = small_business
    if small_business:  # § 19 UStG gilt für alle Belege
        inv.tax_case = None
    if inv.tax_case != "exempt":
        inv.tax_reason = None
    totals = totals_of(inv)
    for line, total in zip(inv.lines, totals.line_totals, strict=True):
        line.total_gross = total
    inv.total_gross = totals.total_gross
    inv.total_net = totals.total_net
    inv.total_vat = totals.total_vat
    inv.deducted_gross = sum((d.gross for d in inv.deductions), Decimal(0))
    inv.amount_due = inv.total_gross - inv.deducted_gross
    return totals


# ---------- Abschläge in der Schlussrechnung ----------


async def deducted_in(
    session: AsyncSession, advance_id: uuid.UUID, exclude: uuid.UUID | None = None
) -> Invoice | None:
    """Schlussrechnung (auch Entwurf, nicht storniert), die den Abschlag schon abzieht."""
    stmt = (
        select(Invoice)
        .join(Deduction, Deduction.invoice_id == Invoice.id)
        .where(
            Deduction.advance_id == advance_id,
            Invoice.kind == "final",
            Invoice.status != "cancelled",
        )
    )
    if exclude is not None:
        stmt = stmt.where(Invoice.id != exclude)
    return await session.scalar(stmt.limit(1))


async def advance_problem(
    session: AsyncSession, inv: Invoice, advance: Invoice | None
) -> str | None:
    if advance is None or advance.kind != "advance" or advance.finalized_at is None:
        return "Abschlagsrechnung nicht gefunden oder nicht festgeschrieben"
    if advance.status == "cancelled":
        return f"Abschlagsrechnung {advance.number} ist storniert"
    if advance.party_id != inv.party_id:
        return f"Abschlagsrechnung {advance.number} gehört zu einem anderen Kunden"
    if advance.tax_case != inv.tax_case:
        return (
            f"Abschlagsrechnung {advance.number} behandelt die Umsatzsteuer anders als diese "
            "Rechnung; beide brauchen dieselbe Berechnung"
        )
    other = await deducted_in(session, advance.id, exclude=inv.id)
    if other is not None:
        return (
            f"Abschlagsrechnung {advance.number} ist schon in der Schlussrechnung "
            f"{other.number or '(Entwurf)'} abgezogen"
        )
    return None


async def build_deductions(
    session: AsyncSession, inv: Invoice, advance_ids: list[uuid.UUID]
) -> list[Deduction]:
    if advance_ids and inv.kind != "final":
        core_api.raise_errors([(("body", "advance_ids"), "Abschläge nur in Schlussrechnungen")])
    errors: list[tuple[tuple, str]] = []
    result = []
    for i, advance_id in enumerate(dict.fromkeys(advance_ids)):
        advance = await session.get(Invoice, advance_id)
        problem = await advance_problem(session, inv, advance)
        if problem:
            errors.append((("body", "advance_ids", i), problem))
            continue
        assert advance is not None and advance.number is not None
        result.append(
            Deduction(
                advance_id=advance.id,
                position=len(result) + 1,
                advance_number=advance.number,
                advance_date=advance.invoice_date,
                gross=advance.total_gross,
                net=advance.total_net,
                vat=advance.total_vat,
            )
        )
    core_api.raise_errors(errors)
    return result


async def open_advances(session: AsyncSession, party_id: uuid.UUID) -> list[Invoice]:
    """Festgeschriebene, nicht stornierte Abschläge eines Kunden, die noch keine
    Schlussrechnung abzieht."""
    taken = (
        select(Deduction.advance_id)
        .join(Invoice, Invoice.id == Deduction.invoice_id)
        .where(Invoice.kind == "final", Invoice.status != "cancelled")
    )
    stmt = (
        select(Invoice)
        .where(
            Invoice.party_id == party_id,
            Invoice.kind == "advance",
            Invoice.finalized_at.is_not(None),
            Invoice.status != "cancelled",
            Invoice.id.not_in(taken),
        )
        .order_by(Invoice.invoice_date, Invoice.number)
    )
    return list(await session.scalars(stmt))


# ---------- Beleg ----------


def service_period(inv: Invoice) -> str:
    start = core_api.format_date(inv.service_date)
    if inv.service_date_end and inv.service_date_end != inv.service_date:
        return f"{start} – {core_api.format_date(inv.service_date_end)}"
    return start


def deductions_text(inv: Invoice) -> str:
    if not inv.deductions:
        return ""
    rows = [
        f"abzüglich Abschlagsrechnung {d.advance_number} vom "
        f"{core_api.format_date(d.advance_date)}: {money(d.gross)}"
        + (
            ""
            if inv.small_business or inv.tax_case
            else f" (netto {money(d.net)}, USt {money(d.vat)})"
        )
        for d in inv.deductions
    ]
    rows.append(f"Noch zu zahlen: {money(inv.amount_due)}")
    return "\n".join(rows)


# Hinweis für Verbraucher, sonst gilt § 286 Abs. 3 BGB ihnen gegenüber nicht
CONSUMER_HINT = (
    " Zahlen Sie nicht innerhalb von 30 Tagen nach Fälligkeit und Zugang dieser Rechnung, "
    "kommen Sie auch ohne Mahnung in Verzug (§ 286 Abs. 3 BGB)."
)


def offset_amount(credit: Invoice, original: Invoice | None) -> Decimal:
    """Betrag, mit dem eine Rechnungskorrektur die offene Rechnung beim Festschreiben mindert."""
    if original is None or original.status not in OPEN:
        return Decimal(0)
    open_ = original.amount_due - original.paid_amount
    return max(Decimal(0), min(open_, -credit.amount_due))


def payment_text(inv: Invoice, number: str, cancels: Invoice | None, consumer: bool = False) -> str:
    text = _payment_text(inv, number, cancels)
    if consumer and inv.kind not in ("cancellation", "credit_note") and inv.amount_due > 0:
        text += CONSUMER_HINT
    return text


def _credit_text(inv: Invoice, cancels: Invoice | None) -> str:
    amount = -inv.amount_due
    if cancels is None:
        return f"Den Betrag von {money(amount)} erstatten wir Ihnen."
    ref = f"Rechnung {cancels.number} vom {core_api.format_date(cancels.invoice_date)}"
    text = f"Diese Rechnungskorrektur bezieht sich auf die {ref}."
    off = offset_amount(inv, cancels)
    if off > 0:
        text += f" {money(off)} verrechnen wir mit dem offenen Betrag dieser Rechnung."
    if amount - off > 0:
        text += f" Den Betrag von {money(amount - off)} erstatten wir Ihnen."
    return text


def _payment_text(inv: Invoice, number: str, cancels: Invoice | None) -> str:
    if inv.kind == "credit_note":
        return _credit_text(inv, cancels)
    if inv.kind == "cancellation":
        if cancels is None:
            return "Diese Rechnung storniert eine frühere Rechnung."
        return (
            f"Diese Stornorechnung hebt die Rechnung {cancels.number} vom "
            f"{core_api.format_date(cancels.invoice_date)} vollständig auf."
        )
    if inv.amount_due == 0:
        return "Der Betrag ist durch die Abschlagszahlungen bereits beglichen."
    if inv.amount_due < 0:
        return f"Den Überschuss von {money(-inv.amount_due)} erstatten wir Ihnen."
    if inv.payment_terms_days == 0:
        return (
            f"Bitte zahlen Sie den Betrag von {money(inv.amount_due)} sofort ohne Abzug unter "
            f"Angabe der Rechnungsnummer {number}."
        )
    skonto = skonto_amount(inv)
    if skonto is not None:
        return (
            f"Bitte überweisen Sie den Betrag von {money(inv.amount_due)} bis zum "
            f"{core_api.format_date(inv.due_date)} unter Angabe der Rechnungsnummer {number}. "
            f"Bei Zahlung bis zum {core_api.format_date(skonto_until(inv))} gewähren wir "
            f"{core_api.format_number(inv.skonto_percent)} % Skonto ({money(skonto)}), "
            f"Sie überweisen dann {money(inv.amount_due - skonto)}."
        )
    return (
        f"Bitte überweisen Sie den Betrag von {money(inv.amount_due)} ohne Abzug bis zum "
        f"{core_api.format_date(inv.due_date)} unter Angabe der Rechnungsnummer {number}."
    )


def skonto_values(inv: Invoice) -> dict[str, str]:
    """Platzhalter für eigene Vorlagen; leer ohne Skonto."""
    amount = skonto_amount(inv)
    if amount is None:
        return {f"object_skonto_{k}": "" for k in ("percent", "date", "amount", "total")}
    return {
        "object_skonto_percent": core_api.format_number(inv.skonto_percent),
        "object_skonto_date": core_api.format_date(skonto_until(inv)),
        "object_skonto_amount": core_api.format_money(amount),
        "object_skonto_total": core_api.format_money(inv.amount_due - amount),
    }


def document_values(
    inv: Invoice, number: str | None, cancels: Invoice | None = None, consumer: bool = False
) -> tuple[dict, dict]:
    """Platzhalter und Zeilen für die Vorlage (Dolibarr-Namen, siehe template)."""
    values, rows = core_api.line_values(
        inv.lines,
        inv.discount_percent,
        small_business=inv.small_business,
        tax_case=inv.tax_case,
    )
    ref = number or "Entwurf"
    values |= {
        "object_title": title(inv),
        "object_ref": ref,
        "object_date": core_api.format_date(inv.invoice_date),
        "object_date_service": service_period(inv),
        "object_date_lim_reglement": core_api.format_date(inv.due_date),
        "object_ref_customer": inv.customer_reference or "",
        "object_order_ref": inv.order_number or "",
        "object_cancels_ref": (
            f"{cancels.number} vom {core_api.format_date(cancels.invoice_date)}"
            if cancels is not None
            else ""
        ),
        "object_subject": inv.subject or "",
        "object_text_intro": inv.intro or "",
        "object_text_closing": inv.closing or "",
        "object_deductions": deductions_text(inv),
        "object_amount_due": core_api.format_money(inv.amount_due),
        "object_payment_term": payment_text(inv, ref, cancels, consumer),
        **skonto_values(inv),
        "object_payment_mode": "Überweisung",
    }
    return values, rows


async def tax_note(session: AsyncSession, inv: Invoice, party: core_api.PartyInfo | None) -> dict:
    """Hinweis zur Umsatzsteuer für den Beleg (seit 0.96), im Platzhalter für Kleinunternehmer,
    damit ihn auch eigene Vorlagen zeigen. Leer mit Umsatzsteuer."""
    if not inv.tax_case:
        return {}
    company = await core_api.company(session)
    note = core_api.tax_case_note(
        inv.tax_case,
        inv.lines,
        inv.tax_reason,
        party.vat_id if party else None,
        company.vat_id if company else None,
    )
    return {"mycompany_vat_note": note}


async def render_pdf(
    session: AsyncSession,
    settings,
    inv: Invoice,
    user_id: uuid.UUID | None,
    number: str | None = None,
) -> bytes:
    cancels = await session.get(Invoice, inv.cancels_id) if inv.cancels_id else None
    party = await core_api.get_party(session, inv.party_id)
    consumer = party is not None and party.kind == "person"
    values, rows = document_values(inv, number, cancels, consumer)
    values |= await tax_note(session, inv, party)
    payment = None
    if inv.kind not in ("cancellation", "credit_note") and inv.amount_due > 0:
        payment = (inv.amount_due, number or "Entwurf")
    return await core_api.render_document(
        session,
        settings,
        kind=KIND,
        values=values,
        rows=rows,
        party_id=inv.party_id,
        contact_id=inv.contact_id,
        user_id=user_id,
        payment=payment,
    )


# ---------- Festschreiben ----------


def payment_status(inv: Invoice) -> str:
    """offen, teilweise bezahlt oder bezahlt; negative Beträge (Erstattung) spiegelbildlich."""
    if inv.amount_due == 0:
        return "paid"
    sign = 1 if inv.amount_due > 0 else -1
    paid, due = inv.paid_amount * sign, inv.amount_due * sign
    if paid <= 0:
        return "open"
    return "partial" if paid < due else "paid"


async def last_invoice_date(session: AsyncSession) -> date | None:
    """Datum der jüngsten festgeschriebenen Rechnung (ohne Altbelege)."""
    return await session.scalar(
        select(func.max(Invoice.invoice_date)).where(
            Invoice.finalized_at.is_not(None), Invoice.legacy.is_(False)
        )
    )


async def _seal(session: AsyncSession, settings, inv: Invoice, user_id: uuid.UUID | None) -> None:
    """Nummer vergeben, PDF erzeugen und aufbewahren, festschreiben. Positionen und Abzüge
    müssen vorher gespeichert sein (der Trigger sperrt sie danach).

    Haken anderer Module (seit 0.8, z. B. E-Rechnung) prüfen vor der Nummer und dürfen danach
    das PDF ersetzen und Dateien anfügen; Fehler werfen `Invalid`."""
    from .hooks import SealRefused, active_hooks
    from .public import invoice_info  # public nutzt service

    await session.flush()
    hooks = await active_hooks(session)
    if hooks:
        info = invoice_info(inv)
        for _mid, hook in hooks:
            result = await hook.check(session, settings, info, full=False)
            if result.errors:
                raise Invalid(" · ".join(result.errors))
    number = await core_api.issue_number(session, NUMBER_RANGE)
    pdf = await render_pdf(session, settings, inv, user_id, number)
    files: list[InvoiceFile] = []
    if hooks:
        info = replace(invoice_info(inv), number=number)
        for mid, hook in hooks:
            try:
                outcome = await hook.seal(session, settings, info, pdf)
            except SealRefused as exc:
                raise Invalid(str(exc)) from exc
            pdf = outcome.pdf or pdf
            for f in outcome.files:
                stored_file = await core_api.save_file(
                    session,
                    settings,
                    filename=f.filename,
                    data=f.data,
                    content_type=f.content_type,
                    created_by=user_id,
                )
                files.append(
                    InvoiceFile(
                        invoice_id=inv.id,
                        file_id=stored_file.id,
                        source=mid,
                        role=f.role,
                        label=f.label,
                        filename=f.filename,
                        sha256=hashlib.sha256(f.data).hexdigest(),
                        send=f.send,
                    )
                )
    stored = await core_api.save_file(
        session,
        settings,
        filename=f"{title(inv)}_{number}.pdf",
        data=pdf,
        content_type="application/pdf",
        created_by=user_id,
    )
    inv.number = number
    inv.finalized_at = now()
    inv.pdf_file_id = stored.id
    inv.pdf_sha256 = hashlib.sha256(pdf).hexdigest()
    inv.status = "cancelled" if inv.kind == "cancellation" else payment_status(inv)
    session.add_all(files)


async def check_einvoice(session: AsyncSession, settings, inv: Invoice) -> list[CheckResult]:
    """Entwurf gründlich prüfen lassen (z. B. „E-Rechnung prüfen“); ändert nichts."""
    from .hooks import active_hooks
    from .public import invoice_info  # public nutzt service

    info = invoice_info(inv)
    return [
        await hook.check(session, settings, info, full=True)
        for _mid, hook in await active_hooks(session)
    ]


async def check_tax_case(session: AsyncSession, inv: Invoice) -> None:
    """Pflichtangaben für Rechnungen ohne Umsatzsteuer (seit 0.96); fehlende werfen Invalid."""
    if inv.cancels_id is not None:  # Storno und Korrektur folgen ihrer Rechnung
        original = await session.get(Invoice, inv.cancels_id)
        if original is not None and original.tax_case != inv.tax_case:
            raise Invalid(
                f"Rechnung {original.number} behandelt die Umsatzsteuer anders als diese "
                "Korrektur; beide brauchen dieselbe Berechnung"
            )
        return
    if inv.small_business:
        return
    party = await core_api.get_party(session, inv.party_id)
    company = await core_api.company(session)
    own = company.vat_id if company else None
    if errors := core_api.tax_case_errors(inv.tax_case, inv.lines, inv.tax_reason, party, own):
        raise Invalid("Umsatzsteuer: " + " · ".join(errors))
    if (
        inv.tax_case is None
        and core_api.party_country(party) != "DE"
        and any(ln.kind in PRICED and ln.tax_rate == 0 and ln.total_gross for ln in inv.lines)
    ):
        raise Invalid(
            "Kunde im Ausland und Position mit 0 %: bitte unter „Umsatzsteuer“ den Grund wählen "
            "(EU, Drittland oder steuerfrei), sonst fehlt der Pflichttext auf der Rechnung"
        )


async def _vat_id(session: AsyncSession, inv: Invoice) -> str | None:
    """USt-IdNr. des Kunden; eine Korrektur behält die ihrer Rechnung."""
    if inv.cancels_id is not None:
        original = await session.get(Invoice, inv.cancels_id)
        if original is not None and original.vat_id:
            return original.vat_id
    party = await core_api.get_party(session, inv.party_id)
    return party.vat_id if party else None


async def finalize(
    session: AsyncSession, settings, inv: Invoice, user_id: uuid.UUID | None
) -> None:
    """Entwurf festschreiben. Fehler: Conflict, Invalid, core_api.DocumentError/PdfError."""
    if inv.status != "draft":
        raise Conflict("Rechnung ist schon festgeschrieben")
    if not any(line.kind in PRICED for line in inv.lines):
        raise Invalid("Rechnung ohne Positionen")
    for d in inv.deductions:
        problem = await advance_problem(session, inv, await session.get(Invoice, d.advance_id))
        if problem:
            raise Invalid(problem)
    await recalc(session, inv)
    await check_tax_case(session, inv)
    original = None
    if inv.kind == "credit_note":
        if inv.total_gross >= 0:
            raise Invalid("Rechnungskorrektur muss einen negativen Betrag haben")
        if inv.cancels_id is not None:
            original = await session.get(Invoice, inv.cancels_id)
            await check_correctable(session, original, -inv.total_gross, exclude=inv.id)
    elif inv.total_gross <= 0:
        raise Invalid("Rechnungsbetrag muss größer als 0 sein (sonst Rechnungskorrektur)")
    last = await last_invoice_date(session)
    if last is not None and inv.invoice_date < last:
        raise Invalid(
            f"Rechnungsdatum liegt vor der letzten festgeschriebenen Rechnung "
            f"({core_api.format_date(last)}); Nummern und Daten müssen aufsteigen"
        )
    check_dates(inv)
    if inv.tax_case in ("eu", "reverse"):
        inv.vat_id = await _vat_id(session, inv)
    if inv.partial:
        await partial.check(session, inv)
    await _seal(session, settings, inv, user_id)
    if original is not None:
        await offset(session, inv, original, offset_amount(inv, original), user_id)
    if inv.order_id is not None and inv.kind in ("invoice", "final"):
        try:
            if inv.partial:
                await partial.sync_order(session, inv.order_id)
            else:
                await auftraege.set_invoiced(session, inv.order_id, True)
        except (LookupError, ValueError) as exc:
            raise Conflict(f"Auftrag {inv.order_number}: {exc}") from exc
    core_api.record_event(
        session,
        action="rechnungen.invoice.finalized",
        summary=f"{title(inv)} {inv.number} festgeschrieben ({money(inv.total_gross)})",
        entity_type=ENTITY,
        entity_id=inv.id,
    )


async def cancel(session: AsyncSession, settings, inv: Invoice, user_id: uuid.UUID) -> Invoice:
    """Storno-Beleg: spiegelt Positionen und Abzüge mit negativen Mengen bzw. Beträgen, eigene
    Nummer, verweist auf das Original. Das Original wird „storniert“, ein Auftrag wieder offen."""
    if inv.status == "draft":
        raise Conflict("Entwürfe löschen statt stornieren")
    if inv.kind == "cancellation":
        raise Conflict("Ein Storno lässt sich nicht stornieren")
    if inv.status == "cancelled":
        raise Conflict("Rechnung ist schon storniert")
    if inv.paid_amount != 0:
        raise Conflict("Rechnung hat Zahlungen; diese erst entfernen bzw. neu zuordnen")
    if inv.kind == "advance":
        final = await deducted_in(session, inv.id)
        if final is not None:
            raise Conflict(
                f"Abschlag ist in der Schlussrechnung {final.number or '(Entwurf)'} abgezogen; "
                "erst diese stornieren bzw. löschen"
            )
    storno = Invoice(
        id=uuid.uuid4(),
        kind="cancellation",
        status="draft",
        party_id=inv.party_id,
        contact_id=inv.contact_id,
        invoice_date=today(),
        service_date=inv.service_date,
        service_date_end=inv.service_date_end,
        payment_terms_days=0,
        due_date=today(),
        customer_reference=inv.customer_reference,
        subject=f"Storno zu {title(inv)} {inv.number}",
        discount_percent=inv.discount_percent,
        tax_case=inv.tax_case,
        tax_reason=inv.tax_reason,
        vat_id=inv.vat_id,
        custom=dict(inv.custom),
        order_id=inv.order_id,
        order_number=inv.order_number,
        cancels_id=inv.id,
        created_by=user_id,
    )
    storno.lines = [
        InvoiceLine(
            position=ln.position,
            kind=ln.kind,
            item_id=ln.item_id,
            item_number=ln.item_number,
            name=ln.name,
            description=ln.description,
            quantity=-ln.quantity,
            unit=ln.unit,
            unit_price_gross=ln.unit_price_gross,
            price_manual=True,
            discount_percent=ln.discount_percent,
            tax_rate=ln.tax_rate,
            is_service=ln.is_service,
        )
        for ln in inv.lines
    ]
    storno.deductions = [
        Deduction(
            advance_id=d.advance_id,
            position=d.position,
            advance_number=d.advance_number,
            advance_date=d.advance_date,
            gross=-d.gross,
            net=-d.net,
            vat=-d.vat,
        )
        for d in inv.deductions
    ]
    await recalc(session, storno, small_business=inv.small_business)
    session.add(storno)
    await _seal(session, settings, storno, user_id)
    inv.status = "cancelled"
    inv.cancelled_at = now()
    if inv.order_id is not None and inv.kind in ("invoice", "final"):
        try:
            if inv.partial:
                await partial.sync_order(session, inv.order_id)
            else:
                await auftraege.set_invoiced(session, inv.order_id, False)
        except (LookupError, ValueError):
            pass  # Auftrag inzwischen nicht mehr abrechenbar: nichts zurückzusetzen
    core_api.record_event(
        session,
        action="rechnungen.invoice.cancelled",
        summary=f"{title(inv)} {inv.number} storniert durch {storno.number}",
        entity_type=ENTITY,
        entity_id=inv.id,
    )
    return storno


# ---------- Rechnungskorrektur ----------


async def credited_total(
    session: AsyncSession, original_id: uuid.UUID, exclude: uuid.UUID | None = None
) -> Decimal:
    """Summe der festgeschriebenen, nicht stornierten Korrekturen zu einer Rechnung (positiv)."""
    stmt = select(func.coalesce(func.sum(-Invoice.total_gross), 0)).where(
        Invoice.cancels_id == original_id,
        Invoice.kind == "credit_note",
        Invoice.finalized_at.is_not(None),
        Invoice.status != "cancelled",
    )
    if exclude is not None:
        stmt = stmt.where(Invoice.id != exclude)
    return Decimal(await session.scalar(stmt))


async def check_correctable(
    session: AsyncSession, original: Invoice | None, amount: Decimal, exclude=None
) -> None:
    """Rechnung lässt sich um `amount` (brutto, positiv) korrigieren, sonst Invalid."""
    if original is None:
        raise Invalid("Korrigierte Rechnung nicht gefunden")
    if original.finalized_at is None or original.kind not in CORRECTABLE:
        raise Invalid(f"{title(original)} lässt sich nicht korrigieren")
    if original.status == "cancelled":
        raise Invalid(f"Rechnung {original.number} ist storniert")
    left = original.total_gross - await credited_total(session, original.id, exclude)
    if amount > left:
        raise Invalid(
            f"Korrektur ({money(amount)}) ist höher als der noch nicht korrigierte Betrag "
            f"der Rechnung {original.number} ({money(left)})"
        )


async def credit_note(session: AsyncSession, inv: Invoice, user_id: uuid.UUID) -> Invoice:
    """Entwurf einer Rechnungskorrektur: alle Positionen mit negativer Menge zum Bearbeiten
    (Positionen streichen, Mengen oder Preise anpassen)."""
    if inv.finalized_at is None:
        raise Conflict("Entwürfe direkt bearbeiten statt korrigieren")
    try:
        await check_correctable(session, inv, Decimal("0.01"))
    except Invalid as exc:
        raise Conflict(str(exc)) from exc
    draft = Invoice(
        id=uuid.uuid4(),
        kind="credit_note",
        status="draft",
        party_id=inv.party_id,
        contact_id=inv.contact_id,
        invoice_date=today(),
        service_date=inv.service_date,
        service_date_end=inv.service_date_end,
        payment_terms_days=0,
        due_date=today(),
        customer_reference=inv.customer_reference,
        subject=f"Rechnungskorrektur zu {title(inv)} {inv.number}",
        discount_percent=inv.discount_percent,
        tax_case=inv.tax_case,
        tax_reason=inv.tax_reason,
        custom=dict(inv.custom),
        order_id=inv.order_id,
        order_number=inv.order_number,
        cancels_id=inv.id,
        created_by=user_id,
    )
    draft.lines = [
        InvoiceLine(
            position=ln.position,
            kind=ln.kind,
            item_id=ln.item_id,
            item_number=ln.item_number,
            name=ln.name,
            description=ln.description,
            quantity=-ln.quantity if ln.kind in PRICED else ln.quantity,
            unit=ln.unit,
            unit_price_gross=ln.unit_price_gross,
            price_manual=True,
            discount_percent=ln.discount_percent,
            tax_rate=ln.tax_rate,
            is_service=ln.is_service,
        )
        for ln in inv.lines
    ]
    draft.deductions = []
    await recalc(session, draft, small_business=inv.small_business)
    session.add(draft)
    await session.flush()
    return draft


async def offset(
    session: AsyncSession,
    credit: Invoice,
    original: Invoice,
    amount: Decimal,
    user_id: uuid.UUID | None,
    on: date | None = None,
) -> None:
    """Rechnungskorrektur mit der Rechnung verrechnen: zwei Gegenbuchungen (Zahlungsart
    „Verrechnung“), damit beide Belege ihren offenen Betrag richtig zeigen."""
    if amount <= 0:
        return
    on = on or credit.invoice_date
    session.add_all(
        [
            Payment(
                invoice_id=original.id,
                related_invoice_id=credit.id,
                paid_on=on,
                amount=amount,
                method="offset",
                note=f"verrechnet mit {title(credit)} {credit.number}",
                created_by=user_id,
            ),
            Payment(
                invoice_id=credit.id,
                related_invoice_id=original.id,
                paid_on=on,
                amount=-amount,
                method="offset",
                note=f"verrechnet mit {title(original)} {original.number}",
                created_by=user_id,
            ),
        ]
    )
    await update_paid(session, original)
    await update_paid(session, credit)


async def counterpart(session: AsyncSession, payment: Payment) -> Payment | None:
    """Gegenbuchung einer Verrechnung."""
    if payment.related_invoice_id is None:
        return None
    return await session.scalar(
        select(Payment)
        .where(
            Payment.invoice_id == payment.related_invoice_id,
            Payment.related_invoice_id == payment.invoice_id,
            Payment.amount == -payment.amount,
            Payment.method == "offset",
        )
        .limit(1)
    )


# ---------- Zahlungen ----------


async def update_paid(session: AsyncSession, inv: Invoice) -> None:
    await session.flush()
    paid = await session.scalar(
        select(func.coalesce(func.sum(Payment.amount), 0)).where(Payment.invoice_id == inv.id)
    )
    inv.paid_amount = Decimal(paid)
    inv.status = payment_status(inv)


async def write_off(
    session: AsyncSession,
    inv: Invoice,
    reason: str,
    booked_on: date,
    note: str | None,
    user_id: uuid.UUID | None,
    source: tuple[str, str] | None = None,
) -> Payment:
    """Offenen Rest ausbuchen; Rückgabe: die Ausbuchung. Invalid ohne Rest."""
    rest = inv.amount_due - inv.paid_amount
    if inv.amount_due == 0 or rest == 0 or (rest > 0) != (inv.amount_due > 0):
        raise Invalid("Kein offener Rest zum Ausbuchen")
    if booked_on < inv.invoice_date:
        raise Invalid("Datum liegt vor dem Rechnungsdatum")
    payment = Payment(
        invoice_id=inv.id,
        paid_on=booked_on,
        amount=rest,
        method=reason,
        note=note,
        created_by=user_id,
        source=source[0] if source else None,
        source_ref=source[1] if source else None,
    )
    session.add(payment)
    await update_paid(session, inv)
    core_api.record_event(
        session,
        action="rechnungen.invoice.written_off",
        summary=f"{title(inv)} {inv.number}: {money(rest)} ausgebucht ({METHODS[reason]})",
        entity_type=ENTITY,
        entity_id=inv.id,
    )
    return payment


async def add_payment(
    session: AsyncSession,
    inv: Invoice,
    *,
    paid_on: date,
    amount: Decimal,
    method: str = "transfer",
    note: str | None = None,
    write_off_rest: str | None = None,
    user_id: uuid.UUID | None = None,
    source: str | None = None,
    source_ref: str | None = None,
) -> list[Payment]:
    """Zahlung eintragen, auf Wunsch den verbleibenden Rest ausbuchen (z. B. Skonto).
    Conflict bei Entwurf oder Storno, Invalid bei Betrag 0. Rückgabe: angelegte Zeilen."""
    if inv.status == "draft":
        raise Conflict("Zahlungen erst nach dem Festschreiben")
    if inv.status == "cancelled":
        raise Conflict("Stornierte Rechnungen nehmen keine Zahlungen an")
    if amount == 0:
        raise Invalid("Betrag darf nicht 0 sein")
    payment = Payment(
        invoice_id=inv.id,
        paid_on=paid_on,
        amount=amount,
        method=method,
        note=note,
        created_by=user_id,
        source=source,
        source_ref=source_ref,
    )
    session.add(payment)
    await update_paid(session, inv)
    created = [payment]
    if write_off_rest is not None and inv.status == "partial":
        origin = (source, source_ref) if source and source_ref else None
        created.append(
            await write_off(session, inv, write_off_rest, paid_on, None, user_id, origin)
        )
    return created


async def delete_payment(session: AsyncSession, payment: Payment) -> None:
    """Zahlung entfernen (bleibt im Protokoll); bei einer Verrechnung auch die Gegenbuchung."""
    inv = await session.get(Invoice, payment.invoice_id)
    other = await counterpart(session, payment)
    await session.delete(payment)
    if other is not None:
        await session.delete(other)
        related = await session.get(Invoice, other.invoice_id)
        if related is not None:
            await update_paid(session, related)
    if inv is not None:
        await update_paid(session, inv)


def is_overdue(inv: Invoice) -> bool:
    return inv.status in OPEN and inv.due_date < today()


# ---------- Ausgabe ----------


async def invoice_out(session: AsyncSession, inv: Invoice) -> InvoiceOut:
    out = InvoiceOut.model_validate(inv)
    totals = totals_of(inv)
    out.lines_gross, out.discount_amount = totals.lines_gross, totals.discount_amount
    out.vat_groups = [
        VatOut(rate=g.rate, net=g.net, vat=g.vat, gross=g.gross) for g in totals.vat_groups
    ]
    out.deductions = [DeductionOut.model_validate(d) for d in inv.deductions]
    out.payments = [PaymentOut.model_validate(p) for p in inv.payments]
    out.overdue = is_overdue(inv)
    out.proof_needed = proofs.needed(inv)
    out.skonto_amount, out.skonto_until = skonto_amount(inv), skonto_until(inv)
    party = await core_api.get_party(session, inv.party_id)
    out.party_name = party.display_name if party else ""
    if inv.cancels_id is not None:
        original = await session.get(Invoice, inv.cancels_id)
        out.cancels_number = original.number if original else None
    storno = await session.scalar(
        select(Invoice).where(Invoice.cancels_id == inv.id, Invoice.kind == "cancellation")
    )
    if storno is not None:
        out.cancelled_by_id, out.cancelled_by_number = storno.id, storno.number
    credits = await session.scalars(
        select(Invoice)
        .where(Invoice.cancels_id == inv.id, Invoice.kind == "credit_note")
        .order_by(Invoice.invoice_date, Invoice.created_at)
    )
    out.credit_notes = [CreditRef.model_validate(c, from_attributes=True) for c in credits]
    dunnings = await session.scalars(
        select(Dunning)
        .join(DunningItem, DunningItem.dunning_id == Dunning.id)
        .where(DunningItem.invoice_id == inv.id)
        .order_by(Dunning.dunning_date, Dunning.created_at)
    )
    out.dunnings = [DunningRef.model_validate(d, from_attributes=True) for d in dunnings]
    return out


async def _revenue(session: AsyncSession, group, *conditions) -> dict:
    """Umsatz netto gruppiert (seit 0.10 gemeinsam für Kundenakte und Dashboard):
    festgeschriebene Belege aller Arten, Stornos und Rechnungskorrekturen sind negativ; in
    Schlussrechnungen abgezogene Abschläge werden herausgerechnet, weil die
    Abschlagsrechnungen selbst schon zählen."""
    base = (Invoice.status != "draft", *conditions)
    totals = dict(
        (
            await session.execute(
                select(group, func.sum(Invoice.total_net)).where(*base).group_by(group)
            )
        ).all()
    )
    deducted = dict(
        (
            await session.execute(
                select(group, func.sum(Deduction.net))
                .join(Invoice, Invoice.id == Deduction.invoice_id)
                .where(*base)
                .group_by(group)
            )
        ).all()
    )
    return {
        k: Decimal(totals.get(k) or 0) - Decimal(deducted.get(k) or 0)
        for k in totals.keys() | deducted.keys()
    }


async def party_revenue(
    session: AsyncSession, party_id: uuid.UUID, years: list[int]
) -> dict[int, Decimal]:
    """Umsatz netto je Rechnungsjahr eines Kunden (seit 0.6)."""
    year = func.extract("year", Invoice.invoice_date).cast(Integer)
    found = await _revenue(session, year, Invoice.party_id == party_id, year.in_(years))
    return {y: found.get(y, Decimal(0)) for y in years}


async def monthly_revenue(
    session: AsyncSession, start: date, end: date
) -> dict[tuple[int, int], Decimal]:
    """Umsatz netto je Monat (Jahr, Monat) nach Rechnungsdatum von `start` bis `end`
    (seit 0.10, Dashboard); Monate ohne Belege fehlen."""
    month = func.date_trunc("month", Invoice.invoice_date)
    found = await _revenue(
        session, month, Invoice.invoice_date >= start, Invoice.invoice_date <= end
    )
    return {(m.year, m.month): v for m, v in found.items()}


Period = Literal["month", "quarter", "year", "12m"]


def period_range(period: str, on: date) -> tuple[date, date]:
    """Zeitraum bis einschließlich `on`: laufender Monat, Quartal, Jahr oder die letzten
    12 Monate (dieser Monat und die 11 davor)."""
    if period == "month":
        return on.replace(day=1), on
    if period == "quarter":
        return date(on.year, (on.month - 1) // 3 * 3 + 1, 1), on
    if period == "year":
        return date(on.year, 1, 1), on
    return months_ago(on.replace(day=1), 11), on


def months_between(start: date, end: date) -> list[tuple[int, int]]:
    """Alle Monate (Jahr, Monat) von `start` bis `end`."""
    first, last = start.year * 12 + start.month - 1, end.year * 12 + end.month - 1
    return [(n // 12, n % 12 + 1) for n in range(first, last + 1)]


# ---------- Zahlungsverhalten (seit 0.7) ----------

PAYMENT_BEHAVIOUR_MONTHS = 24


def months_ago(day: date, months: int) -> date:
    """Gleicher Tag `months` Monate früher (am Monatsende der letzte Tag des Zielmonats)."""
    total = day.year * 12 + day.month - 1 - months
    year, month = divmod(total, 12)
    month += 1
    last = (date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)).day
    return date(year, month, min(day.day, last))


# Geldeingänge: bestimmen das Zahlungsdatum (nicht Verrechnung, Abzüge oder Ausbuchungen)
MONEY_METHODS = ("transfer", "cash", "card", "paypal", "other")


@dataclass(frozen=True)
class PaymentBehaviour:
    count: int = 0
    days_median: int | None = None
    on_time_percent: int | None = None
    # Rechnung mit der längsten Zahlungsdauer: (ID, Nummer, Tage)
    slowest: tuple[uuid.UUID, str | None, int] | None = None


async def party_payment_behaviour(
    session: AsyncSession, party_id: uuid.UUID, since: date
) -> PaymentBehaviour:
    """Vollständig bezahlte Rechnungen ab `since` (Rechnungsdatum): Anzahl, Median der Tage vom
    Rechnungsdatum bis zum letzten Geldeingang, Anteil pünktlich (letzter Geldeingang bis zur
    Fälligkeit) in Prozent, langsamste Rechnung.

    Zahlungsdatum ist der letzte positive Geldeingang (Überweisung, bar, Karte, PayPal,
    Sonstiges); Verrechnungen, Abzüge (negative Zeilen, z. B. aus Dolibarr) und Ausbuchungen
    verschieben es nicht. Skonto zählt so als pünktlich; Belege mit Forderungsausfall oder
    sonstiger Ausbuchung, Stornos und Rechnungskorrekturen zählen nicht."""
    paid_on = (
        select(func.max(Payment.paid_on))
        .where(
            Payment.invoice_id == Invoice.id,
            Payment.method.in_(MONEY_METHODS),
            Payment.amount > 0,
        )
        .correlate(Invoice)
        .scalar_subquery()
    )
    written_off = (
        select(Payment.id)
        .where(Payment.invoice_id == Invoice.id, Payment.method.in_(("bad_debt", "write_off")))
        .exists()
    )
    rows = (
        await session.execute(
            select(Invoice.id, Invoice.number, Invoice.invoice_date, Invoice.due_date, paid_on)
            .where(
                Invoice.party_id == party_id,
                Invoice.kind.in_(("invoice", "advance", "final")),
                Invoice.status == "paid",
                Invoice.amount_due > 0,
                Invoice.invoice_date >= since,
                ~written_off,
            )
            .order_by(Invoice.invoice_date, Invoice.id)
        )
    ).all()
    # ohne Geldeingang (nur verrechnet) sagt die Rechnung nichts über das Zahlungsverhalten
    entries = [
        (inv_id, number, max(0, (paid - issued).days), paid <= due)
        for inv_id, number, issued, due, paid in rows
        if paid is not None
    ]
    if not entries:
        return PaymentBehaviour()
    days = sorted(d for _, _, d, _ in entries)
    mid = len(days) // 2
    median = Decimal(days[mid]) if len(days) % 2 else Decimal(days[mid - 1] + days[mid]) / 2
    on_time = sum(1 for *_, ok in entries if ok)
    slow = max(entries, key=lambda e: e[2])
    return PaymentBehaviour(
        count=len(entries),
        days_median=int(median.quantize(Decimal(1), ROUND_HALF_UP)),
        on_time_percent=int(
            (Decimal(on_time * 100) / len(entries)).quantize(Decimal(1), ROUND_HALF_UP)
        ),
        slowest=(slow[0], slow[1], slow[2]),
    )


async def last_dunning(session: AsyncSession, party_id: uuid.UUID) -> Dunning | None:
    """Letzte ausgestellte Mahnung des Kunden."""
    return await session.scalar(
        select(Dunning)
        .where(Dunning.party_id == party_id, Dunning.status == "issued")
        .order_by(Dunning.dunning_date.desc(), Dunning.level.desc())
        .limit(1)
    )
