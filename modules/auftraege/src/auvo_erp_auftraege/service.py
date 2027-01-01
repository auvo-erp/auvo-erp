"""Geschäftslogik für Aufträge: Positionen übernehmen, Summen, Belege mit Fassungen."""

import hashlib
import json
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

from auvo_erp import core_api
from auvo_erp_artikel import public as artikel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import DeliveryLine, Order, OrderDocument, OrderLine
from .schemas import DeliveredOut, DocumentOut, LineIn, OrderOut, VatOut

KINDS = {"confirmation": "auftraege.bestaetigung", "delivery_note": "auftraege.lieferschein"}
TITLES = {"confirmation": "Auftragsbestätigung", "delivery_note": "Lieferschein"}
FILENAMES = {"confirmation": "Auftragsbestaetigung", "delivery_note": "Lieferschein"}
NUMBER_RANGE = "auftraege.auftrag"
DEFAULT_TAX = Decimal(19)
PRICED = ("item", "free")  # Positionsarten mit Preis
EDITABLE = ("draft", "confirmed", "in_progress")


def now() -> datetime:
    return datetime.now(UTC)


def today() -> date:
    return datetime.now().date()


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


# ---------- Positionen ----------


async def build_lines(session: AsyncSession, data: list[LineIn]) -> list[OrderLine]:
    """Eingaben prüfen und als Positionen anlegen; Artikelangaben werden kopiert, Preise ohne
    eigene Angabe kommen aus dem Artikel (Staffel über alle Varianten eines Grundartikels)."""
    errors: list[tuple[tuple, str]] = []
    lines: list[OrderLine] = []
    auto: list[tuple[OrderLine, uuid.UUID]] = []
    for i, d in enumerate(data):
        loc = ("body", "lines", i)
        line = OrderLine(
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


_LINE_FIELDS = (
    "position",
    "kind",
    "item_id",
    "item_number",
    "name",
    "description",
    "quantity",
    "unit",
    "unit_price_gross",
    "price_manual",
    "discount_percent",
    "tax_rate",
    "is_service",
)


async def replace_lines(
    session: AsyncSession, order: Order, data: list[LineIn], delivered: dict[uuid.UUID, Decimal]
) -> list[str]:
    """Positionen des Auftrags ersetzen; Zeilen mit bekannter `id` bleiben dieselbe Position.
    Gelieferte und (seit 0.100) berechnete Positionen lassen sich nicht unter diese Menge kürzen,
    nicht auf einen anderen Artikel ändern und nicht löschen (Rückgabe: deren Namen, der Aufrufer
    bricht ab)."""
    built = await build_lines(session, data)
    known = {ln.id: ln for ln in order.lines}
    errors: list[tuple[tuple, str]] = []
    result = []
    for i, (d, new) in enumerate(zip(data, built, strict=True)):
        old = known.pop(d.id, None) if d.id else None
        if old is None:
            result.append(new)
            continue
        for done, word in (
            (delivered.get(old.id, Decimal(0)), "geliefert"),
            (old.invoiced or Decimal(0), "berechnet"),
        ):
            if not done:
                continue
            loc = ("body", "lines", i)
            if (new.kind, new.item_id, new.unit) != (old.kind, old.item_id, old.unit):
                errors.append(((*loc, "name"), f"Schon {word}, Artikel und Einheit sind fest"))
            if new.quantity * done <= 0 or abs(new.quantity) < abs(done):
                text = f"Schon {core_api.format_number(done)} {word}"
                errors.append(((*loc, "quantity"), text))
        for name in _LINE_FIELDS:
            setattr(old, name, getattr(new, name))
        result.append(old)
    core_api.raise_errors(errors)
    if gone := [
        ln.name or "Position" for ln in known.values() if delivered.get(ln.id) or ln.invoiced
    ]:
        return gone
    order.lines = result
    return []


def totals_of(order: Order) -> core_api.Totals:
    """Summen nach den Regeln des Kerns (mit dem gespeicherten Kleinunternehmer-Stand)."""
    return core_api.compute_totals(
        order.lines,
        order.discount_percent,
        small_business=order.small_business,
        tax_case=order.tax_case,
    )


async def recalc(session: AsyncSession, order: Order) -> core_api.Totals:
    """Summen neu berechnen (solange der Auftrag änderbar ist)."""
    order.small_business = await is_small_business(session)
    if order.small_business:  # § 19 UStG gilt für alle Belege
        order.tax_case = None
    if order.tax_case != "exempt":
        order.tax_reason = None
    totals = totals_of(order)
    for line, total in zip(order.lines, totals.line_totals, strict=True):
        line.total_gross = total
    order.total_gross = totals.total_gross
    order.total_net = totals.total_net
    order.total_vat = totals.total_vat
    return totals


# ---------- Belege ----------


def delivery_address(order: Order, party: core_api.PartyInfo | None) -> str:
    """Lieferanschrift des Auftrags, sonst die Rechnungsanschrift des Kunden."""
    return order.delivery_address or _billing_address(party)


def _billing_address(party: core_api.PartyInfo | None) -> str:
    if party is None:
        return ""
    found = [a for a in party.addresses if a.kind == "billing"] or list(party.addresses)
    if not found:
        return ""
    a = sorted(found, key=lambda x: not x.is_default)[0]
    lines = [a.street, a.street2, f"{a.postal_code} {a.city}".strip()]
    if a.country and a.country != "DE":
        lines.append(a.country)
    return "\n".join(x for x in lines if x)


def document_values(
    order: Order, kind: str, party: core_api.PartyInfo | None, revision: int = 1
) -> tuple[dict, dict]:
    """Platzhalter und Zeilen für die Vorlage (Dolibarr-Namen, siehe template)."""
    values, rows = core_api.line_values(
        order.lines,
        order.discount_percent,
        small_business=order.small_business,
        tax_case=order.tax_case,
    )
    title = TITLES[kind]
    if kind == "confirmation" and revision > 1:
        title = "Geänderte Auftragsbestätigung"
    confirmation = kind == "confirmation"
    values |= {
        "object_title": title,
        "object_ref": order.number or "Entwurf",
        "object_date": core_api.format_date(order.order_date),
        "object_date_delivery": core_api.format_date(order.delivery_date)
        if order.delivery_date
        else "",
        "object_ref_customer": order.customer_reference or "",
        "object_delivery_address": delivery_address(order, party),
        "object_subject": order.subject or "",
        # Einleitung und Schluss gehören zur Bestätigung, nicht auf den Lieferschein
        "object_text_intro": (order.intro or "") if confirmation else "",
        "object_text_closing": (order.closing or "") if confirmation else "",
    }
    if not confirmation:
        values["object_order_ref"] = order.number or "Entwurf"
    return values, rows


async def tax_note(session: AsyncSession, order: Order, party: core_api.PartyInfo | None) -> dict:
    """Hinweis zur Umsatzsteuer für den Beleg (seit 0.96), im Platzhalter für Kleinunternehmer,
    damit ihn auch eigene Vorlagen zeigen. Leer mit Umsatzsteuer."""
    if not order.tax_case:
        return {}
    company = await core_api.company(session)
    note = core_api.tax_case_note(
        order.tax_case,
        order.lines,
        order.tax_reason,
        party.vat_id if party else None,
        company.vat_id if company else None,
    )
    return {"mycompany_vat_note": note}


async def content_hash(session: AsyncSession, order: Order, kind: str) -> str:
    """Prüfsumme über alles, was auf dem Beleg steht (ohne Titel und Fassung)."""
    party = await core_api.get_party(session, order.party_id)
    values, rows = document_values(order, kind, party)
    if kind == "confirmation":
        values |= await tax_note(session, order, party)
    values.pop("object_title")
    values.pop("object_order_ref", None)  # neu in 0.84, sonst gälten alte Belege als geändert
    data = {"values": values, "rows": rows, "contact": str(order.contact_id)}
    raw = json.dumps(data, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


def latest(order: Order, kind: str) -> OrderDocument | None:
    docs = [d for d in order.documents if d.kind == kind]
    return max(docs, key=lambda d: d.revision) if docs else None


async def render_pdf(
    session: AsyncSession,
    settings,
    order: Order,
    kind: str,
    user_id: uuid.UUID | None,
    revision: int = 1,
) -> bytes:
    party = await core_api.get_party(session, order.party_id)
    values, rows = document_values(order, kind, party, revision)
    if kind == "confirmation":
        values |= await tax_note(session, order, party)
    return await core_api.render_document(
        session,
        settings,
        kind=KINDS[kind],
        values=values,
        rows=rows,
        party_id=order.party_id,
        contact_id=order.contact_id,
        user_id=user_id,
    )


async def store_document(
    session: AsyncSession, settings, order: Order, kind: str, user_id: uuid.UUID | None
) -> OrderDocument:
    """Aktuellen Stand als Beleg aufbewahren. Unverändert seit der letzten Fassung: diese
    zurückgeben (keine neue Fassung). Fehler der Vorlage als DocumentError/PdfError."""
    digest = await content_hash(session, order, kind)
    last = latest(order, kind)
    if last is not None and last.content_hash == digest:
        return last
    revision = last.revision + 1 if last else 1
    pdf = await render_pdf(session, settings, order, kind, user_id, revision)
    suffix = f"_{revision}" if revision > 1 else ""
    stored = await core_api.save_file(
        session,
        settings,
        filename=f"{FILENAMES[kind]}_{order.number}{suffix}.pdf",
        data=pdf,
        content_type="application/pdf",
        created_by=user_id,
    )
    doc = OrderDocument(
        order_id=order.id,
        kind=kind,
        revision=revision,
        file_id=stored.id,
        content_hash=digest,
        created_by=user_id,
    )
    session.add(doc)
    await session.flush()
    return doc


async def order_out(session: AsyncSession, order: Order) -> OrderOut:
    from . import approvals, deliveries, invoicing  # bauen auf diesem Modul auf

    out = OrderOut.model_validate(order)
    totals = totals_of(order)
    out.lines_gross, out.discount_amount = totals.lines_gross, totals.discount_amount
    out.vat_groups = [
        VatOut(rate=g.rate, net=g.net, vat=g.vat, gross=g.gross) for g in totals.vat_groups
    ]
    party = await core_api.get_party(session, order.party_id)
    out.party_name = party.display_name if party else ""
    state = await deliveries.load_state(session, order.id)
    out.delivery_state = deliveries.progress(order, state)
    out.partly_invoiced = invoicing.started(order) and order.invoiced_at is None
    out.approval = await approvals.current_status(session, order.id)
    for line in out.lines:
        line.delivered = state.quantities.get(line.id, Decimal(0))
    contents: dict[uuid.UUID, list[DeliveredOut]] = {}
    for x in await session.scalars(
        select(DeliveryLine)
        .where(DeliveryLine.document_id.in_([d.id for d in order.documents]))
        .order_by(DeliveryLine.position)
    ):
        contents.setdefault(x.document_id, []).append(DeliveredOut.model_validate(x))
    out.documents = []
    for d in sorted(order.documents, key=lambda d: (d.created_at, d.revision), reverse=True):
        doc = DocumentOut.model_validate(
            {c: getattr(d, c) for c in DocumentOut.model_fields if c != "lines"}
        )
        doc.lines = contents.get(d.id, [])
        out.documents.append(doc)
    last = latest(order, "confirmation")
    if last is not None and order.status in EDITABLE:
        out.changed_since_confirmation = last.content_hash != await content_hash(
            session, order, "confirmation"
        )
    return out


async def other_order_for_quote(
    session: AsyncSession, quote_id: uuid.UUID, exclude: uuid.UUID | None = None
) -> Order | None:
    stmt = select(Order).where(Order.quote_id == quote_id, Order.status != "cancelled")
    if exclude is not None:
        stmt = stmt.where(Order.id != exclude)
    return await session.scalar(stmt.limit(1))
