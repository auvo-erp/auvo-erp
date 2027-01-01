"""Fachlogik Bestellungen: Positionen, Summen, Stand, Sammeln in Entwürfen, PDF und Liste.

Alle Funktionen arbeiten im Mandanten der Sitzung und committen nicht.
"""

import csv
import io
import uuid
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from auvo_erp import core_api
from auvo_erp_artikel import public as artikel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from . import sales, stock
from .models import PurchaseOrder, PurchaseOrderLine
from .schemas import CollectLine, LineIn

ENTITY = "bestellungen.order"
NUMBER_RANGE = "bestellungen.bestellung"
BERLIN = ZoneInfo("Europe/Berlin")
CENT = Decimal("0.01")
ZERO = Decimal(0)
OPEN = stock.OPEN
MAX_LINES = 500


def now() -> datetime:
    return datetime.now(UTC)


def today() -> date:
    return datetime.now(BERLIN).date()


# ---------- Lieferant und Artikel ----------


async def check_party(
    session: AsyncSession, party_id: uuid.UUID, contact_id: uuid.UUID | None = None
) -> core_api.PartyInfo:
    party = await core_api.get_party(session, party_id)
    if party is None:
        core_api.raise_errors([(("body", "party_id"), "Lieferant nicht gefunden")])
    assert party is not None
    if not party.is_supplier:
        core_api.raise_errors([(("body", "party_id"), "Das ist kein Lieferant")])
    if contact_id is not None and all(c.id != contact_id for c in party.contacts):
        core_api.raise_errors(
            [(("body", "contact_id"), "Ansprechpartner gehört nicht zu diesem Lieferanten")]
        )
    return party


async def products_by_id(
    session: AsyncSession, ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, artikel.ItemInfo]:
    """Produkte ohne Varianten und einzelne Varianten (auch archivierte)."""
    wanted = list(dict.fromkeys(ids))
    if not wanted:
        return {}
    found, _ = await artikel.list_products(
        session, ids=wanted, include_archived=True, limit=len(wanted)
    )
    return {i.id: i for i in found}


def offer_of(
    offers: Sequence[artikel.SupplierInfo], party_id: uuid.UUID
) -> artikel.SupplierInfo | None:
    return next((o for o in offers if o.party_id == party_id), None)


def price_of(info: artikel.ItemInfo, offer: artikel.SupplierInfo | None) -> Decimal | None:
    """Letzter Preis bei diesem Lieferanten, sonst der Einkaufspreis des Artikels."""
    if offer is not None and offer.last_price_net is not None:
        return offer.last_price_net
    return info.purchase_price_net


async def build_lines(
    session: AsyncSession,
    party_id: uuid.UUID,
    data: Sequence[LineIn],
    known: dict[uuid.UUID, str | None] | None = None,
) -> list[PurchaseOrderLine]:
    """Eingaben prüfen und als Positionen anlegen. Artikelangaben werden kopiert; fehlen Nummer
    beim Lieferanten oder Preis (Feld nicht mitgeschickt), kommen sie aus dem Artikel. `known`:
    Aufträge, deren Nummer schon an der Bestellung steht."""
    errors: list[tuple[tuple, str]] = []
    ids = [d.item_id for d in data if d.item_id is not None]
    products = await products_by_id(session, ids)
    offers = await artikel.suppliers_for(session, list(products))
    sales_numbers = dict(known or {})
    lines: list[PurchaseOrderLine] = []
    for i, d in enumerate(data):
        loc = ("body", "lines", i)
        info = None
        if d.item_id is not None:
            info = products.get(d.item_id) or await artikel.get_item(session, d.item_id)
            if info is None:
                errors.append(((*loc, "item_id"), "Artikel nicht gefunden"))
                continue
            if info.kind == "product" and info.id not in products:
                errors.append(((*loc, "item_id"), "Bitte eine Variante wählen"))
                continue
        elif not d.name:
            errors.append(((*loc, "name"), "Bezeichnung fehlt"))
            continue
        if d.sales_order_id is not None and d.sales_order_id not in sales_numbers:
            number = await sales.number_of(session, d.sales_order_id)
            if number is None:
                errors.append(((*loc, "sales_order_id"), "Auftrag nicht gefunden"))
                continue
            sales_numbers[d.sales_order_id] = number
        offer = offer_of(offers.get(info.id, []), party_id) if info else None
        given = d.model_fields_set
        lines.append(
            PurchaseOrderLine(
                position=i + 1,
                item_id=info.id if info else None,
                item_number=info.number if info else None,
                name=(d.name or (info.display_name if info else ""))[:400],
                supplier_number=d.supplier_number
                if "supplier_number" in given
                else (offer.supplier_number if offer else None),
                quantity=d.quantity,
                unit=d.unit or (info.unit if info else "C62"),
                price_net=d.price_net
                if "price_net" in given
                else (price_of(info, offer) if info else None),
                note=d.note,
                sales_order_id=d.sales_order_id,
                sales_order_number=sales_numbers.get(d.sales_order_id)
                if d.sales_order_id
                else None,
                received_stock=ZERO,
                received_manual=ZERO,
            )
        )
    core_api.raise_errors(errors)
    return lines


def line_total(line: PurchaseOrderLine) -> Decimal | None:
    if line.price_net is None:
        return None
    return (line.quantity * line.price_net).quantize(CENT, ROUND_HALF_UP)


def recalc(order: PurchaseOrder) -> None:
    order.total_net = sum((line_total(x) or ZERO for x in order.lines), ZERO)


async def learn(session: AsyncSession, order: PurchaseOrder) -> None:
    """Artikelnummern des Lieferanten am Artikel merken. Nur eindeutige: Steht dieselbe Nummer
    bei mehreren Artikeln (z. B. eine Nummer für alle Größen) oder gehört sie schon zu einem
    anderen Artikel, bleibt alles, wie es ist. Preise lernen erst die Eingangsrechnungen."""
    used = Counter(
        number
        for number, _item in {
            (x.supplier_number.upper(), x.item_id)
            for x in order.lines
            if x.item_id is not None and x.supplier_number
        }
    )
    for line in order.lines:
        if line.item_id is None or not line.supplier_number:
            continue
        if used[line.supplier_number.upper()] > 1:
            continue
        if await _number_taken(session, order.party_id, line):
            continue
        await artikel.learn_supplier_item(
            session,
            item_id=line.item_id,
            party_id=order.party_id,
            supplier_number=line.supplier_number,
        )


async def _number_taken(
    session: AsyncSession, party_id: uuid.UUID, line: PurchaseOrderLine
) -> bool:
    found = await artikel.match_supplier_item(session, party_id, line.supplier_number)
    return found is not None  # beim eigenen Artikel ist nichts zu lernen


# ---------- Stand ----------


def refresh_status(order: PurchaseOrder) -> None:
    """Stand aus den gelieferten Mengen; Entwurf und Storno bleiben."""
    if order.status in ("draft", "cancelled"):
        return
    if order.closed_at is not None or all(x.open == 0 for x in order.lines):
        order.status = "received"
    elif any(x.received > 0 for x in order.lines):
        order.status = "partial"
    else:
        order.status = "ordered"


async def sync(session: AsyncSession, order: PurchaseOrder) -> None:
    """Gelieferte Mengen aus dem Lager holen und den Stand neu bestimmen."""
    await stock.sync_received(session, order)
    refresh_status(order)
    await session.flush()


def overdue_condition():
    return PurchaseOrder.status.in_(OPEN) & (PurchaseOrder.expected_date < today())


async def overdue_count(session: AsyncSession) -> int:
    """Überfällige Lieferungen (Zahl im Menü)."""
    return (
        await session.scalar(
            select(func.count()).select_from(PurchaseOrder).where(overdue_condition())
        )
        or 0
    )


async def place(session: AsyncSession, order: PurchaseOrder, channel: str) -> None:
    """Entwurf bestellen: Nummer vergeben (nach dem Wiederöffnen bleibt sie)."""
    if order.number is None:
        order.number = await core_api.issue_number(session, NUMBER_RANGE)
    order.status = "ordered"
    order.channel = channel
    order.order_date = today()
    order.ordered_at = now()
    await learn(session, order)
    await session.flush()


async def usual_channel(session: AsyncSession, party_id: uuid.UUID) -> str:
    """Wie zuletzt bei diesem Lieferanten bestellt wurde, sonst im Webshop."""
    found = await session.scalar(
        select(PurchaseOrder.channel)
        .where(PurchaseOrder.party_id == party_id, PurchaseOrder.channel.is_not(None))
        .order_by(PurchaseOrder.ordered_at.desc().nulls_last())
        .limit(1)
    )
    return found or "webshop"


# ---------- Sammeln ----------


async def collect(
    session: AsyncSession, data: Sequence[CollectLine], *, show_prices: bool, user_id
) -> list[tuple[PurchaseOrder, int]]:
    """Bedarf je Lieferant in den offenen Entwurf übernehmen (sonst einen anlegen). Gleicher
    Artikel für denselben Auftrag erhöht die Menge. Rückgabe: Bestellung und Zahl der
    übernommenen Zeilen."""
    groups: dict[uuid.UUID, list[CollectLine]] = {}
    for d in data:
        groups.setdefault(d.party_id, []).append(d)
    result = []
    for party_id, items in groups.items():
        await check_party(session, party_id)
        order = await session.scalar(
            select(PurchaseOrder)
            .where(
                PurchaseOrder.party_id == party_id,
                PurchaseOrder.status == "draft",
                PurchaseOrder.number.is_(None),
            )
            .order_by(PurchaseOrder.created_at.desc())
            .limit(1)
            .with_for_update()
        )
        if order is None:
            order = PurchaseOrder(
                party_id=party_id,
                order_date=today(),
                show_prices=show_prices,
                created_by=user_id,
                status="draft",
                lines=[],
            )
            session.add(order)
        new = await build_lines(
            session,
            party_id,
            [
                LineIn(item_id=d.item_id, quantity=d.quantity, sales_order_id=d.sales_order_id)
                for d in items
            ],
        )
        for line in new:
            same = next(
                (
                    x
                    for x in order.lines
                    if x.item_id == line.item_id and x.sales_order_id == line.sales_order_id
                ),
                None,
            )
            if same is not None:
                same.quantity += line.quantity
            else:
                line.position = len(order.lines) + 1
                order.lines.append(line)
        if len(order.lines) > MAX_LINES:
            raise ValueError(f"Mehr als {MAX_LINES} Positionen in einer Bestellung")
        recalc(order)
        await session.flush()
        result.append((order, len(items)))
    return result


# ---------- Liste für den Webshop und PDF ----------


def plain_quantity(value: Decimal) -> str:
    """Menge zum Einlesen: ohne Tausenderpunkt, deutsches Komma."""
    return format(Decimal(value).normalize(), "f").replace(".", ",")


def order_csv(order: PurchaseOrder) -> str:
    """Positionen als CSV (Semikolon, für Excel, LibreOffice und den Webshop)."""
    out = io.StringIO()
    w = csv.writer(out, delimiter=";", lineterminator="\r\n")
    w.writerow(["Artikelnummer", "Menge", "Bezeichnung", "Preis netto"])
    for x in order.lines:
        price = plain_quantity(x.price_net) if x.price_net is not None else ""
        number, name = core_api.csv_text(x.supplier_number), core_api.csv_text(x.name)
        w.writerow([number, plain_quantity(x.quantity), name, price])
    return out.getvalue()


def document_values(order: PurchaseOrder) -> tuple[dict, dict]:
    money = core_api.format_money
    complete = all(x.price_net is not None for x in order.lines)
    values = {
        "object_title": "Geänderte Bestellung" if order.revision > 1 else "Bestellung",
        "object_ref": order.number or "Entwurf",
        "object_date": core_api.format_date(order.order_date),
        "object_date_delivery": core_api.format_date(order.expected_date)
        if order.expected_date
        else "",
        "object_ref_supplier": order.supplier_reference or "",
        "object_subject": "",
        "object_text_intro": "wir bestellen:",
        "object_text_closing": order.message or "",
        "object_total_ht_locale": f"{money(order.total_net)} €"
        if complete
        else "laut Ihrer Preisliste",
    }
    rows = []
    for i, x in enumerate(order.lines, start=1):
        total = line_total(x)
        rows.append(
            {
                "line_pos": str(i),
                "line_ref": x.supplier_number or "",
                "line_own_ref": x.item_number or "",
                "line_label": "\n".join(t for t in (x.name, x.note) if t),
                "line_qty": core_api.format_number(x.quantity),
                "line_unit": artikel.UNITS.get(x.unit, x.unit),
                "line_price": f"{money(x.price_net)} €" if x.price_net is not None else "–",
                "line_total": f"{money(total)} €" if total is not None else "–",
            }
        )
    return values, {"items": rows}


async def render_pdf(session: AsyncSession, settings, order: PurchaseOrder, user_id) -> bytes:
    values, rows = document_values(order)
    kind = "bestellung" if order.show_prices else "bestellung_ohne_preise"
    return await core_api.render_document(
        session,
        settings,
        kind=f"bestellungen.{kind}",
        values=values,
        rows=rows,
        party_id=order.party_id,
        contact_id=order.contact_id,
        user_id=user_id,
    )


async def store_pdf(session: AsyncSession, settings, order: PurchaseOrder, user_id) -> uuid.UUID:
    """PDF der abgeschickten Bestellung aufbewahren; je Fassung einmal."""
    if order.file_id is None:
        suffix = f"_{order.revision}" if order.revision > 1 else ""
        stored = await core_api.save_file(
            session,
            settings,
            filename=f"Bestellung_{order.number}{suffix}.pdf",
            data=await render_pdf(session, settings, order, user_id),
            content_type="application/pdf",
            created_by=user_id,
        )
        order.file_id = stored.id
        await session.flush()
    return order.file_id
