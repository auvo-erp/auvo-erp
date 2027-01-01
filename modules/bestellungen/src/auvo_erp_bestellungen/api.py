"""REST-API für Bestellungen: /api/bestellungen/…"""

import uuid
from collections.abc import Sequence
from decimal import Decimal
from typing import Annotated, Literal
from urllib.parse import quote as url_quote

from auvo_erp import core_api
from auvo_erp_artikel import public as artikel
from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from . import costs, invoices, sales, service, stock
from .models import PurchaseOrder, PurchaseOrderLine
from .schemas import (
    ChosenRow,
    Collected,
    CollectIn,
    CostRow,
    Costs,
    Dashboard,
    HintOut,
    InvoiceOrder,
    InvoiceView,
    ItemHit,
    LineChoiceIn,
    LineOut,
    LinkedInvoice,
    LinkIn,
    MatchRow,
    NeedReason,
    NeedRow,
    OrderChoice,
    OrderCreate,
    OrderInvoices,
    OrderLinkIn,
    OrderList,
    OrderListItem,
    OrderOut,
    OrderPatch,
    PlaceIn,
    ReasonIn,
    ReceiptOut,
    ReceivedIn,
    RestRow,
    SalesNeedRow,
    SalesOrderView,
    SendIn,
    SupplierChoice,
    VariantCell,
    Variants,
)
from .search import matches
from .settings import BestellungenSettings

READ = [core_api.require("bestellungen.read")]
WRITE = [core_api.require("bestellungen.write")]
INVOICE_READ = [*READ, core_api.require("eingangsrechnungen.read")]
INVOICE_WRITE = [*WRITE, core_api.require("eingangsrechnungen.read")]
STOCK_WRITE = [*WRITE, core_api.require("lager.write")]

router = APIRouter(tags=["Bestellungen"])
ZERO = Decimal(0)
StatusFilter = Literal["draft", "open", "overdue", "received", "cancelled"]
# nach dem Bestellen noch änderbar
AFTER_PLACING = {"supplier_reference", "expected_date", "notes"}


def _conflict(message: str) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, message)


def _unprocessable(message: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, message)


async def _commit(session) -> None:
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        if "uq_bestellungen_orders_number" in str(exc.orig):
            raise _conflict("Bestellnummer ist bereits vergeben") from exc
        raise _conflict("Datenkonflikt beim Speichern") from exc


async def _load(session, order_id: uuid.UUID, *, lock: bool = False) -> PurchaseOrder:
    stmt = select(PurchaseOrder).where(PurchaseOrder.id == order_id)
    if lock:  # doppeltes Abschicken soll nicht zweimal wirken
        stmt = stmt.with_for_update()
    order = await session.scalar(stmt.execution_options(populate_existing=True))
    if order is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Bestellung nicht gefunden")
    return order


def _overdue(order: PurchaseOrder) -> bool:
    return (
        order.status in service.OPEN
        and order.expected_date is not None
        and order.expected_date < service.today()
    )


async def _out(session, order_id: uuid.UUID) -> OrderOut:
    order = await _load(session, order_id)
    out = OrderOut.model_validate(order)
    names = await core_api.party_names(session, [order.party_id])
    out.party_name = names.get(order.party_id, "")
    out.overdue = _overdue(order)
    out.has_pdf = order.file_id is not None
    out.usual_channel = await service.usual_channel(session, order.party_id)
    lager = await stock.api(session)
    out.stock_enabled = lager is not None
    products = await service.products_by_id(session, [x.item_id for x in order.lines if x.item_id])
    offers = await artikel.suppliers_for(session, list(products))
    out.lines = []
    for x in order.lines:
        line = LineOut.model_validate(x)
        line.total_net = service.line_total(x)
        line.via_stock = lager is not None and x.item_id in products
        offer = service.offer_of(offers.get(x.item_id, []), order.party_id)
        line.number_inherited = bool(
            offer and offer.inherited and offer.supplier_number == x.supplier_number
        )
        line.number_inherited = line.number_inherited and x.supplier_number is not None
        out.lines.append(line)
    if lager is not None:
        out.receipts = [_receipt_out(r) for r in await lager.receipts_of_order(session, order.id)]
    return out


def _receipt_out(r) -> ReceiptOut:
    return ReceiptOut(
        id=r.id,
        number=r.number,
        status=r.status,
        receipt_date=r.receipt_date,
        delivery_note=r.delivery_note,
        quantity=sum((q for _i, q in r.items), ZERO),
    )


async def _list_items(session, orders: Sequence[PurchaseOrder]) -> list[OrderListItem]:
    names = await core_api.party_names(session, [x.party_id for x in orders])
    items = []
    for x in orders:
        item = OrderListItem.model_validate(x)
        item.party_name = names.get(x.party_id, "")
        item.overdue = _overdue(x)
        item.line_count = len(x.lines)
        item.open_count = sum(1 for ln in x.lines if ln.open > 0)
        items.append(item)
    return items


async def _choices(session, offers: dict) -> dict[uuid.UUID, list[SupplierChoice]]:
    """Lieferanten je Artikel mit Namen, zuletzt gekaufte zuerst."""
    names = await core_api.party_names(session, [o.party_id for os in offers.values() for o in os])
    return {
        item_id: [
            SupplierChoice(
                party_id=o.party_id,
                party_name=names.get(o.party_id, "unbekannt"),
                supplier_number=o.supplier_number,
                last_price_net=o.last_price_net,
            )
            for o in os
        ]
        for item_id, os in offers.items()
    }


async def _settings(session, request: Request) -> BestellungenSettings:
    return await core_api.module_settings(session, request.app.state.settings, BestellungenSettings)


# ---------- Liste und Dashboard ----------


@router.get("/orders", response_model=OrderList, dependencies=READ)
async def list_orders(
    session: core_api.Session,
    q: str = "",
    status_: Annotated[StatusFilter | None, Query(alias="status")] = None,
    party_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> OrderList:
    conditions = []
    if status_ == "open":
        conditions.append(PurchaseOrder.status.in_(service.OPEN))
    elif status_ == "overdue":
        conditions.append(service.overdue_condition())
    elif status_:
        conditions.append(PurchaseOrder.status == status_)
    if party_id:
        conditions.append(PurchaseOrder.party_id == party_id)
    if q.strip():
        conditions.append(await matches(session, q))
    total = await session.scalar(select(func.count()).select_from(PurchaseOrder).where(*conditions))
    orders = list(
        await session.scalars(
            select(PurchaseOrder)
            .where(*conditions)
            .order_by(PurchaseOrder.order_date.desc(), PurchaseOrder.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
    )
    return OrderList(
        items=await _list_items(session, orders), total=total or 0, limit=limit, offset=offset
    )


@router.get("/dashboard", response_model=Dashboard, dependencies=READ)
async def dashboard(
    session: core_api.Session, limit: Annotated[int, Query(ge=1, le=20)] = 5
) -> Dashboard:
    """Widget „Bestellungen“: offene Lieferungen, überfällige zuerst."""
    is_open = PurchaseOrder.status.in_(service.OPEN)
    open_count, open_net = (
        await session.execute(
            select(func.count(), func.coalesce(func.sum(PurchaseOrder.total_net), 0)).where(is_open)
        )
    ).one()
    drafts = await session.scalar(
        select(func.count()).select_from(PurchaseOrder).where(PurchaseOrder.status == "draft")
    )
    orders = list(
        await session.scalars(
            select(PurchaseOrder)
            .where(is_open)
            .order_by(PurchaseOrder.expected_date.asc().nulls_last(), PurchaseOrder.order_date)
            .limit(limit)
        )
    )
    return Dashboard(
        draft_count=drafts or 0,
        open_count=open_count,
        open_net=open_net,
        overdue_count=await service.overdue_count(session),
        items=await _list_items(session, orders),
    )


# ---------- Anlegen und Bearbeiten ----------


@router.post("/orders", response_model=OrderOut, status_code=201, dependencies=WRITE)
async def create_order(
    data: OrderCreate, request: Request, session: core_api.Session, auth: core_api.Auth
) -> OrderOut:
    await service.check_party(session, data.party_id, data.contact_id)
    show_prices = data.show_prices
    if show_prices is None:
        show_prices = (await _settings(session, request)).show_prices
    order = PurchaseOrder(
        **data.model_dump(exclude={"lines", "show_prices"}),
        show_prices=show_prices,
        order_date=service.today(),
        status="draft",
        created_by=auth.user_id,
        lines=await service.build_lines(session, data.party_id, data.lines),
    )
    service.recalc(order)
    session.add(order)
    await session.flush()
    order_id = order.id
    await _commit(session)
    return await _out(session, order_id)


@router.get("/orders/{order_id}", response_model=OrderOut, dependencies=READ)
async def get_order(order_id: uuid.UUID, session: core_api.Session) -> OrderOut:
    return await _out(session, order_id)


@router.patch("/orders/{order_id}", response_model=OrderOut, dependencies=WRITE)
async def update_order(
    order_id: uuid.UUID, data: OrderPatch, session: core_api.Session
) -> OrderOut:
    order = await _load(session, order_id, lock=True)
    changes = data.model_dump(exclude_unset=True, exclude={"lines"})
    with_lines = data.lines is not None
    if order.status != "draft" and (with_lines or set(changes) - AFTER_PLACING):
        raise _conflict("Die Bestellung ist schon abgeschickt; zum Ändern erst wieder öffnen")
    if "party_id" in changes and changes["party_id"] is None:
        core_api.raise_errors([(("body", "party_id"), "Darf nicht leer sein")])
    if changes.get("show_prices", True) is None:
        del changes["show_prices"]
    party_id = changes.get("party_id", order.party_id)
    if party_id != order.party_id:
        if order.number is not None:
            core_api.raise_errors(
                [(("body", "party_id"), "Der Lieferant steht nach dem Bestellen fest")]
            )
        changes.setdefault("contact_id", None)
    if "party_id" in changes or "contact_id" in changes:
        await service.check_party(session, party_id, changes.get("contact_id", order.contact_id))
    for key, value in changes.items():
        setattr(order, key, value)
    if with_lines:
        known = {x.sales_order_id: x.sales_order_number for x in order.lines if x.sales_order_id}
        order.lines = await service.build_lines(session, party_id, data.lines or [], known)
        service.recalc(order)
    await _commit(session)
    return await _out(session, order_id)


@router.delete("/orders/{order_id}", status_code=204, dependencies=WRITE)
async def delete_order(order_id: uuid.UUID, session: core_api.Session) -> Response:
    """Nur Entwürfe, die nie bestellt waren; sonst stornieren."""
    order = await _load(session, order_id, lock=True)
    if order.status != "draft" or order.number is not None:
        raise _conflict("Nur Entwürfe lassen sich löschen; bestellte Ware stornieren")
    await session.delete(order)
    await _commit(session)
    return Response(status_code=204)


# ---------- Bestellen ----------


def _record(session, order: PurchaseOrder, action: str, summary: str) -> None:
    core_api.record_event(
        session,
        action=f"bestellungen.order.{action}",
        summary=summary,
        entity_type=service.ENTITY,
        entity_id=order.id,
    )


def _ready(order: PurchaseOrder) -> None:
    if not order.lines:
        raise _unprocessable("Die Bestellung hat keine Positionen")


@router.post("/orders/{order_id}/place", response_model=OrderOut, dependencies=WRITE)
async def place_order(order_id: uuid.UUID, data: PlaceIn, session: core_api.Session) -> OrderOut:
    """Als bestellt vermerken, z. B. nach dem Bestellen im Webshop."""
    order = await _load(session, order_id, lock=True)
    if order.status != "draft":
        raise _conflict("Die Bestellung ist schon abgeschickt")
    _ready(order)
    for key in data.model_fields_set & {"supplier_reference", "expected_date"}:
        setattr(order, key, getattr(data, key))
    await service.place(session, order, data.channel)
    how = "im Webshop bestellt" if data.channel == "webshop" else "als bestellt vermerkt"
    _record(session, order, "placed", f"Bestellung {order.number} {how}")
    await _commit(session)
    return await _out(session, order_id)


@router.post("/orders/{order_id}/send", response_model=OrderOut, dependencies=WRITE)
async def send_order(
    order_id: uuid.UUID,
    data: SendIn,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
) -> OrderOut:
    """Per Mail mit PDF bestellen (ein Entwurf wird dabei bestellt) oder erneut senden."""
    order = await _load(session, order_id, lock=True)
    if order.status not in ("draft", *service.OPEN):
        raise _conflict("Gelieferte und stornierte Bestellungen lassen sich nicht senden")
    _ready(order)
    if order.status == "draft":
        await service.place(session, order, "mail")
    try:
        file_id = await service.store_pdf(session, request.app.state.settings, order, auth.user_id)
        await core_api.enqueue_mail(
            session,
            purpose="general",
            to=[str(x) for x in data.to],
            cc=[str(x) for x in data.cc],
            bcc=[auth.email] if data.bcc_me else [],
            # Die Nummer gibt es erst jetzt
            subject=data.subject.replace("{nummer}", order.number or ""),
            body=data.body.replace("{nummer}", order.number or ""),
            party_id=order.party_id,
            created_by=auth.user_id,
            attachments=[file_id],
        )
    except (core_api.DocumentError, core_api.PdfError) as exc:
        await session.rollback()  # gibt auch eine eben vergebene Nummer zurück
        raise _unprocessable(str(exc)) from exc
    except core_api.MailNotConfigured as exc:
        await session.rollback()
        raise _unprocessable(
            "Kein Mailkonto eingerichtet (Einstellungen → E-Mail, Zweck „Allgemein“)"
        ) from exc
    order.sent_at = service.now()
    _record(
        session,
        order,
        "sent",
        f"Bestellung {order.number} an {', '.join(str(x) for x in data.to)} gesendet",
    )
    await _commit(session)
    return await _out(session, order_id)


@router.post("/orders/{order_id}/revise", response_model=OrderOut, dependencies=WRITE)
async def revise_order(order_id: uuid.UUID, session: core_api.Session) -> OrderOut:
    """Abgeschickte Bestellung wieder zum Entwurf machen, solange nichts geliefert ist."""
    order = await _load(session, order_id, lock=True)
    if order.status != "ordered":
        raise _conflict("Nur Bestellungen ohne Lieferung lassen sich wieder öffnen")
    lager = await stock.api(session)
    if lager is not None and any(
        r.status == "draft" for r in await lager.receipts_of_order(session, order.id)
    ):
        raise _conflict("Es gibt schon einen Wareneingang im Entwurf; lösche ihn zuerst")
    order.status = "draft"
    # Das PDF bleibt an der gesendeten Mail; die nächste Fassung bekommt ein neues
    if order.file_id is not None:
        order.revision += 1
        order.file_id = None
    _record(session, order, "revised", f"Bestellung {order.number} wieder geöffnet")
    await _commit(session)
    return await _out(session, order_id)


@router.post("/orders/{order_id}/close", response_model=OrderOut, dependencies=WRITE)
async def close_order(order_id: uuid.UUID, data: ReasonIn, session: core_api.Session) -> OrderOut:
    """Abschließen, obwohl nicht alles da ist: Der Rest kommt nicht mehr."""
    order = await _load(session, order_id, lock=True)
    if order.status not in service.OPEN:
        raise _conflict("Nur offene Bestellungen lassen sich abschließen")
    order.closed_at = service.now()
    order.reason = data.reason
    service.refresh_status(order)
    _record(session, order, "closed", f"Bestellung {order.number} abgeschlossen")
    await _commit(session)
    return await _out(session, order_id)


@router.post("/orders/{order_id}/reopen", response_model=OrderOut, dependencies=WRITE)
async def reopen_order(order_id: uuid.UUID, session: core_api.Session) -> OrderOut:
    """Abschluss von Hand zurücknehmen."""
    order = await _load(session, order_id, lock=True)
    if order.status != "received" or order.closed_at is None:
        raise _conflict("Die Bestellung wurde nicht von Hand abgeschlossen")
    order.closed_at = order.reason = None
    await service.sync(session, order)
    _record(session, order, "reopened", f"Bestellung {order.number} wieder offen")
    await _commit(session)
    return await _out(session, order_id)


@router.post("/orders/{order_id}/cancel", response_model=OrderOut, dependencies=WRITE)
async def cancel_order(order_id: uuid.UUID, data: ReasonIn, session: core_api.Session) -> OrderOut:
    """Stornieren, solange nichts geliefert ist. Der Lieferant erfährt davon nichts."""
    order = await _load(session, order_id, lock=True)
    if order.number is None or order.status not in ("draft", "ordered"):
        raise _conflict("Nur Bestellungen ohne Lieferung lassen sich stornieren")
    order.status = "cancelled"
    order.cancelled_at = service.now()
    order.reason = data.reason
    _record(session, order, "cancelled", f"Bestellung {order.number} storniert")
    await _commit(session)
    return await _out(session, order_id)


# ---------- Lieferung ----------


async def _lager(session):
    lager = await stock.api(session)
    if lager is None:
        raise _conflict("Das Modul Lager ist nicht aktiv")
    return lager


def _placed(order: PurchaseOrder) -> None:
    if order.status not in service.OPEN:
        raise _conflict("Die Bestellung ist nicht offen")


@router.post("/orders/{order_id}/receipt", response_model=LinkIn, dependencies=STOCK_WRITE)
async def create_receipt(
    order_id: uuid.UUID, session: core_api.Session, auth: core_api.Auth
) -> LinkIn:
    """Wareneingang (Entwurf) mit den offenen Mengen anlegen; gibt es schon einen Entwurf,
    diesen nehmen."""
    lager = await _lager(session)
    order = await _load(session, order_id, lock=True)
    _placed(order)
    for r in await lager.receipts_of_order(session, order.id):
        if r.status == "draft":
            return LinkIn(receipt_id=r.id)
    products = await service.products_by_id(session, [x.item_id for x in order.lines if x.item_id])
    items: dict[uuid.UUID, Decimal] = {}
    for x in order.lines:
        if x.item_id in products and x.open > 0:
            items[x.item_id] = items.get(x.item_id, ZERO) + x.open
    if not items:
        raise _conflict("Für das Lager ist nichts mehr offen")
    receipt_id = await lager.create_receipt(
        session,
        party_id=order.party_id,
        order_id=order.id,
        order_number=order.number,
        items=list(items.items()),
        user_id=auth.user_id,
    )
    await _commit(session)
    return LinkIn(receipt_id=receipt_id)


@router.get(
    "/orders/{order_id}/receipt-choices", response_model=list[ReceiptOut], dependencies=READ
)
async def receipt_choices(order_id: uuid.UUID, session: core_api.Session) -> list[ReceiptOut]:
    """Wareneingänge des Lieferanten ohne Bestellung (zum Zuordnen)."""
    lager = await _lager(session)
    order = await _load(session, order_id)
    return [_receipt_out(r) for r in await lager.unlinked_receipts(session, order.party_id)]


@router.post("/orders/{order_id}/receipts", response_model=OrderOut, dependencies=STOCK_WRITE)
async def link_receipt(order_id: uuid.UUID, data: LinkIn, session: core_api.Session) -> OrderOut:
    """Vorhandenen Wareneingang desselben Lieferanten zuordnen."""
    lager = await _lager(session)
    order = await _load(session, order_id, lock=True)
    _placed(order)
    allowed = {r.id for r in await lager.unlinked_receipts(session, order.party_id, limit=1000)}
    if data.receipt_id not in allowed:
        raise _conflict("Dieser Wareneingang lässt sich nicht zuordnen")
    await lager.link_receipt(session, data.receipt_id, order.id, order.number)
    await _commit(session)
    return await _out(session, order_id)


@router.delete(
    "/orders/{order_id}/receipts/{receipt_id}", response_model=OrderOut, dependencies=STOCK_WRITE
)
async def unlink_receipt(
    order_id: uuid.UUID, receipt_id: uuid.UUID, session: core_api.Session
) -> OrderOut:
    """Zuordnung lösen; der Wareneingang bleibt, wie er ist."""
    lager = await _lager(session)
    order = await _load(session, order_id, lock=True)
    if receipt_id not in {r.id for r in await lager.receipts_of_order(session, order.id)}:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Wareneingang nicht gefunden")
    try:
        await lager.link_receipt(session, receipt_id, None, None)
    except ValueError as exc:
        raise _conflict(str(exc)) from exc
    await _commit(session)
    return await _out(session, order_id)


@router.put(
    "/orders/{order_id}/lines/{line_id}/received", response_model=OrderOut, dependencies=WRITE
)
async def set_received(
    order_id: uuid.UUID, line_id: uuid.UUID, data: ReceivedIn, session: core_api.Session
) -> OrderOut:
    """Gelieferte Menge von Hand: freie Positionen, Leistungen oder ohne Modul Lager."""
    order = await _load(session, order_id, lock=True)
    if order.status in ("draft", "cancelled"):
        raise _conflict("Die Bestellung ist nicht bestellt")
    line = next((x for x in order.lines if x.id == line_id), None)
    if line is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Position nicht gefunden")
    if (
        line.item_id is not None
        and await stock.api(session) is not None
        and line.item_id in await service.products_by_id(session, [line.item_id])
    ):
        raise _conflict("Diese Ware kommt über den Wareneingang im Lager")
    line.received_manual = data.quantity
    service.refresh_status(order)
    await _commit(session)
    return await _out(session, order_id)


# ---------- Liste und PDF ----------


def _file(data: bytes, filename: str) -> Response:
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{url_quote(filename)}",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/orders/{order_id}/csv", dependencies=READ)
async def get_csv(order_id: uuid.UUID, session: core_api.Session) -> Response:
    """Positionen als CSV für den Webshop: Artikelnummer, Menge, Bezeichnung, Preis."""
    order = await _load(session, order_id)
    # BOM, damit Excel die Umlaute erkennt
    data = service.order_csv(order).encode("utf-8-sig")
    return _file(data, f"Bestellung_{order.number or 'Entwurf'}.csv")


@router.get("/orders/{order_id}/pdf", dependencies=READ)
async def get_pdf(
    order_id: uuid.UUID, request: Request, session: core_api.Session, auth: core_api.Auth
) -> Response:
    """Verschicktes PDF; ohne Versand der aktuelle Stand (wird nicht aufbewahrt)."""
    order = await _load(session, order_id)
    settings = request.app.state.settings
    if order.file_id is not None:
        info, data = await core_api.read_file(session, settings, order.file_id)
        return _file(data, info.filename)
    try:
        data = await service.render_pdf(session, settings, order, auth.user_id)
    except (core_api.DocumentError, core_api.PdfError) as exc:
        raise _unprocessable(str(exc)) from exc
    return _file(data, f"Bestellung_{order.number or 'Entwurf'}.pdf")


# ---------- Artikelauswahl ----------


@router.get("/items", response_model=list[ItemHit], dependencies=READ)
async def search_items(
    session: core_api.Session,
    q: str = "",
    party_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 15,
) -> list[ItemHit]:
    """Bestellbare Artikel mit Nummer und Preis beim Lieferanten."""
    found = await artikel.search_orderable(session, q, limit=limit)
    offers = await artikel.suppliers_for(session, [i.id for i, _n in found])
    hits = []
    for info, variants in found:
        offer = service.offer_of(offers.get(info.id, []), party_id) if party_id else None
        hits.append(
            ItemHit(
                id=info.id,
                number=info.number,
                name=info.display_name,
                unit=info.unit,
                variants=variants,
                supplier_number=offer.supplier_number if offer else None,
                number_inherited=bool(offer and offer.inherited and offer.supplier_number),
                price_net=service.price_of(info, offer),
            )
        )
    return hits


@router.get("/items/{item_id}/variants", response_model=Variants, dependencies=READ)
async def item_variants(
    item_id: uuid.UUID, session: core_api.Session, party_id: uuid.UUID | None = None
) -> Variants:
    """Varianten eines Grundartikels als Raster (z. B. Farbe × Größe)."""
    base = await artikel.get_item(session, item_id)
    if base is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Artikel nicht gefunden")
    details = [
        d
        for d in await artikel.variants_of(session, item_id)
        if not d.info.archived and d.info.can_order
    ]
    ids = [d.info.id for d in details]
    offers = await artikel.suppliers_for(session, ids)
    lager = await stock.api(session)
    levels = await lager.stock(session, ids) if lager and ids else {}
    axes: list[str] = []
    order: dict[str, dict[str, int]] = {}
    for d in details:
        for (axis, value), position in zip(d.options, d.positions, strict=True):
            if axis not in axes:
                axes.append(axis)
            order.setdefault(axis, {}).setdefault(value, position)
    cells = []
    for d in details:
        chosen = dict(d.options)
        offer = service.offer_of(offers.get(d.info.id, []), party_id) if party_id else None
        level = levels.get(d.info.id)
        cells.append(
            VariantCell(
                id=d.info.id,
                number=d.info.number,
                name=d.info.display_name,
                unit=d.info.unit,
                options=[chosen.get(a, "") for a in axes],
                supplier_number=offer.supplier_number if offer else None,
                number_inherited=bool(offer and offer.inherited and offer.supplier_number),
                price_net=service.price_of(d.info, offer),
                available=level.available if level and level.tracked else None,
            )
        )
    return Variants(
        id=base.id,
        name=base.name,
        axes=axes,
        values=[sorted(order[a], key=lambda v, a=a: (order[a][v], v)) for a in axes],
        items=cells,
    )


# ---------- Bedarf ----------


@router.get("/needs", response_model=list[NeedRow], dependencies=READ)
async def list_needs(session: core_api.Session) -> list[NeedRow]:
    """Was nachbestellt werden muss: unter Mindestbestand oder für Aufträge und Produktion
    reserviert, aber nicht da. Schon Bestelltes ist abgezogen; gedeckte Artikel stehen mit
    Fehlmenge 0 dabei."""
    lager = await stock.api(session)
    if lager is None:
        return []
    found = [n for n in await lager.needs(session) if n.item.can_order]
    choices = await _choices(session, {n.item.id: list(n.suppliers) for n in found})
    rows = [
        NeedRow(
            item_id=n.item.id,
            number=n.item.number,
            name=n.item.display_name,
            unit=n.item.unit,
            stock=n.stock,
            reserved=n.reserved,
            min_stock=n.min_stock,
            ordered=n.on_order.ordered,
            draft=n.on_order.draft,
            missing=n.missing,
            reasons=[
                NeedReason(
                    label=f"{r.kind} {r.number or 'ohne Nummer'}", link=r.link, quantity=r.quantity
                )
                for r in n.reservations
            ],
            suppliers=choices[n.item.id],
        )
        for n in found
    ]
    rows.sort(key=lambda r: (r.missing == 0, r.name, r.number))
    return rows


@router.get(
    "/sales-orders/{order_id}",
    response_model=SalesOrderView,
    dependencies=[*READ, core_api.require("auftraege.read")],
)
async def sales_order(order_id: uuid.UUID, session: core_api.Session) -> SalesOrderView:
    """Tab „Einkauf“ am Auftrag."""
    auftraege = await sales.api(session)
    info = await auftraege.get_order(session, order_id) if auftraege else None
    if info is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Auftrag nicht gefunden")
    needs = await sales.needs(session, info)
    choices = await _choices(session, {n.item.id: list(n.suppliers) for n in needs})
    orders = list(
        await session.scalars(
            select(PurchaseOrder)
            .where(
                PurchaseOrder.id.in_(
                    select(PurchaseOrderLine.order_id).where(
                        PurchaseOrderLine.sales_order_id == order_id
                    )
                )
            )
            .order_by(PurchaseOrder.created_at)
        )
    )
    return SalesOrderView(
        needs=[
            SalesNeedRow(
                item_id=n.item.id,
                number=n.item.number,
                name=n.item.display_name,
                unit=n.item.unit,
                quantity=n.quantity,
                available=n.available,
                ordered=n.ordered,
                missing=n.missing,
                suppliers=choices[n.item.id],
            )
            for n in needs
        ],
        orders=await _list_items(session, orders),
    )


@router.post("/collect", response_model=list[Collected], dependencies=WRITE)
async def collect(
    data: CollectIn, request: Request, session: core_api.Session, auth: core_api.Auth
) -> list[Collected]:
    """Bedarf übernehmen: je Lieferant in den offenen Entwurf, sonst in einen neuen."""
    settings = await _settings(session, request)
    try:
        found = await service.collect(
            session, data.lines, show_prices=settings.show_prices, user_id=auth.user_id
        )
    except ValueError as exc:
        raise _unprocessable(str(exc)) from exc
    names = await core_api.party_names(session, [o.party_id for o, _n in found])
    result = [
        Collected(id=o.id, number=o.number, party_name=names.get(o.party_id, ""), lines=n)
        for o, n in found
    ]
    await _commit(session)
    return result


@router.get(
    "/sales-orders/{order_id}/costs",
    response_model=Costs,
    dependencies=[*READ, core_api.require("auftraege.read")],
)
async def sales_order_costs(order_id: uuid.UUID, session: core_api.Session) -> Costs:
    """Material eines Auftrags: laut Rechnung, sonst laut Bestellung oder Einkaufspreis."""
    auftraege = await sales.api(session)
    info = await auftraege.get_order(session, order_id) if auftraege else None
    if info is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Auftrag nicht gefunden")
    found = await costs.of_sales_order(session, info)
    return Costs(
        gross=found.gross,
        value=found.value,
        material=found.material,
        extras=found.extras,
        total=found.total,
        rest=found.value - found.total,
        estimated=any(r.source != "invoice" for r in found.rows),
        rows=[CostRow(**vars(r)) for r in found.rows],
    )


# ---------- Eingangsrechnungen ----------


async def _invoice(session, invoice_id: uuid.UUID):
    ei = await invoices.api(session)
    if ei is None:
        raise _conflict("Das Modul Eingangsrechnungen ist nicht aktiv")
    info = await ei.get_invoice(session, invoice_id)
    if info is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Eingangsrechnung nicht gefunden")
    return info


def _match_row(r: invoices.Row) -> MatchRow:
    return MatchRow(
        line_id=r.line.id,
        order_id=r.order.id,
        order_number=r.order.number,
        name=r.line.name,
        item_number=r.line.item_number,
        unit=r.line.unit,
        sales_order_number=r.line.sales_order_number,
        ordered=r.line.quantity,
        received=r.line.received,
        charged=r.charged,
        here=r.here,
        price_net=r.line.price_net,
        invoice_price_net=r.unit_net,
        hints=[HintOut.model_validate(h) for h in r.hints],
    )


async def _invoice_view(session, request: Request, info) -> InvoiceView:
    settings = await _settings(session, request)
    bundle = await invoices.load(session, invoice_id=info.id)
    orders = bundle.orders_of(info.id)
    rows = [_match_row(r) for r in invoices.rows_of(bundle, orders, settings, info.id)]
    rest = invoices.rest_of(bundle, info.id) if orders else []
    names = {ln.position: ln.name for ln in info.lines}
    return InvoiceView(
        linkable=info.status != "cancelled",
        orders=[InvoiceOrder.model_validate(o) for o in orders],
        rows=rows,
        rest=[
            RestRow(
                position=r.position,
                name=r.name,
                quantity=r.quantity,
                net=r.net,
                extra=r.extra,
                chosen=r.chosen,
            )
            for r in rest
        ],
        chosen=[
            ChosenRow(position=p, name=names[p])
            for (i, p), target in sorted(bundle.chosen.items(), key=lambda x: x[0][1])
            if i == info.id and target is not None
        ],
        warnings=sum(1 for r in rows if any(h.level == "warn" for h in r.hints))
        + sum(1 for r in rest if not r.extra),
    )


@router.get("/invoices/{invoice_id}", response_model=InvoiceView, dependencies=INVOICE_READ)
async def get_invoice(
    invoice_id: uuid.UUID, request: Request, session: core_api.Session
) -> InvoiceView:
    """Tab „Bestellung“ an der Eingangsrechnung: Zuordnung und Abgleich."""
    return await _invoice_view(session, request, await _invoice(session, invoice_id))


@router.get(
    "/invoices/{invoice_id}/choices", response_model=list[OrderChoice], dependencies=INVOICE_READ
)
async def invoice_choices(
    invoice_id: uuid.UUID, request: Request, session: core_api.Session
) -> list[OrderChoice]:
    """Bestellungen zum Zuordnen; Vorschläge (mit Grund) zuerst. Liest die Belegdateien."""
    info = await _invoice(session, invoice_id)
    if info.status == "cancelled":
        return []
    found = await invoices.choices(session, request.app.state.settings, info)
    return [
        OrderChoice(**InvoiceOrder.model_validate(c.order).model_dump(), reason=c.reason)
        for c in found
    ]


@router.post(
    "/invoices/{invoice_id}/orders", response_model=InvoiceView, dependencies=INVOICE_WRITE
)
async def link_invoice(
    invoice_id: uuid.UUID, data: OrderLinkIn, request: Request, session: core_api.Session
) -> InvoiceView:
    info = await _invoice(session, invoice_id)
    order = await _load(session, data.order_id, lock=True)
    try:
        await invoices.link(session, info, order)
    except ValueError as exc:
        raise _conflict(str(exc)) from exc
    label = info.number or info.supplier_number or "im Entwurf"
    _record(session, order, "invoice_linked", f"Rechnung {label} zu {order.number} zugeordnet")
    await _commit(session)
    return await _invoice_view(session, request, info)


@router.delete(
    "/invoices/{invoice_id}/orders/{order_id}",
    response_model=InvoiceView,
    dependencies=INVOICE_WRITE,
)
async def unlink_invoice(
    invoice_id: uuid.UUID, order_id: uuid.UUID, request: Request, session: core_api.Session
) -> InvoiceView:
    info = await _invoice(session, invoice_id)
    order = await _load(session, order_id, lock=True)
    await invoices.unlink(session, invoice_id, order_id)
    label = info.number or info.supplier_number or "im Entwurf"
    _record(session, order, "invoice_unlinked", f"Rechnung {label} von {order.number} gelöst")
    await _commit(session)
    return await _invoice_view(session, request, info)


@router.put(
    "/invoices/{invoice_id}/lines/{position}",
    response_model=InvoiceView,
    dependencies=INVOICE_WRITE,
)
async def choose_line(
    invoice_id: uuid.UUID,
    position: int,
    data: LineChoiceIn,
    request: Request,
    session: core_api.Session,
) -> InvoiceView:
    """Rechnungsposition von Hand einer Bestellposition zuordnen oder als Nebenkosten zählen."""
    info = await _invoice(session, invoice_id)
    try:
        await invoices.choose(session, info, position, data.order_line_id)
    except ValueError as exc:
        raise _conflict(str(exc)) from exc
    await _commit(session)
    return await _invoice_view(session, request, info)


@router.delete(
    "/invoices/{invoice_id}/lines/{position}",
    response_model=InvoiceView,
    dependencies=INVOICE_WRITE,
)
async def reset_line(
    invoice_id: uuid.UUID, position: int, request: Request, session: core_api.Session
) -> InvoiceView:
    """Wieder automatisch zuordnen."""
    info = await _invoice(session, invoice_id)
    await invoices.reset(session, invoice_id, position)
    await _commit(session)
    return await _invoice_view(session, request, info)


@router.get("/orders/{order_id}/invoices", response_model=OrderInvoices, dependencies=INVOICE_READ)
async def order_invoices(
    order_id: uuid.UUID, request: Request, session: core_api.Session
) -> OrderInvoices:
    """Rechnungen einer Bestellung und was davon berechnet ist."""
    order = await _load(session, order_id)
    bundle = await invoices.load(session, order_ids=[order_id])
    rows = invoices.rows_of(bundle, [order], await _settings(session, request))
    return OrderInvoices(
        invoices=[
            LinkedInvoice(
                id=i.id,
                number=i.number,
                supplier_number=i.supplier_number,
                kind=i.kind,
                status=i.status,
                invoice_date=i.invoice_date,
                total_net=i.total_net,
            )
            for i in bundle.invoices_of(order_id)
        ],
        rows=[_match_row(r) for r in rows],
    )
