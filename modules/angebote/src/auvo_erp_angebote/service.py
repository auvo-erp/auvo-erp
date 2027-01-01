"""Geschäftslogik für Angebote: Positionen übernehmen, Summen, Freigabe und Beleg."""

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from auvo_erp import core_api
from auvo_erp_artikel import public as artikel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import Quote, QuoteLine
from .schemas import LineIn, QuoteOut, VatOut
from .settings import AngeboteEinstellungen

KIND = "angebote.angebot"
NUMBER_RANGE = "angebote.angebot"
DEFAULT_TAX = Decimal(19)
PRICED = ("item", "free")  # Positionsarten mit Preis


def now() -> datetime:
    return datetime.now(UTC)


def today() -> date:
    return datetime.now().date()


async def get_settings(
    session: AsyncSession, app_settings: core_api.Settings
) -> AngeboteEinstellungen:
    """Einstellungen des Mandanten (Einstellungen → Module → Angebote, seit 0.6)."""
    return await core_api.module_settings(session, app_settings, AngeboteEinstellungen)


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


async def build_lines(session: AsyncSession, data: list[LineIn]) -> list[QuoteLine]:
    """Eingaben prüfen und als Positionen anlegen; Artikelangaben werden kopiert, Preise ohne
    eigene Angabe kommen aus dem Artikel (Staffel über alle Varianten eines Grundartikels)."""
    errors: list[tuple[tuple, str]] = []
    lines: list[QuoteLine] = []
    auto: list[tuple[QuoteLine, uuid.UUID]] = []
    for i, d in enumerate(data):
        loc = ("body", "lines", i)
        line = QuoteLine(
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
            custom_made=False,
        )
        if d.kind in PRICED:
            line.quantity = d.quantity
            line.discount_percent = d.discount_percent
            line.unit = d.unit
            line.tax_rate = Decimal(d.tax_rate) if d.tax_rate is not None else DEFAULT_TAX
            line.is_service = bool(d.is_service)
            line.custom_made = d.custom_made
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


async def recalc(session: AsyncSession, quote: Quote) -> core_api.Totals:
    """Summen neu berechnen (nur Entwürfe; freigegebene behalten ihre Werte)."""
    quote.small_business = await is_small_business(session)
    if quote.small_business:  # § 19 UStG gilt für alle Belege
        quote.tax_case = None
    if quote.tax_case != "exempt":
        quote.tax_reason = None
    totals = totals_of(quote)
    for line, total in zip(quote.lines, totals.line_totals, strict=True):
        line.total_gross = total
    quote.total_gross = totals.total_gross
    quote.total_net = totals.total_net
    quote.total_vat = totals.total_vat
    return totals


def totals_of(quote: Quote) -> core_api.Totals:
    """Summen nach den Regeln des Kerns (mit dem gespeicherten Kleinunternehmer-Stand)."""
    return core_api.compute_totals(
        quote.lines,
        quote.discount_percent,
        small_business=quote.small_business,
        tax_case=quote.tax_case,
    )


def expired(quote: Quote) -> bool:
    return quote.status == "open" and quote.valid_until < today()


async def quote_out(session: AsyncSession, quote: Quote) -> QuoteOut:
    out = QuoteOut.model_validate(quote)
    totals = totals_of(quote)
    out.lines_gross, out.discount_amount = totals.lines_gross, totals.discount_amount
    out.vat_groups = [
        VatOut(rate=g.rate, net=g.net, vat=g.vat, gross=g.gross) for g in totals.vat_groups
    ]
    out.expired = expired(quote)
    out.has_pdf = quote.pdf_file_id is not None
    party = await core_api.get_party(session, quote.party_id)
    out.party_name = party.display_name if party else ""
    out.replaced_by_id = await session.scalar(
        select(Quote.id).where(Quote.replaces_id == quote.id).limit(1)
    )
    return out


# ---------- Freigabe und Beleg ----------


async def next_number(session: AsyncSession, quote: Quote) -> str:
    """Neue Nummer; bei einer neuen Version die Nummer der ersten Version mit „-n“."""
    if quote.replaces_id is None:
        return await core_api.issue_number(session, NUMBER_RANGE)
    first = await session.get(Quote, quote.replaces_id)
    while first is not None and first.replaces_id is not None:
        first = await session.get(Quote, first.replaces_id)
    if first is None or first.number is None:
        return await core_api.issue_number(session, NUMBER_RANGE)
    return f"{first.number}-{quote.version}"


def document_values(quote: Quote) -> tuple[dict, dict]:
    """Platzhalter und Zeilen für die Vorlage (Dolibarr-Namen, siehe template.VARIABLES)."""
    values, rows = core_api.line_values(
        quote.lines,
        quote.discount_percent,
        small_business=quote.small_business,
        tax_case=quote.tax_case,
    )
    values |= {
        "object_ref": quote.number or "Entwurf",
        "object_date": core_api.format_date(quote.quote_date),
        "object_date_end": core_api.format_date(quote.valid_until),
        "object_subject": quote.subject or "",
        "object_text_intro": quote.intro or "",
        "object_text_closing": quote.closing or "",
    }
    return values, rows


async def tax_note(session: AsyncSession, quote: Quote, party: core_api.PartyInfo | None) -> dict:
    """Hinweis zur Umsatzsteuer für den Beleg (seit 0.96), im Platzhalter für Kleinunternehmer,
    damit ihn auch eigene Vorlagen zeigen. Leer mit Umsatzsteuer."""
    if not quote.tax_case:
        return {}
    company = await core_api.company(session)
    note = core_api.tax_case_note(
        quote.tax_case,
        quote.lines,
        quote.tax_reason,
        party.vat_id if party else None,
        company.vat_id if company else None,
    )
    return {"mycompany_vat_note": note}


async def render_pdf(
    session: AsyncSession, settings, quote: Quote, user_id: uuid.UUID | None
) -> bytes:
    values, rows = document_values(quote)
    party = await core_api.get_party(session, quote.party_id)
    values |= await tax_note(session, quote, party)
    return await core_api.render_document(
        session,
        settings,
        kind=KIND,
        values=values,
        rows=rows,
        party_id=quote.party_id,
        contact_id=quote.contact_id,
        user_id=user_id,
    )


def default_valid_until(quote_date: date, days: int) -> date:
    return quote_date + timedelta(days=days)
