"""REST-API des Lagers: /api/lager/…"""

import hashlib
import uuid
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
from urllib.parse import quote as url_quote

from auvo_erp import core_api
from auvo_erp_artikel import public as artikel
from fastapi import APIRouter, File, HTTPException, Query, Request, Response, UploadFile, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from . import counting, invoices, orders, service
from . import reorder as reordering
from .models import (
    LagerInventory,
    LagerInventoryLine,
    LagerMovement,
    LagerOrder,
    LagerReceipt,
)
from .schemas import (
    CancelIn,
    Category,
    CorrectionIn,
    CorrectionList,
    CorrectionOut,
    CorrectionRow,
    CountIn,
    Dashboard,
    InventoryClosed,
    InventoryListItem,
    InventoryOut,
    InventoryStart,
    InvoiceChoice,
    InvoiceLinkIn,
    InvoiceReceipt,
    InvoiceStock,
    InvoiceStockLine,
    ItemStock,
    MovementList,
    MovementOut,
    NewCorrection,
    OrderStock,
    OrderStockLine,
    ReasonKind,
    ReceiptIn,
    ReceiptList,
    ReceiptListItem,
    ReceiptOut,
    RecentReceipt,
    ReorderRow,
    ReservationOut,
    SettingsIn,
    StockFilter,
    StockList,
    StockRow,
    Summary,
    SupplierOffer,
    VariantStock,
)
from .search import matches
from .service import ZERO, Settings

READ = [core_api.require("lager.read")]
WRITE = [core_api.require("lager.write")]
INVENTORY = [core_api.require("lager.inventory")]

router = APIRouter(tags=["Lager"])
CENT = Decimal("0.01")


def _conflict(message: str) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, message)


def _not_found(what: str) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, f"{what} nicht gefunden")


def _invalid(exc: service.Invalid) -> None:
    """Fachlichen Fehler als 422 melden, am Feld, wenn bekannt."""
    core_api.raise_errors([(exc.field or ("body",), str(exc))])


async def _commit(session) -> None:
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        text = str(exc.orig)
        if "uq_lager_receipts_number" in text:
            raise _conflict(
                "Nummer ist bereits vergeben (Startwert unter System → Nummernkreise prüfen)"
            ) from exc
        if "uq_lager_inventories_open" in text:
            raise _conflict("Es läuft schon eine Inventur") from exc
        if "uq_lager_movements_reverses" in text:
            raise _conflict("Die Umbuchung ist schon storniert") from exc
        raise


def _download(data: bytes, filename: str) -> Response:
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{url_quote(filename)}",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


async def _party_names(session, ids) -> dict[uuid.UUID, str]:
    names = {}
    for party_id in {i for i in ids if i is not None}:
        party = await core_api.get_party(session, party_id)
        if party is not None:
            names[party_id] = party.display_name
    return names


# ---------- Bestand ----------


def _row(
    info: artikel.ItemInfo,
    config: dict[uuid.UUID, Settings],
    stock: dict[uuid.UUID, Decimal],
    reserved: dict[uuid.UUID, Decimal] | None = None,
) -> StockRow:
    c = config.get(info.id, Settings())
    amount = stock.get(info.id, ZERO)
    held = (reserved or {}).get(info.id, ZERO) if c.tracked else ZERO
    price = info.purchase_price_net
    value = (amount * price).quantize(CENT) if price is not None and amount > 0 else None
    return StockRow(
        item_id=info.id,
        number=info.number,
        name=info.display_name,
        parent_id=info.parent_id,
        category_id=info.category_id,
        unit=info.unit,
        archived=info.archived,
        tracked=c.tracked,
        stock=amount,
        reserved=held,
        available=amount - held,
        min_stock=c.min_stock,
        bin=c.bin,
        purchase_price_net=price,
        value=value,
    )


def _below(
    config: dict[uuid.UUID, Settings],
    stock: dict[uuid.UUID, Decimal],
    reserved: dict[uuid.UUID, Decimal],
) -> list[uuid.UUID]:
    """Unter Mindestbestand, gemessen am verfügbaren Bestand (Bestand − reserviert)."""
    return [
        i
        for i, c in config.items()
        if c.tracked
        and c.min_stock is not None
        and stock.get(i, ZERO) - reserved.get(i, ZERO) < c.min_stock
    ]


async def _reserved(session, item_ids=None) -> dict[uuid.UUID, Decimal]:
    return orders.reserved_sum(await orders.reservations(session, item_ids))


def _negative(
    config: dict[uuid.UUID, Settings], stock: dict[uuid.UUID, Decimal]
) -> list[uuid.UUID]:
    return [i for i, s in stock.items() if s < 0 and config.get(i, Settings()).tracked]


@router.get("/categories", response_model=list[Category], dependencies=READ)
async def categories(session: core_api.Session) -> list[Category]:
    """Warengruppen aus dem Modul Artikel (für Filter und Inventur), ohne
    Dienstleistungsgruppen."""
    return [Category(id=c.id, name=c.name) for c in await artikel.categories(session, "product")]


@router.get("/stock", response_model=StockList, dependencies=READ)
async def stock_list(
    session: core_api.Session,
    q: str = "",
    category_id: uuid.UUID | None = None,
    filter: StockFilter = "all",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> StockList:
    """Lagerfähige Artikel mit Bestand. Filter: unter Mindestbestand, negativ, nicht geführt."""
    config = await service.settings_of(session)
    if filter == "all":
        items, total = await artikel.list_products(
            session, q=q, category_id=category_id, limit=limit, offset=offset
        )
        stock = await service.stock_of(session, [i.id for i in items])
        reserved = await _reserved(session, [i.id for i in items])
    else:
        stock = await service.all_stock(session)
        reserved = await _reserved(session)
        if filter == "below":
            ids = _below(config, stock, reserved)
        elif filter == "negative":
            ids = _negative(config, stock)
        else:
            ids = [i for i, c in config.items() if not c.tracked]
        if not ids:
            return StockList(total=0, items=[])
        items, total = await artikel.list_products(
            session, q=q, category_id=category_id, ids=ids, limit=limit, offset=offset
        )
    return StockList(total=total, items=[_row(i, config, stock, reserved) for i in items])


class ListStock(BaseModel):
    """Bestand eines Artikels für die Spalten in der Artikelliste."""

    tracked: bool
    stock: Decimal
    available: Decimal
    low: bool = False  # verfügbar unter Mindestbestand oder Bestand negativ
    variants: int = 0  # Grundartikel: Summe über so viele Varianten


@router.get("/stock/items", response_model=dict[uuid.UUID, ListStock], dependencies=READ)
async def stock_for_items(
    session: core_api.Session,
    ids: Annotated[list[uuid.UUID], Query(max_length=200)],
) -> dict[uuid.UUID, ListStock]:
    """Bestand und verfügbar je Artikel (Grundartikel: Summe der Varianten); Leistungen fehlen."""
    wanted = list(dict.fromkeys(ids))
    infos = await service.products_by_id(session, wanted)
    members: dict[uuid.UUID, list[artikel.ItemInfo]] = {}
    for item_id in wanted:
        if item_id in infos:
            members[item_id] = [infos[item_id]]
        else:  # Grundartikel mit Varianten oder Leistung (dann ohne Varianten)
            variants = await service.variants_of(session, item_id)
            if variants:
                members[item_id] = variants
    all_ids = [v.id for vs in members.values() for v in vs]
    config = await service.settings_of(session, all_ids)
    stock = await service.stock_of(session, all_ids)
    reserved = await _reserved(session, all_ids)
    low = set(_below(config, stock, reserved)) | set(_negative(config, stock))
    out: dict[uuid.UUID, ListStock] = {}
    for item_id, items in members.items():
        tracked = [v for v in items if config.get(v.id, Settings()).tracked]
        amount = sum((stock.get(v.id, ZERO) for v in tracked), ZERO)
        held = sum((reserved.get(v.id, ZERO) for v in tracked), ZERO)
        out[item_id] = ListStock(
            tracked=bool(tracked),
            stock=amount,
            available=amount - held,
            low=any(v.id in low for v in tracked),
            variants=len(items) if items[0].id != item_id else 0,
        )
    return out


async def _summary(session) -> Summary:
    config = await service.settings_of(session)
    stock = await service.all_stock(session)
    reserved = await _reserved(session)
    _all, product_count = await artikel.list_products(session, limit=1)
    untracked = [i for i, c in config.items() if not c.tracked]
    untracked_count = 0
    if untracked:
        _x, untracked_count = await artikel.list_products(session, ids=untracked, limit=1)
    active = await service.products_by_id(
        session, _below(config, stock, reserved) + _negative(config, stock), include_archived=False
    )
    below = [i for i in _below(config, stock, reserved) if i in active]
    negative = [i for i in _negative(config, stock) if i in active]
    positive = [i for i, s in stock.items() if s > 0 and config.get(i, Settings()).tracked]
    infos = await service.products_by_id(session, positive)
    value = ZERO
    without_price = 0
    for item_id in positive:
        info = infos.get(item_id)
        if info is None:
            continue  # inzwischen Leistung oder Grundartikel mit Varianten
        if info.purchase_price_net is None:
            without_price += 1
        else:
            value += stock[item_id] * info.purchase_price_net
    return Summary(
        tracked_count=product_count - untracked_count,
        below_count=len(below),
        negative_count=len(negative),
        value=value.quantize(CENT),
        without_price=without_price,
    )


@router.get("/summary", response_model=Summary, dependencies=READ)
async def summary(session: core_api.Session) -> Summary:
    """Kennzahlen: geführte Artikel, unter Mindestbestand, negativ, Lagerwert."""
    return await _summary(session)


async def _movements(session, item_ids: list[uuid.UUID], limit: int, offset: int):
    where = LagerMovement.item_id.in_(item_ids)
    total = await session.scalar(select(func.count()).select_from(LagerMovement).where(where))
    rows = await session.scalars(
        select(LagerMovement)
        .where(where)
        .order_by(LagerMovement.created_at.desc(), LagerMovement.id)
        .limit(limit)
        .offset(offset)
    )
    return total or 0, [MovementOut.model_validate(m) for m in rows]


@router.get("/items/{item_id}", response_model=ItemStock, dependencies=READ)
async def item_stock(item_id: uuid.UUID, session: core_api.Session) -> ItemStock:
    """Lagerangaben eines Artikels für die Karte auf der Artikelseite; bei einem Grundartikel
    mit Varianten je Variante."""
    info = await artikel.get_item(session, item_id)
    if info is None:
        raise _not_found("Artikel")
    empty = dict(tracked=False, stock=ZERO, min_stock=None, bin=None, note=None)
    if info.kind != "product":
        return ItemStock(
            item_id=item_id, kind="service", unit=info.unit, variants=[], movements=[], **empty
        )
    variants = await service.variants_of(session, item_id) if info.parent_id is None else []
    ids = [v.id for v in variants] or [item_id]
    config = await service.settings_of(session, ids)
    stock = await service.stock_of(session, ids)
    found = await orders.reservations(session, ids)
    reserved = {
        i: s for i, s in orders.reserved_sum(found).items() if config.get(i, Settings()).tracked
    }
    extra = dict(
        reservations=[
            ReservationOut(
                order_id=r.order_id,
                number=r.number,
                delivery_date=r.delivery_date,
                item_id=i,
                quantity=r.quantity,
                kind=r.kind,
                link=r.link,
            )
            for i, rs in found.items()
            if i in reserved
            for r in rs
        ],
        # Reservierungen möglich: Aufträge oder seit 0.48 eine andere Quelle (Produktion)
        orders_installed=await orders.api(session) is not None
        or await orders.sources_active(session),
    )
    extra["reservations"].sort(key=lambda r: (r.delivery_date is None, r.delivery_date))
    _total, movements = await _movements(session, ids, 10, 0)
    if variants:
        rows = [
            VariantStock(
                item_id=v.id,
                number=v.number,
                name=v.display_name,
                variant_label=v.variant_label,
                tracked=config.get(v.id, Settings()).tracked,
                stock=stock[v.id],
                reserved=reserved.get(v.id, ZERO),
                available=stock[v.id] - reserved.get(v.id, ZERO),
                min_stock=config.get(v.id, Settings()).min_stock,
                bin=config.get(v.id, Settings()).bin,
            )
            for v in variants
        ]
        return ItemStock(
            item_id=item_id,
            kind="variants",
            unit=info.unit,
            tracked=any(r.tracked for r in rows),
            stock=sum((r.stock for r in rows), ZERO),
            reserved=sum((r.reserved for r in rows), ZERO),
            available=sum((r.available for r in rows), ZERO),
            min_stock=None,
            bin=None,
            note=None,
            variants=rows,
            movements=movements,
            **extra,
        )
    c = config.get(item_id, Settings())
    return ItemStock(
        item_id=item_id,
        kind="single",
        unit=info.unit,
        tracked=c.tracked,
        stock=stock[item_id],
        reserved=reserved.get(item_id, ZERO),
        available=stock[item_id] - reserved.get(item_id, ZERO),
        min_stock=c.min_stock,
        bin=c.bin,
        note=c.note,
        variants=[],
        movements=movements,
        **extra,
    )


@router.put("/items/{item_id}", response_model=ItemStock, dependencies=WRITE)
async def save_item(item_id: uuid.UUID, body: SettingsIn, session: core_api.Session) -> ItemStock:
    """Lagerangaben ändern: geführt, Mindestbestand, Lagerplatz, Notiz."""
    try:
        await service.save_settings(
            session,
            item_id,
            tracked=body.tracked,
            min_stock=body.min_stock,
            bin=body.bin,
            note=body.note,
        )
    except LookupError as exc:
        raise _not_found("Artikel") from exc
    except service.Invalid as exc:
        _invalid(exc)
    await _commit(session)
    return await item_stock(item_id, session)


@router.get("/items/{item_id}/movements", response_model=MovementList, dependencies=READ)
async def item_movements(
    item_id: uuid.UUID,
    session: core_api.Session,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> MovementList:
    """Bewegungen eines Artikels (bei einem Grundartikel die aller Varianten), neueste zuerst."""
    variants = await service.variants_of(session, item_id)
    total, items = await _movements(session, [v.id for v in variants] or [item_id], limit, offset)
    return MovementList(total=total, items=items)


@router.post(
    "/items/{item_id}/corrections",
    response_model=CorrectionOut,
    status_code=201,
    dependencies=WRITE,
)
async def correct(
    item_id: uuid.UUID, body: CorrectionIn, session: core_api.Session, auth: core_api.Auth
) -> CorrectionOut:
    """Korrektur buchen (Menge mit Vorzeichen, Grund Pflicht). Negativer Bestand ist erlaubt
    und kommt als Warnung zurück."""
    try:
        movement, stock, warnings = await service.correct(
            session,
            item_id,
            quantity=body.quantity,
            reason=body.reason,
            reason_kind=body.reason_kind,
            movement_date=body.movement_date,
            user_id=auth.user_id,
        )
    except LookupError as exc:
        raise _not_found("Artikel") from exc
    except service.Invalid as exc:
        _invalid(exc)
    out = MovementOut.model_validate(movement)
    await _commit(session)
    return CorrectionOut(movement=out, stock=stock, warnings=warnings)


# ---------- Umbuchungen (seit 0.6) ----------


@router.get("/corrections", response_model=CorrectionList, dependencies=READ)
async def list_corrections(
    session: core_api.Session,
    q: str = "",
    reason_kind: ReasonKind | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> CorrectionList:
    """Umbuchungen von Hand über alle Artikel, neueste zuerst. Filter: Artikel (Nummer,
    Bezeichnung, EAN), Grund, Zeitraum."""
    conditions = [LagerMovement.kind == "correction"]
    if q.strip():
        hits, _ = await artikel.list_products(session, q=q, include_archived=True, limit=500)
        conditions.append(LagerMovement.item_id.in_([h.id for h in hits]))
    if reason_kind:
        conditions.append(LagerMovement.reason_kind == reason_kind)
    if date_from:
        conditions.append(LagerMovement.movement_date >= date_from)
    if date_to:
        conditions.append(LagerMovement.movement_date <= date_to)
    total = await session.scalar(select(func.count()).select_from(LagerMovement).where(*conditions))
    rows = list(
        await session.scalars(
            select(LagerMovement)
            .where(*conditions)
            .order_by(
                LagerMovement.movement_date.desc(),
                LagerMovement.created_at.desc(),
                LagerMovement.id,
            )
            .limit(limit)
            .offset(offset)
        )
    )
    ids = [m.id for m in rows]
    reversed_ids = set(
        await session.scalars(
            select(LagerMovement.reverses_id).where(LagerMovement.reverses_id.in_(ids))
        )
    )
    infos, _ = await artikel.list_products(
        session, ids={m.item_id for m in rows}, include_archived=True, limit=500
    )
    items = {i.id: i for i in infos}
    names = await core_api.user_names(session, [m.created_by for m in rows])
    out = []
    for m in rows:
        info = items.get(m.item_id)
        out.append(
            CorrectionRow(
                id=m.id,
                item_id=m.item_id,
                parent_id=info.parent_id if info else None,
                number=info.number if info else None,
                name=info.display_name if info else None,
                unit=info.unit if info else None,
                quantity=m.quantity,
                movement_date=m.movement_date,
                reason_kind=m.reason_kind or "correction",
                reason=m.reason,
                created_by_name=names.get(m.created_by),
                created_at=m.created_at,
                reverses_id=m.reverses_id,
                reversed=m.id in reversed_ids,
            )
        )
    return CorrectionList(total=total or 0, items=out)


@router.post("/corrections", response_model=CorrectionOut, status_code=201, dependencies=WRITE)
async def create_correction(
    body: NewCorrection, session: core_api.Session, auth: core_api.Auth
) -> CorrectionOut:
    """Umbuchung aus der Liste: wie die Korrektur auf der Artikelseite."""
    return await correct(body.item_id, body, session, auth)


@router.post(
    "/corrections/{movement_id}/reverse",
    response_model=CorrectionOut,
    status_code=201,
    dependencies=WRITE,
)
async def reverse_correction(
    movement_id: uuid.UUID, session: core_api.Session, auth: core_api.Auth
) -> CorrectionOut:
    """Umbuchung stornieren (Gegenbuchung mit heutigem Datum)."""
    try:
        movement, stock, warnings = await service.reverse(session, movement_id, auth.user_id)
    except LookupError as exc:
        raise _not_found("Umbuchung") from exc
    except service.Invalid as exc:
        _invalid(exc)
    out = MovementOut.model_validate(movement)
    await _commit(session)
    return CorrectionOut(movement=out, stock=stock, warnings=warnings)


# ---------- Wareneingang ----------


async def _receipt(session, receipt_id: uuid.UUID) -> LagerReceipt:
    receipt = await session.get(LagerReceipt, receipt_id)
    if receipt is None:
        raise _not_found("Wareneingang")
    return receipt


async def _receipt_out(session, receipt_id: uuid.UUID, warnings=()) -> ReceiptOut:
    session.expire_all()
    receipt = await _receipt(session, receipt_id)
    names = await _party_names(session, [receipt.party_id])
    return ReceiptOut.model_validate(receipt).model_copy(
        update={
            "party_name": names.get(receipt.party_id),
            "warnings": list(warnings),
            "invoice_hints": await invoices.deviations(session, receipt),
            "invoices_enabled": await invoices.api(session) is not None,
        }
    )


async def _check_party(session, party_id: uuid.UUID | None) -> None:
    if party_id is not None and await core_api.get_party(session, party_id) is None:
        core_api.raise_errors([(("body", "party_id"), "Lieferant nicht gefunden")])


def _lines(body: ReceiptIn) -> list[service.LineData]:
    return [service.LineData(x.item_id, x.quantity, x.note) for x in body.lines]


async def _link(session, receipt: LagerReceipt, invoice_id: uuid.UUID | None) -> None:
    """Eingangsrechnung verknüpfen oder lösen (Fehler an `body.invoice_id`)."""
    if invoice_id is None:
        receipt.invoice_id = None
        receipt.invoice_number = None
        return
    try:
        info = await invoices.check_link(session, invoice_id, receipt.party_id)
    except ValueError as exc:
        core_api.raise_errors([(("body", "invoice_id"), str(exc))])
    receipt.invoice_id = info.id
    receipt.invoice_number = info.number


def _apply(receipt: LagerReceipt, body: ReceiptIn) -> None:
    receipt.party_id = body.party_id
    receipt.receipt_date = body.receipt_date
    receipt.delivery_note = (body.delivery_note or "").strip() or None
    receipt.note = (body.note or "").strip() or None


@router.get("/receipts", response_model=ReceiptList, dependencies=READ)
async def list_receipts(
    session: core_api.Session,
    q: str = "",
    status_filter: Annotated[
        Literal["draft", "booked", "cancelled"] | None, Query(alias="status")
    ] = None,
    party_id: uuid.UUID | None = None,
    without_invoice: bool = False,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ReceiptList:
    stmt = select(LagerReceipt)
    if status_filter:
        stmt = stmt.where(LagerReceipt.status == status_filter)
    if party_id:
        stmt = stmt.where(LagerReceipt.party_id == party_id)
    if without_invoice:
        stmt = stmt.where(LagerReceipt.invoice_id.is_(None))
    if q.strip():
        stmt = stmt.where(await matches(session, q))
    total = await session.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = (
        await session.scalars(
            stmt.order_by(LagerReceipt.receipt_date.desc(), LagerReceipt.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    names = await _party_names(session, [r.party_id for r in rows])
    return ReceiptList(
        total=total or 0,
        items=[
            ReceiptListItem(
                id=r.id,
                number=r.number,
                status=r.status,
                party_id=r.party_id,
                party_name=names.get(r.party_id),
                receipt_date=r.receipt_date,
                delivery_note=r.delivery_note,
                invoice_id=r.invoice_id,
                invoice_number=r.invoice_number,
                purchase_order_id=r.purchase_order_id,
                purchase_order_number=r.purchase_order_number,
                line_count=len(r.lines),
                quantity=sum((x.quantity for x in r.lines), ZERO),
                has_file=r.file_id is not None,
            )
            for r in rows
        ],
    )


@router.post("/receipts", response_model=ReceiptOut, status_code=201, dependencies=WRITE)
async def create_receipt(
    body: ReceiptIn, session: core_api.Session, auth: core_api.Auth
) -> ReceiptOut:
    """Wareneingang als Entwurf anlegen."""
    await _check_party(session, body.party_id)
    receipt = LagerReceipt(created_by=auth.user_id, lines=[])
    _apply(receipt, body)
    await _link(session, receipt, body.invoice_id)
    session.add(receipt)
    await service.set_lines(session, receipt, _lines(body))
    receipt_id = receipt.id
    await _commit(session)
    return await _receipt_out(session, receipt_id)


@router.get("/receipts/{receipt_id}", response_model=ReceiptOut, dependencies=READ)
async def get_receipt(receipt_id: uuid.UUID, session: core_api.Session) -> ReceiptOut:
    return await _receipt_out(session, receipt_id)


@router.put("/receipts/{receipt_id}", response_model=ReceiptOut, dependencies=WRITE)
async def update_receipt(
    receipt_id: uuid.UUID, body: ReceiptIn, session: core_api.Session
) -> ReceiptOut:
    """Entwurf ändern (Kopf und alle Positionen)."""
    receipt = await _receipt(session, receipt_id)
    try:
        service.ensure_draft(receipt)
    except service.Conflict as exc:
        raise _conflict(str(exc)) from exc
    await _check_party(session, body.party_id)
    _apply(receipt, body)
    await _link(session, receipt, body.invoice_id)
    await service.set_lines(session, receipt, _lines(body))
    await _commit(session)
    return await _receipt_out(session, receipt_id)


@router.put("/receipts/{receipt_id}/invoice", response_model=ReceiptOut, dependencies=WRITE)
async def link_invoice(
    receipt_id: uuid.UUID, body: InvoiceLinkIn, session: core_api.Session
) -> ReceiptOut:
    """Eingangsrechnung verknüpfen oder lösen, auch nach dem Buchen (ändert keinen Bestand)."""
    receipt = await _receipt(session, receipt_id)
    if receipt.status == "cancelled":
        raise _conflict("Ein stornierter Wareneingang lässt sich nicht mehr verknüpfen")
    await _link(session, receipt, body.invoice_id)
    await _commit(session)
    return await _receipt_out(session, receipt_id)


@router.delete("/receipts/{receipt_id}", status_code=204, dependencies=WRITE)
async def delete_receipt(receipt_id: uuid.UUID, session: core_api.Session) -> Response:
    """Entwurf löschen (samt Scan). Gebuchte Wareneingänge werden storniert."""
    receipt = await _receipt(session, receipt_id)
    try:
        await service.delete_receipt(session, receipt)
    except service.Conflict as exc:
        raise _conflict(str(exc)) from exc
    await _commit(session)
    return Response(status_code=204)


@router.post("/receipts/{receipt_id}/book", response_model=ReceiptOut, dependencies=WRITE)
async def book_receipt(
    receipt_id: uuid.UUID, session: core_api.Session, auth: core_api.Auth
) -> ReceiptOut:
    """Buchen: Nummer vergeben, Zugänge je Position. Danach unveränderbar."""
    receipt = await _receipt(session, receipt_id)
    try:
        await service.book_receipt(session, receipt, auth.user_id)
    except service.Conflict as exc:
        raise _conflict(str(exc)) from exc
    except service.Invalid as exc:
        await session.rollback()
        _invalid(exc)
    await _commit(session)
    return await _receipt_out(session, receipt_id)


@router.post("/receipts/{receipt_id}/cancel", response_model=ReceiptOut, dependencies=WRITE)
async def cancel_receipt(
    receipt_id: uuid.UUID, body: CancelIn, session: core_api.Session, auth: core_api.Auth
) -> ReceiptOut:
    """Stornieren: Gegenbuchung je Position; Warnung, wenn ein Bestand dadurch negativ wird."""
    receipt = await _receipt(session, receipt_id)
    try:
        warnings = await service.cancel_receipt(session, receipt, body.reason, auth.user_id)
    except service.Conflict as exc:
        raise _conflict(str(exc)) from exc
    except service.Invalid as exc:
        _invalid(exc)
    await _commit(session)
    return await _receipt_out(session, receipt_id, warnings)


@router.post(
    "/receipts/{receipt_id}/file", response_model=ReceiptOut, status_code=201, dependencies=WRITE
)
async def upload_scan(
    receipt_id: uuid.UUID,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
    file: Annotated[UploadFile, File()],
) -> ReceiptOut:
    """Scan des Lieferscheins (PDF, PNG, JPEG; höchstens 20 MB)."""
    receipt = await _receipt(session, receipt_id)
    data = await file.read(service.MAX_FILE_SIZE + 1)
    try:
        await service.attach_scan(
            session,
            request.app.state.settings,
            receipt,
            filename=file.filename or "lieferschein",
            data=data,
            user_id=auth.user_id,
        )
    except service.Conflict as exc:
        await session.rollback()
        raise _conflict(str(exc)) from exc
    except service.Invalid as exc:
        await session.rollback()
        _invalid(exc)
    await _commit(session)
    return await _receipt_out(session, receipt_id)


@router.get("/receipts/{receipt_id}/file", dependencies=READ)
async def download_scan(
    receipt_id: uuid.UUID, request: Request, session: core_api.Session
) -> Response:
    receipt = await _receipt(session, receipt_id)
    if receipt.file_id is None:
        raise _not_found("Scan")
    _meta, data = await core_api.read_file(session, request.app.state.settings, receipt.file_id)
    if receipt.file_sha256 and hashlib.sha256(data).hexdigest() != receipt.file_sha256:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "Prüfsumme der aufbewahrten Datei stimmt nicht; bitte die Verwaltung informieren",
        )
    return _download(data, receipt.file_name or "lieferschein")


@router.delete("/receipts/{receipt_id}/file", response_model=ReceiptOut, dependencies=WRITE)
async def delete_scan(receipt_id: uuid.UUID, session: core_api.Session) -> ReceiptOut:
    receipt = await _receipt(session, receipt_id)
    try:
        await service.remove_scan(session, receipt)
    except service.Conflict as exc:
        raise _conflict(str(exc)) from exc
    await _commit(session)
    return await _receipt_out(session, receipt_id)


# ---------- Eingangsrechnungen (seit 0.3) ----------


async def _invoice(session, invoice_id: uuid.UUID):
    ei = await invoices.api(session)
    info = await ei.get_invoice(session, invoice_id) if ei else None
    if info is None:
        raise _not_found("Eingangsrechnung")
    return info


@router.get("/invoices", response_model=list[InvoiceChoice], dependencies=READ)
async def invoice_choices(party_id: uuid.UUID, session: core_api.Session) -> list[InvoiceChoice]:
    """Gebuchte Rechnungen eines Lieferanten zur Auswahl (leer ohne Eingangsrechnungen)."""
    ei = await invoices.api(session)
    if ei is None:
        return []
    return [
        InvoiceChoice(
            id=i.id,
            number=i.number,
            supplier_number=i.supplier_number,
            invoice_date=i.invoice_date,
            total_gross=i.total_gross,
        )
        for i in await ei.booked_invoices(session, party_id)
    ]


@router.get("/invoices/{invoice_id}", response_model=InvoiceStock, dependencies=READ)
async def invoice_stock(invoice_id: uuid.UUID, session: core_api.Session) -> InvoiceStock:
    """Karte „Lager“ an einer Eingangsrechnung."""
    info = await _invoice(session, invoice_id)
    comp = await invoices.compare(session, info)
    receipts = (
        await session.scalars(
            select(LagerReceipt)
            .where(LagerReceipt.invoice_id == invoice_id)
            .order_by(LagerReceipt.receipt_date, LagerReceipt.created_at)
        )
    ).all()
    ids = list(comp.invoiced) + [i for i in comp.received if i not in comp.invoiced]
    missing = [i for i in ids if i not in comp.names]
    for item_id, item in (await service.products_by_id(session, missing)).items():
        comp.names[item_id] = (item.number, item.display_name)
    return InvoiceStock(
        invoice_id=info.id,
        number=info.number,
        party_id=info.party_id,
        linkable=invoices.linkable(info),
        lines=[
            InvoiceStockLine(
                item_id=i,
                item_number=comp.names.get(i, ("?", ""))[0],
                item_name=comp.names.get(i, ("?", ""))[1],
                invoiced=service.qty(comp.invoiced.get(i, ZERO)),
                received=service.qty(comp.received.get(i, ZERO)),
                open=service.qty(comp.open_of(i)),
            )
            for i in ids
        ],
        hints=comp.hints,
        receipts=[
            InvoiceReceipt(
                id=r.id,
                number=r.number,
                status=r.status,
                receipt_date=r.receipt_date,
                delivery_note=r.delivery_note,
            )
            for r in receipts
        ],
    )


@router.post(
    "/invoices/{invoice_id}/receipt",
    response_model=ReceiptOut,
    status_code=201,
    dependencies=WRITE,
)
async def receipt_from_invoice(
    invoice_id: uuid.UUID, session: core_api.Session, auth: core_api.Auth
) -> ReceiptOut:
    """Wareneingang als Entwurf mit den offenen Mengen der Rechnung anlegen."""
    info = await _invoice(session, invoice_id)
    if not invoices.linkable(info):
        raise _conflict("Nur gebuchte, nicht stornierte Rechnungen lassen sich verknüpfen")
    comp = await invoices.compare(session, info)
    lines = [service.LineData(i, comp.open_of(i)) for i in comp.invoiced if comp.open_of(i) > 0]
    if not lines:
        raise _conflict("Aus dieser Rechnung ist nichts mehr offen")
    receipt = LagerReceipt(
        created_by=auth.user_id,
        lines=[],
        party_id=info.party_id,
        receipt_date=service.today(),
        invoice_id=info.id,
        invoice_number=info.number,
    )
    session.add(receipt)
    await service.set_lines(session, receipt, lines)
    receipt_id = receipt.id
    await _commit(session)
    return await _receipt_out(session, receipt_id)


# ---------- Inventur ----------


async def _inventory(session, inventory_id: uuid.UUID) -> LagerInventory:
    inv = await session.get(LagerInventory, inventory_id)
    if inv is None:
        raise _not_found("Inventur")
    return inv


async def _inventory_out(session, inventory_id: uuid.UUID) -> InventoryOut:
    session.expire_all()
    return InventoryOut.model_validate(await _inventory(session, inventory_id))


@router.get("/inventories", response_model=list[InventoryListItem], dependencies=READ)
async def list_inventories(session: core_api.Session) -> list[InventoryListItem]:
    rows = await session.scalars(
        select(LagerInventory).order_by(LagerInventory.started_at.desc()).limit(100)
    )
    return [
        InventoryListItem(
            id=i.id,
            status=i.status,
            category_name=i.category_name,
            count_date=i.count_date,
            started_at=i.started_at,
            closed_at=i.closed_at,
            line_count=len(i.lines),
            counted_count=sum(1 for x in i.lines if x.counted is not None),
            booked_count=sum(1 for x in i.lines if x.booked),
        )
        for i in rows
    ]


@router.post("/inventories", response_model=InventoryOut, status_code=201, dependencies=WRITE)
async def start_inventory(
    body: InventoryStart, session: core_api.Session, auth: core_api.Auth
) -> InventoryOut:
    """Inventur starten: Soll aller geführten Artikel (oder einer Warengruppe) festhalten."""
    try:
        inv = await service.start_inventory(
            session,
            category_id=body.category_id,
            count_date=body.count_date,
            note=body.note,
            user_id=auth.user_id,
        )
    except service.Conflict as exc:
        raise _conflict(str(exc)) from exc
    except service.Invalid as exc:
        _invalid(exc)
    inventory_id = inv.id
    await _commit(session)
    return await _inventory_out(session, inventory_id)


@router.get("/inventories/{inventory_id}", response_model=InventoryOut, dependencies=READ)
async def get_inventory(inventory_id: uuid.UUID, session: core_api.Session) -> InventoryOut:
    return await _inventory_out(session, inventory_id)


@router.put(
    "/inventories/{inventory_id}/lines/{line_id}",
    response_model=InventoryOut,
    dependencies=WRITE,
)
async def count_line(
    inventory_id: uuid.UUID,
    line_id: uuid.UUID,
    body: CountIn,
    session: core_api.Session,
    auth: core_api.Auth,
) -> InventoryOut:
    """Gezählte Menge eintragen (`null` = noch nicht gezählt)."""
    inv = await _inventory(session, inventory_id)
    line = await session.get(LagerInventoryLine, line_id)
    if line is None or line.inventory_id != inv.id:
        raise _not_found("Position")
    try:
        service.count_line(inv, line, body.counted, auth.user_id)
    except service.Conflict as exc:
        raise _conflict(str(exc)) from exc
    except service.Invalid as exc:
        _invalid(exc)
    await _commit(session)
    return await _inventory_out(session, inventory_id)


@router.post(
    "/inventories/{inventory_id}/close", response_model=InventoryClosed, dependencies=INVENTORY
)
async def close_inventory(
    inventory_id: uuid.UUID, session: core_api.Session, auth: core_api.Auth
) -> InventoryClosed:
    """Abschließen: Differenz zwischen Gezähltem und dem Bestand von jetzt buchen."""
    inv = await _inventory(session, inventory_id)
    try:
        booked, not_counted = await service.close_inventory(session, inv, auth.user_id)
    except service.Conflict as exc:
        raise _conflict(str(exc)) from exc
    except service.Invalid as exc:
        _invalid(exc)
    await _commit(session)
    return InventoryClosed(
        inventory=await _inventory_out(session, inventory_id),
        booked=booked,
        not_counted=not_counted,
    )


@router.delete("/inventories/{inventory_id}", status_code=204, dependencies=INVENTORY)
async def discard_inventory(inventory_id: uuid.UUID, session: core_api.Session) -> Response:
    """Offene Inventur verwerfen (nichts wird gebucht)."""
    inv = await _inventory(session, inventory_id)
    try:
        service.ensure_open(inv)
    except service.Conflict as exc:
        raise _conflict(str(exc)) from exc
    await session.delete(inv)
    await _commit(session)
    return Response(status_code=204)


@router.get("/inventories/{inventory_id}/list.csv", dependencies=READ)
async def inventory_csv(
    inventory_id: uuid.UUID, session: core_api.Session, expected: bool = False
) -> Response:
    """Zählliste als CSV; `expected=true` mit Sollbestand."""
    inv = await _inventory(session, inventory_id)
    text = counting.count_csv(inv, expected=expected)
    return _download(("﻿" + text).encode("utf-8"), f"Zaehlliste-{inv.count_date}.csv")


@router.get("/inventories/{inventory_id}/list.pdf", dependencies=READ)
async def inventory_pdf(
    inventory_id: uuid.UUID,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
    expected: bool = False,
) -> Response:
    """Zählliste als PDF (Vorlage unter System → Dokumentvorlagen änderbar)."""
    inv = await _inventory(session, inventory_id)
    try:
        data = await counting.count_pdf(
            session, request.app.state.settings, inv, expected=expected, user_id=auth.user_id
        )
    except (core_api.DocumentError, core_api.PdfError) as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    return _download(data, f"Zaehlliste-{inv.count_date}.pdf")


# ---------- Nachbestellen ----------


@router.get("/reorder", response_model=list[ReorderRow], dependencies=READ)
async def reorder(session: core_api.Session) -> list[ReorderRow]:
    """Geführte Artikel unter Mindestbestand oder mit mehr Reservierungen als Bestand, mit
    Lieferanten und letztem Einkaufspreis; schon Bestelltes ist abgezogen (seit 0.72)."""
    found = await reordering.needs(session)
    names = await _party_names(session, [o.party_id for n in found for o in n.suppliers])
    rows = [
        ReorderRow(
            item_id=n.item.id,
            number=n.item.number,
            name=n.item.display_name,
            unit=n.item.unit,
            stock=n.stock,
            reserved=n.reserved,
            available=n.available,
            min_stock=n.min_stock or ZERO,
            on_order=n.on_order.total,
            missing=n.missing,
            suppliers=[
                SupplierOffer(
                    party_id=o.party_id,
                    party_name=names.get(o.party_id, "unbekannt"),
                    supplier_number=o.supplier_number,
                    last_price_net=o.last_price_net,
                    last_price_date=o.last_price_date,
                )
                for o in n.suppliers
            ],
        )
        for n in found
    ]
    rows.sort(key=lambda r: (r.suppliers[0].party_name if r.suppliers else "￿", r.number))
    return rows


# ---------- Dashboard ----------


@router.get("/dashboard", response_model=Dashboard, dependencies=READ)
async def dashboard(
    session: core_api.Session, limit: Annotated[int, Query(ge=1, le=20)] = 5
) -> Dashboard:
    """Widget „Lager“: Kennzahlen, Artikel unter Mindestbestand, letzte Wareneingänge."""
    config = await service.settings_of(session)
    stock = await service.all_stock(session)
    reserved = await _reserved(session)
    below_ids = _below(config, stock, reserved)
    below: list[StockRow] = []
    if below_ids:
        items, _ = await artikel.list_products(session, ids=below_ids, limit=200)
        rows = [_row(i, config, stock, reserved) for i in items]
        # größte Lücke zum Mindestbestand zuerst
        rows.sort(key=lambda r: (r.available - (r.min_stock or ZERO), r.number))
        below = rows[:limit]
    receipts = (
        await session.scalars(
            select(LagerReceipt)
            .where(LagerReceipt.status == "booked")
            .order_by(LagerReceipt.receipt_date.desc(), LagerReceipt.booked_at.desc())
            .limit(limit)
        )
    ).all()
    names = await _party_names(session, [r.party_id for r in receipts])
    return Dashboard(
        summary=await _summary(session),
        below=below,
        receipts=[
            RecentReceipt(
                id=r.id,
                number=r.number,
                party_name=names.get(r.party_id),
                receipt_date=r.receipt_date,
                line_count=len(r.lines),
            )
            for r in receipts
        ],
    )


# ---------- Aufträge (seit 0.2) ----------


@router.get("/orders/{order_id}", response_model=OrderStock, dependencies=READ)
async def order_stock(order_id: uuid.UUID, session: core_api.Session) -> OrderStock:
    """Karte „Lager“ auf der Auftragsseite: je Artikel Bestand, verfügbar und ausgebucht."""
    orders_api = await orders.api(session)
    if orders_api is None:
        raise _not_found("Modul Aufträge")
    order = await orders_api.get_order(session, order_id)
    if order is None:
        raise _not_found("Auftrag")
    state = await session.scalar(select(LagerOrder).where(LagerOrder.order_id == order_id))
    wanted = orders.wanted(order)
    issued = await orders.issued_of(session, order_id)
    ids = list(dict.fromkeys([*wanted, *issued]))
    infos = await service.products_by_id(session, ids)
    config = await service.settings_of(session, ids)
    stock = await service.stock_of(session, ids)
    found = await orders.reservations(session, ids)
    lines = []
    for item_id in ids:
        info = infos.get(item_id)
        if info is None:
            continue  # Leistung oder nicht mehr vorhanden
        c = config.get(item_id, Settings())
        others = sum((r.quantity for r in found.get(item_id, []) if r.order_id != order_id), ZERO)
        lines.append(
            OrderStockLine(
                item_id=item_id,
                number=info.number,
                name=info.display_name,
                unit=info.unit,
                quantity=wanted.get(item_id, ZERO),
                tracked=c.tracked,
                stock=stock[item_id],
                available=stock[item_id] - (others if c.tracked else ZERO),
                issued=issued.get(item_id, ZERO),
            )
        )
    if state is not None and state.exempt:
        kind = "exempt"
    elif state is not None and state.issued_at is not None:
        rest = order.by_quantity and order.status in orders.OPEN and orders.target(order) != wanted
        kind = "partial" if rest else "issued"
    elif order.status in ("confirmed", "in_progress") and order.delivery_notes == 0:
        kind = "reserved"
    elif order.status in ("confirmed", "in_progress"):
        kind = "exempt"  # Lieferschein von vor Lager 0.2, noch kein Ereignis
    else:
        kind = "none"
    return OrderStock(
        order_id=order_id,
        state=kind,
        issued_at=state.issued_at if state is not None else None,
        lines=lines,
    )
