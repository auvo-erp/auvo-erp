"""Mahnwesen: Stufen, Basiszinssatz, Mahnlauf, Verzugszinsen, Ausstellen und Storno von Mahnungen.

Rechtsgrundlagen (geprüft 5.12.2026, Quellen im README unter „Rechtsgrundlagen“):
- Verzug durch Mahnung (§ 286 Abs. 1 BGB): Zinsen laufen ab dem Tag nach dem Datum der ersten
  ausgestellten Mahnung zu einer Rechnung, bis zum Datum der aktuellen Mahnung (beide Tage
  eingeschlossen), auf den offenen Betrag, taggenau mit 365 Tagen je Jahr.
- Zinssatz (§ 288 Abs. 1 und 2 BGB): Basiszinssatz + 5 Prozentpunkte bei Privatpersonen
  (Verbraucher), + 9 bei Firmen und Einzelunternehmern. Der Basiszinssatz (§ 247 BGB) ändert
  sich zum 1.1. und 1.7.; je Zeitraum gilt der dann gültige Satz.
- Pauschale 40 € (§ 288 Abs. 5 BGB) nur, wenn der Kunde kein Verbraucher ist, je Rechnung
  einmal, nur in Stufen mit `flat_fee`.
Gebühren, Zinsen und Pauschale stehen nur auf der Mahnung (keine eigene Forderung).
"""

import hashlib
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from auvo_erp import core_api
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from . import service
from .models import BaseRate, Dunning, DunningItem, DunningLevel, Invoice
from .service import Conflict, Invalid, money

KIND = "rechnungen.mahnung"
NUMBER_RANGE = "rechnungen.mahnung"
ENTITY = "rechnungen.dunning"
FLAT_FEE = Decimal(40)
CENT = Decimal("0.01")
# eigenes Feld des Kunden (Ja/Nein), das ihn vom Mahnlauf ausnimmt
PARTY_BLOCK_FIELD = "mahnsperre"
DUNNABLE = ("invoice", "advance", "final")

DEFAULT_LEVELS = (
    {
        "level": 1,
        "name": "Zahlungserinnerung",
        "days": 7,
        "deadline_days": 7,
        "interest": False,
        "intro": "sicher haben Sie es nur übersehen: Für die folgenden Rechnungen konnten wir "
        "noch keinen Zahlungseingang feststellen.",
        "closing": "Sollten Sie die Zahlung bereits veranlasst haben, betrachten Sie dieses "
        "Schreiben bitte als gegenstandslos.",
    },
    {
        "level": 2,
        "name": "1. Mahnung",
        "days": 14,
        "deadline_days": 10,
        "interest": True,
        "intro": "leider konnten wir trotz unserer Zahlungserinnerung für die folgenden "
        "Rechnungen noch keinen Zahlungseingang feststellen.",
        "closing": "Sollten Sie die Zahlung bereits veranlasst haben, betrachten Sie dieses "
        "Schreiben bitte als gegenstandslos.",
    },
    {
        "level": 3,
        "name": "Letzte Mahnung",
        "days": 14,
        "deadline_days": 7,
        "interest": True,
        "intro": "trotz unserer Mahnung sind die folgenden Rechnungen weiterhin offen.",
        "closing": "Geht der Betrag nicht fristgerecht ein, werden wir ohne weitere Ankündigung "
        "das gerichtliche Mahnverfahren einleiten.",
    },
)
# Basiszinssatz laut Deutscher Bundesbank (Bekanntgabe zum 1. Juli 2026)
DEFAULT_RATES = ((date(2026, 1, 1), Decimal("1.27")), (date(2026, 7, 1), Decimal("1.52")))


# ---------- Stufen und Basiszinssatz ----------


async def levels(session: AsyncSession) -> list[DunningLevel]:
    """Mahnstufen des Mandanten; beim ersten Aufruf die Standardstufen anlegen."""
    found = list(await session.scalars(select(DunningLevel).order_by(DunningLevel.level)))
    if found:
        return found
    for data in DEFAULT_LEVELS:
        session.add(DunningLevel(fee=Decimal(0), flat_fee=False, **data))
    await session.flush()
    return list(await session.scalars(select(DunningLevel).order_by(DunningLevel.level)))


async def base_rates(session: AsyncSession) -> list[BaseRate]:
    """Basiszinssätze, älteste zuerst; beim ersten Aufruf die bekannten Werte anlegen."""
    found = list(await session.scalars(select(BaseRate).order_by(BaseRate.valid_from)))
    if found:
        return found
    for valid_from, rate in DEFAULT_RATES:
        session.add(BaseRate(valid_from=valid_from, rate=rate))
    await session.flush()
    return list(await session.scalars(select(BaseRate).order_by(BaseRate.valid_from)))


def points(consumer: bool) -> Decimal:
    """Aufschlag auf den Basiszinssatz (§ 288 Abs. 1 bzw. 2 BGB)."""
    return Decimal(5) if consumer else Decimal(9)


def rate_on(rates: Sequence[tuple[date, Decimal]], day: date) -> Decimal:
    current = None
    for valid_from, rate in rates:
        if valid_from <= day:
            current = rate
    if current is None:
        raise Invalid(f"Basiszinssatz für {core_api.format_date(day)} fehlt (Mahnstufen)")
    return current


def interest(
    amount: Decimal,
    start: date,
    end: date,
    rates: Sequence[tuple[date, Decimal]],
    consumer: bool,
) -> tuple[int, Decimal]:
    """Verzugszinsen vom ersten bis zum letzten Tag (eingeschlossen), je Zeitraum mit dem dann
    gültigen Basiszinssatz, 365 Tage je Jahr. Liefert (Tage, Zinsen auf Cent gerundet)."""
    if amount <= 0 or start > end:
        return 0, Decimal(0)
    days = (end - start).days + 1
    bounds = sorted(d for d, _ in rates if start < d <= end)
    total = Decimal(0)
    cursor = start
    for stop in [*bounds, end + timedelta(days=1)]:
        span = (stop - cursor).days
        if span > 0:
            yearly = rate_on(rates, cursor) + points(consumer)
            total += amount * yearly / 100 * span / 365
        cursor = stop
    return days, max(total, Decimal(0)).quantize(CENT, ROUND_HALF_UP)


# ---------- Mahnlauf ----------


def open_amount(inv: Invoice) -> Decimal:
    return inv.amount_due - inv.paid_amount


def party_blocked(party: core_api.PartyInfo | None) -> bool:
    return bool(party and party.custom.get(PARTY_BLOCK_FIELD))


def is_consumer(party: core_api.PartyInfo | None) -> bool:
    return party is not None and party.kind == "person"


def due_for(inv: Invoice, level: DunningLevel) -> date:
    """Ab wann die Rechnung für diese Stufe fällig ist."""
    ref = (
        inv.due_date if inv.dunning_level == 0 or inv.last_dunned_at is None else inv.last_dunned_at
    )
    return ref + timedelta(days=level.days)


async def _in_drafts(session: AsyncSession, exclude: uuid.UUID | None = None) -> set[uuid.UUID]:
    stmt = (
        select(DunningItem.invoice_id)
        .join(Dunning, Dunning.id == DunningItem.dunning_id)
        .where(Dunning.status == "draft")
    )
    if exclude is not None:
        stmt = stmt.where(Dunning.id != exclude)
    return set(await session.scalars(stmt))


def problem(inv: Invoice, level: int, blocked: bool) -> str | None:
    """Warum die Rechnung (nicht mehr) auf diese Stufe gemahnt werden kann."""
    if inv.finalized_at is None or inv.kind not in DUNNABLE:
        return f"Rechnung {inv.number or '(Entwurf)'} lässt sich nicht mahnen"
    if inv.status not in service.OPEN or open_amount(inv) <= 0:
        return f"Rechnung {inv.number} ist nicht mehr offen"
    if inv.dunning_block:
        return f"Rechnung {inv.number} hat eine Mahnsperre ({inv.dunning_block})"
    if blocked:
        return f"Kunde der Rechnung {inv.number} hat eine Mahnsperre"
    if inv.dunning_level != level - 1:
        return f"Rechnung {inv.number} steht auf Mahnstufe {inv.dunning_level}"
    return None


@dataclass
class Candidate:
    invoice: Invoice
    level: DunningLevel
    due: date


async def candidates(session: AsyncSession, on: date) -> list[Candidate]:
    """Offene Rechnungen, die am Tag `on` für ihre nächste Stufe fällig sind (ohne Sperren und
    ohne Rechnungen in Entwürfen)."""
    by_level = {lv.level: lv for lv in await levels(session)}
    drafts = await _in_drafts(session)
    invoices = await session.scalars(
        select(Invoice)
        .where(
            Invoice.finalized_at.is_not(None),
            Invoice.status.in_(service.OPEN),
            Invoice.kind.in_(DUNNABLE),
            Invoice.dunning_block.is_(None),
        )
        .order_by(Invoice.due_date, Invoice.number)
    )
    parties: dict[uuid.UUID, core_api.PartyInfo | None] = {}
    result = []
    for inv in invoices:
        level = by_level.get(inv.dunning_level + 1)
        if level is None or inv.id in drafts or open_amount(inv) <= 0:
            continue
        due = due_for(inv, level)
        if on < due:
            continue
        if inv.party_id not in parties:
            parties[inv.party_id] = await core_api.get_party(session, inv.party_id)
        if party_blocked(parties[inv.party_id]):
            continue
        result.append(Candidate(inv, level, due))
    return result


# ---------- Mahnung aufbauen ----------


async def _first_dunned(session: AsyncSession, invoice_id: uuid.UUID) -> date | None:
    """Datum der ersten ausgestellten (nicht stornierten) Mahnung zu einer Rechnung."""
    return await session.scalar(
        select(Dunning.dunning_date)
        .join(DunningItem, DunningItem.dunning_id == Dunning.id)
        .where(DunningItem.invoice_id == invoice_id, Dunning.status == "issued")
        .order_by(Dunning.dunning_date)
        .limit(1)
    )


async def _flat_fee_charged(session: AsyncSession, invoice_id: uuid.UUID) -> bool:
    found = await session.scalar(
        select(DunningItem.id)
        .join(Dunning, Dunning.id == DunningItem.dunning_id)
        .where(
            DunningItem.invoice_id == invoice_id,
            Dunning.status == "issued",
            DunningItem.flat_fee > 0,
        )
        .limit(1)
    )
    return found is not None


async def build_items(
    session: AsyncSession,
    invoices: Iterable[Invoice],
    level: DunningLevel,
    on: date,
    consumer: bool,
) -> list[DunningItem]:
    rates = [(r.valid_from, r.rate) for r in await base_rates(session)]
    items = []
    for inv in invoices:
        amount = open_amount(inv)
        start = None
        days, charged = 0, Decimal(0)
        if level.interest:
            first = await _first_dunned(session, inv.id)
            if first is not None:
                start = first + timedelta(days=1)
                days, charged = interest(amount, start, on, rates, consumer)
        fee = Decimal(0)
        if level.flat_fee and not consumer and not await _flat_fee_charged(session, inv.id):
            fee = FLAT_FEE
        assert inv.number is not None
        items.append(
            DunningItem(
                invoice_id=inv.id,
                position=len(items) + 1,
                invoice_number=inv.number,
                invoice_date=inv.invoice_date,
                due_date=inv.due_date,
                amount_due=inv.amount_due,
                paid_amount=inv.paid_amount,
                open_amount=amount,
                interest_from=start if days else None,
                interest_days=days,
                interest=charged,
                flat_fee=fee,
            )
        )
    return items


def totals(d: Dunning) -> None:
    d.open_total = sum((i.open_amount for i in d.items), Decimal(0))
    d.interest_total = sum((i.interest for i in d.items), Decimal(0))
    d.flat_fee_total = sum((i.flat_fee for i in d.items), Decimal(0))
    d.total = d.open_total + d.interest_total + d.flat_fee_total + d.fee


async def new_dunning(
    session: AsyncSession,
    party_id: uuid.UUID,
    level: DunningLevel,
    invoices: Sequence[Invoice],
    on: date,
    user_id: uuid.UUID | None,
) -> Dunning:
    """Mahnung (Entwurf, noch nicht in der Session) an einen Kunden für eine Stufe."""
    party = await core_api.get_party(session, party_id)
    consumer = is_consumer(party)
    primary = next((c.id for c in party.contacts if c.is_primary), None) if party else None
    d = Dunning(
        id=uuid.uuid4(),
        status="draft",
        party_id=party_id,
        contact_id=primary,
        level=level.level,
        level_name=level.name,
        dunning_date=on,
        deadline=on + timedelta(days=level.deadline_days),
        intro=level.intro,
        closing=level.closing,
        fee=level.fee,
        consumer=consumer,
        created_by=user_id,
    )
    d.items = await build_items(session, invoices, level, on, consumer)
    totals(d)
    return d


async def refresh(session: AsyncSession, d: Dunning, invoice_ids: Sequence[uuid.UUID]) -> None:
    """Positionen eines Entwurfs neu aufbauen (aktuelle Beträge und Zinsen); prüft jede
    Rechnung. Fehler: Invalid."""
    by_level = {lv.level: lv for lv in await levels(session)}
    level = by_level.get(d.level)
    if level is None:
        raise Invalid(f"Mahnstufe {d.level} gibt es nicht mehr")
    party = await core_api.get_party(session, d.party_id)
    drafts = await _in_drafts(session, exclude=d.id)
    invoices = []
    for invoice_id in dict.fromkeys(invoice_ids):
        inv = await session.get(Invoice, invoice_id)
        if inv is None or inv.party_id != d.party_id:
            raise Invalid("Rechnung gehört nicht zu diesem Kunden")
        if reason := problem(inv, d.level, party_blocked(party)):
            raise Invalid(reason)
        if inv.id in drafts:
            raise Invalid(f"Rechnung {inv.number} steht schon in einem anderen Mahnentwurf")
        invoices.append(inv)
    if not invoices:
        raise Invalid("Mahnung ohne Rechnungen")
    d.consumer = is_consumer(party)
    items = await build_items(session, invoices, level, d.dunning_date, d.consumer)
    # alte Positionen erst löschen, sonst kollidiert das Einfügen mit (Mahnung, Rechnung)
    d.items.clear()
    await session.flush()
    d.items = items
    totals(d)


# ---------- Beleg ----------


def interest_note(d: Dunning, rates: Sequence[tuple[date, Decimal]]) -> str:
    if d.interest_total <= 0:
        return ""
    paragraph = "1" if d.consumer else "2"
    pts = core_api.format_number(points(d.consumer))
    base = core_api.format_number(rate_on(rates, d.dunning_date))
    return (
        f"Verzugszinsen: {pts} Prozentpunkte über dem Basiszinssatz (§ 288 Abs. {paragraph} BGB) "
        f"ab dem Tag nach unserer ersten Mahnung; der Basiszinssatz beträgt derzeit {base} %."
    )


def document_values(
    d: Dunning, number: str | None, rates: Sequence[tuple[date, Decimal]]
) -> tuple[dict, dict]:
    ref = number or "Entwurf"
    sums = [("Offene Rechnungen", d.open_total)]
    if d.interest_total:
        sums.append(("Verzugszinsen", d.interest_total))
    if d.flat_fee_total:
        sums.append(("Pauschale nach § 288 Abs. 5 BGB", d.flat_fee_total))
    if d.fee:
        sums.append(("Mahngebühr", d.fee))
    numbers = ", ".join(i.invoice_number for i in d.items)
    values = {
        "object_title": d.level_name,
        "object_ref": ref,
        "object_date": core_api.format_date(d.dunning_date),
        "object_date_deadline": core_api.format_date(d.deadline),
        "object_subject": (f"Rechnung {numbers}" if len(d.items) == 1 else f"Rechnungen {numbers}"),
        "object_text_intro": d.intro or "",
        "object_text_closing": d.closing or "",
        "object_open_total_locale": core_api.format_money(d.open_total),
        "object_interest_locale": core_api.format_money(d.interest_total),
        "object_flat_fee_locale": core_api.format_money(d.flat_fee_total),
        "object_fee_locale": core_api.format_money(d.fee),
        "object_total_locale": core_api.format_money(d.total),
        "object_payment_term": (
            f"Bitte überweisen Sie den Gesamtbetrag von {money(d.total)} bis zum "
            f"{core_api.format_date(d.deadline)} unter Angabe der Mahnungsnummer {ref}."
        ),
        "object_interest_note": interest_note(d, rates),
    }
    rows = {
        "items": [
            {
                "item_ref": i.invoice_number,
                "item_date": core_api.format_date(i.invoice_date),
                "item_due": core_api.format_date(i.due_date),
                "item_amount": core_api.format_money(i.amount_due),
                "item_paid": core_api.format_money(i.paid_amount),
                "item_open": core_api.format_money(i.open_amount),
                "item_interest_days": str(i.interest_days) if i.interest_days else "",
                "item_interest": core_api.format_money(i.interest) if i.interest else "",
            }
            for i in d.items
        ],
        "sums": [
            {"sum_label": label, "sum_value": f"{core_api.format_money(value)} €"}
            for label, value in sums
        ],
    }
    return values, rows


async def render_pdf(
    session: AsyncSession, settings, d: Dunning, user_id: uuid.UUID | None, number: str | None
) -> bytes:
    rates = [(r.valid_from, r.rate) for r in await base_rates(session)]
    values, rows = document_values(d, number, rates)
    reference = " ".join([number or "Entwurf", *(i.invoice_number for i in d.items)])[:140]
    return await core_api.render_document(
        session,
        settings,
        kind=KIND,
        values=values,
        rows=rows,
        party_id=d.party_id,
        contact_id=d.contact_id,
        user_id=user_id,
        payment=(d.total, reference) if d.total > 0 else None,
    )


# ---------- Ausstellen und Storno ----------


async def issue(session: AsyncSession, settings, d: Dunning, user_id: uuid.UUID | None) -> None:
    """Entwurf ausstellen: Positionen neu prüfen und berechnen, Nummer, PDF mit Prüfsumme,
    Mahnstufe an den Rechnungen. Fehler: Conflict, Invalid, DocumentError/PdfError."""
    if d.status != "draft":
        raise Conflict("Mahnung ist schon ausgestellt")
    today = service.today()
    if d.dunning_date < today:  # Entwurf von früher: Datum und Frist wandern mit
        d.deadline += today - d.dunning_date
        d.dunning_date = today
    await refresh(session, d, [i.invoice_id for i in d.items])
    await session.flush()  # Positionen vor dem Ausstellen speichern (Trigger)
    number = await core_api.issue_number(session, NUMBER_RANGE)
    pdf = await render_pdf(session, settings, d, user_id, number)
    stored = await core_api.save_file(
        session,
        settings,
        filename=f"Mahnung_{number}.pdf",
        data=pdf,
        content_type="application/pdf",
        created_by=user_id,
    )
    d.number = number
    d.issued_at = service.now()
    d.status = "issued"
    d.pdf_file_id = stored.id
    d.pdf_sha256 = hashlib.sha256(pdf).hexdigest()
    for item in d.items:
        inv = await session.get(Invoice, item.invoice_id)
        assert inv is not None
        inv.dunning_level = d.level
        inv.last_dunned_at = d.dunning_date
    core_api.record_event(
        session,
        action="rechnungen.dunning.issued",
        summary=f"{d.level_name} {number} ausgestellt ({money(d.total)})",
        entity_type=ENTITY,
        entity_id=d.id,
    )


async def cancel(session: AsyncSession, d: Dunning) -> None:
    """Ausgestellte Mahnung stornieren (z. B. irrtümlich); Rechnungen fallen auf die vorige
    Stufe zurück, wenn diese Mahnung ihre letzte war."""
    if d.status != "issued":
        raise Conflict("Nur ausgestellte Mahnungen lassen sich stornieren")
    d.status = "cancelled"
    d.cancelled_at = service.now()
    await session.flush()
    for item in d.items:
        inv = await session.get(Invoice, item.invoice_id)
        if inv is None or inv.dunning_level != d.level:
            continue
        previous = await session.execute(
            select(Dunning.level, Dunning.dunning_date)
            .join(DunningItem, DunningItem.dunning_id == Dunning.id)
            .where(DunningItem.invoice_id == inv.id, Dunning.status == "issued")
            .order_by(Dunning.level.desc(), Dunning.dunning_date.desc())
            .limit(1)
        )
        row = previous.first()
        inv.dunning_level, inv.last_dunned_at = (row[0], row[1]) if row else (0, None)
    core_api.record_event(
        session,
        action="rechnungen.dunning.cancelled",
        summary=f"{d.level_name} {d.number} storniert",
        entity_type=ENTITY,
        entity_id=d.id,
    )
