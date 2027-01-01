"""REST-API für Aufträge: /api/auftraege/…"""

import uuid
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
from urllib.parse import quote as url_quote

from auvo_erp import core_api
from auvo_erp_angebote import public as angebote
from auvo_erp_artikel import public as artikel
from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from . import approvals, deliveries, files, hooks, invoicing, labels, service, shipping
from .models import Order, OrderDocument, OrderLine, OrderTextBlock
from .schemas import (
    DashboardOrder,
    DashboardOrders,
    DocumentIn,
    ItemHit,
    OrderCreate,
    OrderList,
    OrderListItem,
    OrderOut,
    OrderPatch,
    PartyOrderSummary,
    QuoteHit,
    SendIn,
    SettingsOut,
    StatusIn,
    TextIn,
    TextOut,
    TextPatch,
)
from .search import matches
from .settings import approval_label

ENTITY = "auftraege.order"
READ = [core_api.require("auftraege.read")]
WRITE = [core_api.require("auftraege.write")]

router = APIRouter(tags=["Aufträge"])
router.include_router(files.router)
router.include_router(approvals.router)
router.include_router(shipping.router)
router.include_router(labels.router)

StatusFilter = Literal[
    "draft", "confirmed", "in_progress", "done", "cancelled", "active", "uninvoiced"
]
Sort = Literal["date", "-date", "delivery", "-delivery", "number", "-number", "total", "-total"]


def _conflict(message: str) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, message)


async def _commit(session) -> None:
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        text = str(exc.orig)
        if "uq_auftraege_orders_number" in text:
            raise _conflict("Auftragsnummer ist bereits vergeben") from exc
        if "uq_auftraege_texts_name" in text:
            raise _conflict("Textbaustein mit diesem Namen gibt es schon") from exc
        raise _conflict("Datenkonflikt beim Speichern") from exc


async def _load(session, order_id: uuid.UUID) -> Order:
    order = await session.scalar(
        select(Order)
        .where(Order.id == order_id)
        .options(selectinload(Order.lines), selectinload(Order.documents))
        .execution_options(populate_existing=True)
    )
    if order is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Auftrag nicht gefunden")
    return order


async def _load_locked(session, order_id: uuid.UUID) -> Order:
    """Auftrag für eine Änderung laden: Lieferung, Status und Positionen hängen aneinander, daher
    darf immer nur einer ändern."""
    await session.execute(select(Order.id).where(Order.id == order_id).with_for_update())
    return await _load(session, order_id)


async def _out(session, order_id: uuid.UUID, warnings=()) -> OrderOut:
    out = await service.order_out(session, await _load(session, order_id))
    out.warnings = list(warnings)
    return out


def _editable(order: Order) -> None:
    if order.status not in service.EDITABLE:
        raise _conflict("Erledigte und stornierte Aufträge sind gesperrt")


def _unprocessable(message: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, message)


# ---------- Liste ----------


@router.get("/orders", response_model=OrderList, dependencies=READ)
async def list_orders(
    session: core_api.Session,
    q: Annotated[str | None, Query(description="Nummer, Betreff, Bestellnummer oder Kunde")] = None,
    status_: Annotated[StatusFilter | None, Query(alias="status")] = None,
    party_id: uuid.UUID | None = None,
    delivery_from: date | None = None,
    delivery_to: date | None = None,
    sort: Sort = "-date",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> OrderList:
    conditions = []
    if status_ == "active":  # bestätigt oder in Arbeit
        conditions.append(Order.status.in_(("confirmed", "in_progress")))
    elif status_ == "uninvoiced":  # erledigt, aber noch nicht abgerechnet
        conditions += [Order.status == "done", Order.invoiced_at.is_(None)]
    elif status_:
        conditions.append(Order.status == status_)
    if party_id:
        conditions.append(Order.party_id == party_id)
    if delivery_from:
        conditions.append(Order.delivery_date >= delivery_from)
    if delivery_to:
        conditions.append(Order.delivery_date <= delivery_to)
    if q and q.strip():
        conditions.append(await matches(session, q))
    total = await session.scalar(select(func.count()).select_from(Order).where(*conditions))
    order_by = {
        "date": (Order.order_date.asc(), Order.created_at.asc()),
        "-date": (Order.order_date.desc(), Order.created_at.desc()),
        "delivery": (Order.delivery_date.asc().nulls_last(),),
        "-delivery": (Order.delivery_date.desc().nulls_last(),),
        "number": (Order.number.asc().nulls_first(),),
        "-number": (Order.number.desc().nulls_last(),),
        "total": (Order.total_gross.asc(),),
        "-total": (Order.total_gross.desc(),),
    }[sort]
    orders = list(
        await session.scalars(
            select(Order)
            .where(*conditions)
            .order_by(*order_by, Order.id)
            .limit(limit)
            .offset(offset)
        )
    )
    names: dict[uuid.UUID, str] = {}
    for pid in {x.party_id for x in orders}:
        party = await core_api.get_party(session, pid)
        names[pid] = party.display_name if party else ""
    partly = await invoicing.partly(session, [x.id for x in orders])
    items = []
    for x in orders:
        item = OrderListItem.model_validate(x)
        item.partly_invoiced = x.id in partly
        item.party_name = names[x.party_id]
        items.append(item)
    return OrderList(items=items, total=total or 0, limit=limit, offset=offset)


ACTIVE = ("confirmed", "in_progress")


async def _summary(session, *base) -> PartyOrderSummary:
    """Laufende Aufträge, überschrittene Liefertermine, Erledigtes ohne Rechnung; `base`
    schränkt ein (z. B. auf einen Kunden)."""
    active = Order.status.in_(ACTIVE)

    async def sums(*conditions) -> tuple[int, Decimal]:
        count, net = (
            await session.execute(
                select(func.count(), func.coalesce(func.sum(Order.total_net), 0)).where(
                    *base, *conditions
                )
            )
        ).one()
        return count, Decimal(net).quantize(Decimal("0.01"))

    active_count, active_net = await sums(active)
    late_count, _ = await sums(active, Order.delivery_date < service.today())
    uninvoiced = (Order.status == "done", Order.invoiced_at.is_(None))
    uninvoiced_count, uninvoiced_net = await sums(*uninvoiced)
    for total, rest in (await invoicing.open_nets(session, *base, *uninvoiced)).values():
        uninvoiced_net -= total - rest  # nach Teilrechnungen zählt nur der Rest
    return PartyOrderSummary(
        active_count=active_count,
        active_net=active_net,
        late_count=late_count,
        uninvoiced_count=uninvoiced_count,
        uninvoiced_net=uninvoiced_net,
    )


@router.get("/parties/{party_id}/summary", response_model=PartyOrderSummary, dependencies=READ)
async def party_summary(party_id: uuid.UUID, session: core_api.Session) -> PartyOrderSummary:
    """Laufende Aufträge, überschrittene Liefertermine, Erledigtes ohne Rechnung (Kundenakte)."""
    if await core_api.get_party(session, party_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Kunde nicht gefunden")
    return await _summary(session, Order.party_id == party_id)


@router.get("/dashboard", response_model=DashboardOrders, dependencies=READ)
async def dashboard(
    session: core_api.Session,
    limit: Annotated[int, Query(ge=1, le=20)] = 5,
    list_: Annotated[Literal["uninvoiced", "delivery"], Query(alias="list")] = "uninvoiced",
) -> DashboardOrders:
    """Widget „Aufträge“ (seit 0.4): Summen wie in der Kundenakte über alle Kunden, dazu
    entweder erledigte, nicht abgerechnete Aufträge (älteste zuerst) oder aktive Aufträge nach
    Liefertermin (verspätete zuerst, ohne Termin zuletzt)."""
    today = service.today()
    if list_ == "uninvoiced":
        done_on = func.coalesce(Order.done_at, Order.created_at)
        stmt = select(Order).where(Order.status == "done", Order.invoiced_at.is_(None))
        stmt = stmt.order_by(done_on, Order.number.nulls_last(), Order.id)
    else:
        stmt = select(Order).where(Order.status.in_(ACTIVE))
        stmt = stmt.order_by(Order.delivery_date.nulls_last(), Order.number.nulls_last(), Order.id)
    orders = list(await session.scalars(stmt.limit(limit)))
    names: dict[uuid.UUID, str] = {}
    for pid in {x.party_id for x in orders}:
        party = await core_api.get_party(session, pid)
        names[pid] = party.display_name if party else ""
    rests = await invoicing.open_nets(session, Order.id.in_([x.id for x in orders]))
    if list_ != "uninvoiced":
        rests = {}
    return DashboardOrders(
        **(await _summary(session)).model_dump(),
        list=list_,
        items=[
            DashboardOrder(
                id=x.id,
                number=x.number,
                status=x.status,
                party_id=x.party_id,
                party_name=names[x.party_id],
                subject=x.subject,
                total_net=rests[x.id][1] if x.id in rests else x.total_net,
                delivery_date=x.delivery_date,
                days_to_delivery=(x.delivery_date - today).days if x.delivery_date else None,
                done_on=x.done_at.astimezone().date() if x.done_at else None,
            )
            for x in orders
        ],
    )


# ---------- Anlegen und Bearbeiten ----------


@router.post("/orders", response_model=OrderOut, status_code=201, dependencies=WRITE)
async def create_order(
    data: OrderCreate, session: core_api.Session, auth: core_api.Auth
) -> OrderOut:
    party = await service.check_party(session, data.party_id, data.contact_id)
    custom = await core_api.check_custom_fields(session, ENTITY, data.custom, creating=True)
    order = Order(
        **data.model_dump(exclude={"lines", "custom", "order_date"}),
        order_date=data.order_date or service.today(),
        custom=custom,
        created_by=auth.user_id,
        status="draft",
    )
    if "tax_case" not in data.model_fields_set and party.reverse_charge:
        order.tax_case = "reverse"
    order.lines = await service.build_lines(session, data.lines)
    await service.recalc(session, order)
    session.add(order)
    await _commit(session)
    return await service.order_out(session, await _load(session, order.id))


@router.get(
    "/quotes",
    response_model=list[QuoteHit],
    dependencies=[*READ, core_api.require("angebote.read")],
)
async def quotes_for_party(party_id: uuid.UUID, session: core_api.Session) -> list[QuoteHit]:
    """Freigegebene und angenommene Angebote eines Kunden (für „Auftrag aus Angebot“)."""
    hits = []
    for qi in await angebote.quotes_for_party(session, party_id):
        if qi.status not in ("open", "accepted"):
            continue
        existing = await service.other_order_for_quote(session, qi.id)
        hits.append(
            QuoteHit(
                id=qi.id,
                number=qi.number,
                status=qi.status,
                quote_date=qi.quote_date,
                subject=qi.subject,
                total_gross=qi.total_gross,
                order_id=existing.id if existing else None,
            )
        )
    return hits


@router.post(
    "/orders/from-quote/{quote_id}",
    response_model=OrderOut,
    status_code=201,
    dependencies=[*WRITE, core_api.require("angebote.read")],
)
async def create_from_quote(
    quote_id: uuid.UUID, session: core_api.Session, auth: core_api.Auth
) -> OrderOut:
    """Auftrag (Entwurf) aus einem freigegebenen Angebot: übernimmt Kunde, Texte und Positionen
    mit den Preisen des Angebots und setzt das Angebot auf „Angenommen“."""
    existing = await service.other_order_for_quote(session, quote_id)
    if existing is not None:
        label = existing.number or "Entwurf"
        raise _conflict(f"Zu diesem Angebot gibt es schon einen Auftrag ({label})")
    try:
        quote = await angebote.accept_quote(session, quote_id)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Angebot nicht gefunden") from exc
    except ValueError as exc:
        raise _conflict(str(exc)) from exc
    order = Order(
        id=uuid.uuid4(),
        party_id=quote.party_id,
        contact_id=quote.contact_id,
        order_date=service.today(),
        subject=quote.subject,
        intro=quote.intro,
        closing=quote.closing,
        discount_percent=quote.discount_percent,
        tax_case=quote.tax_case,
        tax_reason=quote.tax_reason,
        quote_id=quote.id,
        quote_number=quote.number,
        custom=await core_api.check_custom_fields(session, ENTITY, {}, creating=True),
        created_by=auth.user_id,
        status="draft",
    )
    order.lines = [
        OrderLine(
            position=ln.position,
            kind=ln.kind,
            item_id=ln.item_id,
            item_number=ln.item_number,
            name=ln.name,
            description=ln.description,
            quantity=ln.quantity,
            unit=ln.unit,
            unit_price_gross=ln.unit_price_gross,
            price_manual=True,  # vereinbarter Preis aus dem Angebot
            discount_percent=ln.discount_percent,
            tax_rate=ln.tax_rate,
            is_service=ln.is_service,
        )
        for ln in quote.lines
    ]
    await service.recalc(session, order)
    session.add(order)
    core_api.record_event(
        session,
        action="auftraege.order.from_quote",
        summary=f"Auftrag aus Angebot {quote.number} angelegt",
        entity_type=ENTITY,
        entity_id=order.id,
    )
    await _commit(session)
    return await service.order_out(session, await _load(session, order.id))


@router.get("/orders/{order_id}", response_model=OrderOut, dependencies=READ)
async def get_order(order_id: uuid.UUID, session: core_api.Session) -> OrderOut:
    return await service.order_out(session, await _load(session, order_id))


@router.patch("/orders/{order_id}", response_model=OrderOut, dependencies=WRITE)
async def update_order(
    order_id: uuid.UUID, data: OrderPatch, session: core_api.Session
) -> OrderOut:
    order = await _load_locked(session, order_id)
    changes = data.model_dump(exclude_unset=True)
    if set(changes) - {"notes", "folder"}:
        _editable(order)  # Notizen und Ordner bleiben immer änderbar
    for key in ("party_id", "order_date", "discount_percent"):
        if key in changes and changes[key] is None:
            core_api.raise_errors([(("body", key), "Darf nicht leer sein")])
    if "party_id" in changes and changes["party_id"] != order.party_id:
        if order.status != "draft":
            core_api.raise_errors(
                [(("body", "party_id"), "Kunde lässt sich nach der Bestätigung nicht ändern")]
            )
        if "contact_id" not in changes:
            changes["contact_id"] = None
    if "party_id" in changes or "contact_id" in changes:
        await service.check_party(
            session,
            changes.get("party_id", order.party_id),
            changes["contact_id"] if "contact_id" in changes else order.contact_id,
        )
    if (custom := changes.pop("custom", None)) is not None:
        order.custom = await core_api.check_custom_fields(
            session, ENTITY, custom, order.custom, creating=False
        )
    if changes.pop("lines", None) is not None:
        state = await deliveries.load_state(session, order.id)
        gone = await service.replace_lines(session, order, data.lines or [], state.quantities)
        if gone:
            names = ", ".join(gone)
            raise _conflict(f"Schon geliefert oder berechnet, lässt sich nicht löschen: {names}")
        invoicing.settle(order, state)
    for key, value in changes.items():
        setattr(order, key, value)
    if order.status in service.EDITABLE:
        await service.recalc(session, order)
    warnings = await hooks.notify(session, order, "updated")
    await _commit(session)
    return await _out(session, order_id, warnings)


@router.delete("/orders/{order_id}", status_code=204, dependencies=WRITE)
async def delete_order(order_id: uuid.UUID, session: core_api.Session) -> Response:
    """Nur Entwürfe (sie haben noch keine Nummer); bestätigte Aufträge stornieren."""
    order = await _load(session, order_id)
    if order.status != "draft":
        raise _conflict("Nur Entwürfe lassen sich löschen; bestätigte Aufträge stornieren")
    await files.remove_all(session, order.id)
    await session.delete(order)
    await _commit(session)
    return Response(status_code=204)


# ---------- Bestätigen, Status ----------


async def _confirm(session, request: Request, order: Order, user_id: uuid.UUID) -> None:
    """Nummer vergeben und Auftragsbestätigung (Fassung 1) aufbewahren."""
    if order.status != "draft":
        raise _conflict("Auftrag ist schon bestätigt")
    if not any(line.kind in service.PRICED for line in order.lines):
        raise _unprocessable("Auftrag ohne Positionen")
    await service.recalc(session, order)
    order.number = await core_api.issue_number(session, service.NUMBER_RANGE)
    order.status = "confirmed"
    order.confirmed_at = service.now()
    await _store(session, request, order, "confirmation", user_id)
    core_api.record_event(
        session,
        action="auftraege.order.confirmed",
        summary=f"Auftrag {order.number} bestätigt",
        entity_type=ENTITY,
        entity_id=order.id,
    )


async def _store(session, request: Request, order: Order, kind: str, user_id) -> OrderDocument:
    try:
        return await service.store_document(
            session, request.app.state.settings, order, kind, user_id
        )
    except (core_api.DocumentError, core_api.PdfError) as exc:
        await session.rollback()  # gibt auch eine eben vergebene Nummer zurück
        raise _unprocessable(str(exc)) from exc


@router.post("/orders/{order_id}/confirm", response_model=OrderOut, dependencies=WRITE)
async def confirm_order(
    order_id: uuid.UUID, request: Request, session: core_api.Session, auth: core_api.Auth
) -> OrderOut:
    order = await _load_locked(session, order_id)
    await _confirm(session, request, order, auth.user_id)
    warnings = await hooks.notify(session, order, "status")
    await _commit(session)
    return await _out(session, order_id, warnings)


# erlaubte Wechsel: Ziel → mögliche Ausgangsstatus
TRANSITIONS = {
    "confirmed": {"in_progress"},
    "in_progress": {"confirmed", "done"},
    "done": {"confirmed", "in_progress"},
    "cancelled": {"confirmed", "in_progress"},
}


@router.post("/orders/{order_id}/status", response_model=OrderOut, dependencies=WRITE)
async def set_status(order_id: uuid.UUID, data: StatusIn, session: core_api.Session) -> OrderOut:
    """In Arbeit, erledigt (wieder öffnen, solange nicht abgerechnet) oder storniert. Erledigt
    nach einer Teillieferung braucht `rest`: Gilt der Rest als geliefert oder entfällt er?"""
    order = await _load_locked(session, order_id)
    if order.status not in TRANSITIONS[data.status]:
        raise _conflict("Status lässt sich so nicht ändern")
    if order.status == "done" and order.invoiced_at is not None:
        raise _conflict("Abgerechnete Aufträge lassen sich nicht wieder öffnen")
    if data.status == "cancelled" and order.invoiced_at is not None:
        raise _conflict("Abgerechnete Aufträge lassen sich nicht stornieren")
    if data.status == "cancelled" and invoicing.started(order):
        raise _conflict(
            "Der Auftrag ist teilweise abgerechnet. Erst die Teilrechnungen stornieren oder den "
            "Auftrag erledigen und den Rest entfallen lassen"
        )
    rest = None
    if data.status == "done":
        state = await deliveries.load_state(session, order.id)
        if deliveries.progress(order, state) == "partial":
            if data.rest is None:
                raise _conflict(
                    "Noch nicht alles geliefert. Bitte angeben, ob der Rest als geliefert gilt "
                    "oder entfällt"
                )
            rest = data.rest
    order.rest = rest  # wieder geöffnet ist der Rest wieder offen
    if data.status == "done":
        invoicing.settle(order, state)  # entfällt der Rest, ist vielleicht schon alles berechnet
    previous = order.status
    order.status = data.status
    order.done_at = service.now() if data.status == "done" else None
    order.cancelled_at = service.now() if data.status == "cancelled" else None
    if data.status in ("done", "cancelled") or previous == "done":
        word = {"done": "erledigt", "cancelled": "storniert"}.get(data.status, "wieder geöffnet")
        if rest:
            word += ", Rest gilt als geliefert" if rest == "delivered" else ", Rest entfällt"
        core_api.record_event(
            session,
            action=f"auftraege.order.{data.status}",
            summary=f"Auftrag {order.number} {word}",
            entity_type=ENTITY,
            entity_id=order.id,
        )
    warnings = await hooks.notify(session, order, "status")
    if data.status == "in_progress":
        approval = await approvals.current_status(session, order.id)
        if approval in ("waiting", "changes"):
            missing = "steht noch aus" if approval == "waiting" else "fehlt, Änderung gewünscht"
            label = await approval_label(session)
            warnings = [f"{label} {missing}", *warnings]
    await _commit(session)
    return await _out(session, order_id, warnings)


# ---------- Belege und Versand ----------

LEGACY = (
    "Dieser Auftrag hat einen Lieferschein von vor Version 0.84, der für den ganzen Auftrag gilt"
)


def _pdf_response(data: bytes, filename: str) -> Response:
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{url_quote(filename)}",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.post("/orders/{order_id}/documents", response_model=OrderOut, dependencies=WRITE)
async def create_document(
    order_id: uuid.UUID,
    data: DocumentIn,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
) -> OrderOut:
    """Auftragsbestätigung: aktuellen Stand aufbewahren (neue Fassung nur, wenn sich etwas
    geändert hat). Lieferschein: angegebene Mengen, sonst alles, was noch offen ist; bei Aufträgen
    mit einem Lieferschein von vor 0.84 wie die Bestätigung."""
    order = await _load_locked(session, order_id)
    if order.status == "draft":
        raise _conflict("Erst den Auftrag bestätigen")
    _editable(order)
    await service.recalc(session, order)
    if data.kind == "delivery_note":
        state = await deliveries.load_state(session, order.id)
        if not state.legacy:
            warnings = await _deliver(session, request, order, state, data, auth.user_id)
            return await _out(session, order_id, warnings)
        if data.lines is not None:
            raise _conflict(LEGACY)
    before = service.latest(order, data.kind)
    doc = await _store(session, request, order, data.kind, auth.user_id)
    warnings: list[str] = []
    if data.kind == "delivery_note":
        new = before is None or doc.id != before.id
        warnings = await hooks.notify(session, order, "delivery_note", new_delivery_note=new)
    await _commit(session)
    return await _out(session, order_id, warnings)


async def _deliver(session, request: Request, order: Order, state, data, user_id) -> list[str]:
    try:
        doc = await deliveries.create(
            session,
            request.app.state.settings,
            order,
            state,
            data.lines,
            data.delivery_date,
            user_id,
        )
    except deliveries.NothingOpen as exc:
        raise _conflict(str(exc)) from exc
    except (core_api.DocumentError, core_api.PdfError) as exc:
        await session.rollback()
        raise _unprocessable(str(exc)) from exc
    core_api.record_event(
        session,
        action="auftraege.delivery.created",
        summary=f"Lieferschein {doc.number} erstellt",
        entity_type=ENTITY,
        entity_id=order.id,
    )
    warnings = await hooks.notify(session, order, "delivery_note", new_delivery_note=True)
    await _commit(session)
    return warnings


@router.post("/orders/{order_id}/delivery-preview", dependencies=READ)
async def delivery_preview(
    order_id: uuid.UUID,
    data: DocumentIn,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
) -> Response:
    """Lieferschein mit den eingegebenen Mengen, ohne etwas aufzubewahren."""
    order = await _load(session, order_id)
    state = await deliveries.load_state(session, order.id)
    if state.legacy:
        raise _conflict(LEGACY)
    try:
        pdf = await deliveries.preview(
            session,
            request.app.state.settings,
            order,
            state,
            data.lines,
            data.delivery_date,
            auth.user_id,
        )
    except deliveries.NothingOpen as exc:
        raise _conflict(str(exc)) from exc
    except (core_api.DocumentError, core_api.PdfError) as exc:
        raise _unprocessable(str(exc)) from exc
    return _pdf_response(pdf, f"{service.FILENAMES['delivery_note']}_Vorschau.pdf")


@router.post(
    "/orders/{order_id}/documents/{document_id}/cancel",
    response_model=OrderOut,
    dependencies=WRITE,
)
async def cancel_delivery(
    order_id: uuid.UUID, document_id: uuid.UUID, session: core_api.Session
) -> OrderOut:
    """Lieferschein stornieren: Seine Mengen sind wieder offen, das Lager bucht zurück. Nummer und
    PDF bleiben."""
    order = await _load_locked(session, order_id)
    doc = next((d for d in order.documents if d.id == document_id), None)
    if doc is None or doc.kind != "delivery_note":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Lieferschein nicht gefunden")
    if doc.number is None:
        raise _conflict(LEGACY)
    if doc.cancelled_at is not None:
        raise _conflict("Lieferschein ist schon storniert")
    if order.status not in ("confirmed", "in_progress"):
        raise _conflict("Erst den Auftrag wieder öffnen")
    doc.cancelled_at = service.now()
    core_api.record_event(
        session,
        action="auftraege.delivery.cancelled",
        summary=f"Lieferschein {doc.number} storniert",
        entity_type=ENTITY,
        entity_id=order.id,
    )
    warnings = await hooks.notify(session, order, "delivery_cancelled")
    await _commit(session)
    return await _out(session, order_id, warnings)


@router.get("/orders/{order_id}/documents/{document_id}/pdf", dependencies=READ)
async def get_document(
    order_id: uuid.UUID, document_id: uuid.UUID, request: Request, session: core_api.Session
) -> Response:
    doc = await session.scalar(
        select(OrderDocument).where(
            OrderDocument.id == document_id, OrderDocument.order_id == order_id
        )
    )
    if doc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Beleg nicht gefunden")
    info, data = await core_api.read_file(session, request.app.state.settings, doc.file_id)
    return _pdf_response(data, info.filename)


@router.get("/orders/{order_id}/preview", dependencies=READ)
async def preview(
    order_id: uuid.UUID,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
    kind: Literal["confirmation", "delivery_note"] = "confirmation",
) -> Response:
    """Vorschau des aktuellen Stands, ohne etwas aufzubewahren."""
    order = await _load(session, order_id)
    last = service.latest(order, kind)
    revision = (last.revision + 1) if last else 1
    if order.status in service.EDITABLE:
        await service.recalc(session, order)
    try:
        data = await service.render_pdf(
            session, request.app.state.settings, order, kind, auth.user_id, revision
        )
    except (core_api.DocumentError, core_api.PdfError) as exc:
        raise _unprocessable(str(exc)) from exc
    finally:
        await session.rollback()  # Vorschau ändert nichts
    return _pdf_response(data, f"{service.FILENAMES[kind]}_Vorschau.pdf")


@router.post("/orders/{order_id}/send", response_model=OrderOut, dependencies=WRITE)
async def send_confirmation(
    order_id: uuid.UUID,
    data: SendIn,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
) -> OrderOut:
    """Auftragsbestätigung per Mail (Konto „Angebote“) mit dem PDF als Anhang. Ein Entwurf
    wird dabei bestätigt; nach Änderungen geht eine neue Fassung hinaus."""
    order = await _load_locked(session, order_id)
    warnings: list[str] = []
    if order.status == "draft":
        await _confirm(session, request, order, auth.user_id)
        await session.flush()
        order = await _load(session, order_id)
        warnings = await hooks.notify(session, order, "status")
    _editable(order)
    await service.recalc(session, order)
    doc = await _store(session, request, order, "confirmation", auth.user_id)
    try:
        await core_api.enqueue_mail(
            session,
            purpose="offer",
            to=[str(x) for x in data.to],
            cc=[str(x) for x in data.cc],
            bcc=[auth.email] if data.bcc_me else [],
            subject=data.subject,
            body=data.body,
            party_id=order.party_id,
            created_by=auth.user_id,
            attachments=[doc.file_id],
        )
    except core_api.MailNotConfigured as exc:
        await session.rollback()
        raise _unprocessable(
            "Kein Mailkonto eingerichtet (System → E-Mail, Zweck „Angebote“ oder „Allgemein“)"
        ) from exc
    doc.sent_at = order.sent_at = service.now()
    revision = f" (Fassung {doc.revision})" if doc.revision > 1 else ""
    core_api.record_event(
        session,
        action="auftraege.order.sent",
        summary=f"Auftragsbestätigung {order.number}{revision} an "
        f"{', '.join(str(x) for x in data.to)} gesendet",
        entity_type=ENTITY,
        entity_id=order.id,
    )
    await _commit(session)
    return await _out(session, order_id, warnings)


# ---------- Artikelauswahl ----------


@router.get("/items", response_model=list[ItemHit], dependencies=READ)
async def search_items(
    session: core_api.Session, q: str = "", limit: Annotated[int, Query(ge=1, le=50)] = 20
) -> list[ItemHit]:
    """Artikel und Varianten für Positionen (ohne Grundartikel mit Varianten, ohne archivierte)."""
    return [
        ItemHit(
            id=i.id,
            number=i.number,
            name=i.display_name,
            description=i.description,
            unit=i.unit,
            unit_label=i.unit_label,
            tax_rate=i.tax_rate,
            price_gross=i.price_gross,
        )
        for i in await artikel.search_items(session, q, limit=limit)
    ]


# ---------- Textbausteine und Einstellungen ----------


@router.get("/texts", response_model=list[TextOut], dependencies=READ)
async def list_texts(session: core_api.Session, archived: bool = False) -> list[OrderTextBlock]:
    stmt = select(OrderTextBlock).order_by(OrderTextBlock.kind, OrderTextBlock.name)
    if not archived:
        stmt = stmt.where(OrderTextBlock.archived_at.is_(None))
    return list(await session.scalars(stmt))


@router.post("/texts", response_model=TextOut, status_code=201, dependencies=WRITE)
async def create_text(data: TextIn, session: core_api.Session) -> OrderTextBlock:
    block = OrderTextBlock(**data.model_dump())
    session.add(block)
    await _commit(session)
    return block


@router.patch("/texts/{text_id}", response_model=TextOut, dependencies=WRITE)
async def update_text(
    text_id: uuid.UUID, data: TextPatch, session: core_api.Session
) -> OrderTextBlock:
    block = await session.get(OrderTextBlock, text_id)
    if block is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Textbaustein nicht gefunden")
    changes = data.model_dump(exclude_unset=True)
    if (archived := changes.pop("archived", None)) is not None:
        block.archived_at = service.now() if archived else None
    for key, value in changes.items():
        if value is not None:
            setattr(block, key, value)
    await _commit(session)
    await session.refresh(block)
    return block


@router.get("/settings", response_model=SettingsOut, dependencies=READ)
async def get_settings(session: core_api.Session) -> SettingsOut:
    return SettingsOut(small_business=await service.is_small_business(session))
