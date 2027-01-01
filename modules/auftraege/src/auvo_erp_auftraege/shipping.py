"""Versand (seit 0.89): Sendungen je Lieferschein, Versandarten, Versandmail.

Das Label kauft der Benutzer beim Paketdienst; AuVo merkt sich Sendungsnummer, Porto und das PDF.
An Paketdienste geht von hier nichts. Labels über Sendcloud: `labels.py`.
"""

import uuid
from datetime import date
from decimal import Decimal
from typing import Annotated
from urllib.parse import quote as url_quote

from auvo_erp import core_api
from fastapi import APIRouter, File, HTTPException, Query, Request, Response, UploadFile
from sqlalchemy import func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from . import service
from .models import Order, OrderDocument, Shipment, ShippingMethod
from .schemas import (
    MethodIn,
    MethodOut,
    MethodPatch,
    OrderShipments,
    ShipmentHit,
    ShipmentIn,
    ShipmentList,
    ShipmentMail,
    ShipmentMonth,
    ShipmentOut,
    ShipmentPatch,
)

ENTITY = "auftraege.order"
READ = [core_api.require("auftraege.read")]
WRITE = [core_api.require("auftraege.write")]
MAX_LABEL_MB = 5

DHL = "https://www.dhl.de/de/privatkunden/pakete-empfangen/verfolgen.html?piececode={nummer}"
# Onlinepreise und Maße von Deutsche Post und DHL ab 1. Januar 2027
DEFAULTS = (
    ("Warensendung", "Deutsche Post", "35,3 × 25 × 5 cm", "1", "3.10", "0", None),
    ("Päckchen S", "DHL", "35 × 25 × 5 cm", "1", "4.49", "20", DHL),
    ("Päckchen M", "DHL", "60 × 30 × 15 cm", "1", "5.19", "20", DHL),
    ("Paket bis 2 kg", "DHL", "60 × 30 × 15 cm", "2", "6.19", "500", DHL),
    ("Paket bis 5 kg", "DHL", "120 × 60 × 60 cm", "5", "7.69", "500", DHL),
    ("Paket bis 10 kg", "DHL", "120 × 60 × 60 cm", "10", "11.49", "500", DHL),
)

router = APIRouter(tags=["Aufträge"])


# ---------- Versandarten ----------


async def methods(session: AsyncSession, archived: bool = False) -> list[ShippingMethod]:
    """Versandarten des Mandanten; beim ersten Aufruf die üblichen anlegen."""
    if await session.scalar(select(ShippingMethod.id).limit(1)) is None:
        # zwei gleichzeitige erste Aufrufe legen nicht doppelt an
        await session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext('auftraege_shipping_methods'))")
        )
        if await session.scalar(select(ShippingMethod.id).limit(1)) is None:
            for i, (name, carrier, size, weight, price, liability, url) in enumerate(DEFAULTS):
                session.add(
                    ShippingMethod(
                        position=i,
                        name=name,
                        carrier=carrier,
                        dimensions=size,
                        max_weight=Decimal(weight),
                        price=Decimal(price),
                        liability=Decimal(liability),
                        tracking_url=url,
                    )
                )
            session.add(
                ShippingMethod(
                    position=len(DEFAULTS), name="Abholung durch den Kunden", pickup=True
                )
            )
            await session.commit()
    query = select(ShippingMethod).order_by(ShippingMethod.position, ShippingMethod.name)
    if not archived:
        query = query.where(ShippingMethod.archived_at.is_(None))
    return list(await session.scalars(query))


@router.get("/shipping-methods", response_model=list[MethodOut], dependencies=READ)
async def list_methods(session: core_api.Session, archived: bool = False) -> list[ShippingMethod]:
    return await methods(session, archived)


@router.post("/shipping-methods", response_model=MethodOut, status_code=201, dependencies=WRITE)
async def create_method(data: MethodIn, session: core_api.Session) -> ShippingMethod:
    await methods(session)
    last = await session.scalar(select(func.max(ShippingMethod.position)))
    row = ShippingMethod(**data.model_dump(), position=(last or 0) + 1)
    session.add(row)
    await session.flush()
    record_method(session, row, "angelegt")
    await session.commit()
    return row


@router.patch("/shipping-methods/{method_id}", response_model=MethodOut, dependencies=WRITE)
async def update_method(
    method_id: uuid.UUID, data: MethodPatch, session: core_api.Session
) -> ShippingMethod:
    row = await session.get(ShippingMethod, method_id)
    if row is None:
        raise HTTPException(404, "Versandart nicht gefunden")
    changes = data.model_dump(exclude_unset=True)
    archived = changes.pop("archived", None)
    for key in ("name", "pickup"):
        if key in changes and changes[key] is None:
            core_api.raise_errors([(("body", key), "Darf nicht leer sein")])
    for key, value in changes.items():
        setattr(row, key, value)
    if archived is not None:
        row.archived_at = service.now() if archived else None
    what = {None: "geändert", True: "archiviert", False: "wiederhergestellt"}[archived]
    record_method(session, row, what)
    await session.commit()
    return row


def record_method(session, row: ShippingMethod, what: str) -> None:
    core_api.record_event(
        session,
        action="auftraege.shipping_method.updated",
        summary=f"Versandart „{row.name}“ {what}",
        entity_type="auftraege.shipping_method",
        entity_id=row.id,
    )


# ---------- Sendungen ----------


def tracking_link(template: str | None, number: str | None) -> str | None:
    if not template or not number:
        return None
    return template.replace("{nummer}", url_quote(number, safe=""))


def _values(s: Shipment, d: OrderDocument, template: str | None) -> dict:
    return {
        "id": s.id,
        "document_id": d.id,
        "document_number": d.number,
        "document_cancelled": d.cancelled_at is not None,
        "method_id": s.method_id,
        "method_name": s.method_name,
        "carrier": s.carrier,
        "pickup": s.pickup,
        "shipped_on": s.shipped_on,
        "tracking_number": s.tracking_number,
        "tracking_url": tracking_link(template, s.tracking_number) or s.tracking_url,
        "weight": s.weight,
        "cost": s.cost,
        "note": s.note,
        "has_label": s.label_file_id is not None,
        "label_state": s.label_state,
        "sent_at": s.sent_at,
    }


def _joined(*columns):
    return (
        select(Shipment, OrderDocument, ShippingMethod.tracking_url, *columns)
        .join(OrderDocument, OrderDocument.id == Shipment.document_id)
        .join(ShippingMethod, ShippingMethod.id == Shipment.method_id)
    )


async def shipments_of(session: AsyncSession, order_id: uuid.UUID) -> list[ShipmentOut]:
    rows = await session.execute(
        _joined()
        .where(Shipment.order_id == order_id)
        .order_by(Shipment.shipped_on, Shipment.created_at)
    )
    return [ShipmentOut(**_values(s, d, url)) for s, d, url in rows]


async def load_order(session, order_id: uuid.UUID) -> Order:
    order = await session.get(Order, order_id)
    if order is None:
        raise HTTPException(404, "Auftrag nicht gefunden")
    return order


async def load_shipment(session, shipment_id: uuid.UUID) -> tuple[Shipment, Order]:
    row = await session.get(Shipment, shipment_id, with_for_update=True)
    if row is None:
        raise HTTPException(404, "Sendung nicht gefunden")
    return row, await load_order(session, row.order_id)


async def order_out(session, order: Order) -> OrderShipments:
    from . import labels

    party = await core_api.get_party(session, order.party_id)
    lines = [x.strip() for x in service.delivery_address(order, party).splitlines() if x.strip()]
    if lines and party is not None and party.display_name not in lines:
        lines.insert(0, party.display_name)  # die Anschrift im Stamm steht ohne Namen
    return OrderShipments(
        address=lines,
        recipient=labels.parse_recipient(lines, party),
        sendcloud=await labels.account(session) is not None,
        items=await shipments_of(session, order.id),
    )


def record(session, order: Order, what: str, summary: str) -> None:
    core_api.record_event(
        session,
        action=f"auftraege.shipment.{what}",
        summary=f"Auftrag {order.number}: {summary}",
        entity_type=ENTITY,
        entity_id=order.id,
    )


def describe(row: Shipment) -> str:
    number = f", Sendungsnummer {row.tracking_number}" if row.tracking_number else ""
    return f"{row.method_name}{number}"


async def _apply(session, row: Shipment, changes: dict) -> None:
    for key in ("method_id", "shipped_on"):
        if key in changes and changes[key] is None:
            core_api.raise_errors([(("body", key), "Darf nicht leer sein")])
    if "method_id" in changes and changes["method_id"] != row.method_id:
        method = await session.get(ShippingMethod, changes["method_id"])
        if method is None or method.archived_at is not None:
            core_api.raise_errors([(("body", "method_id"), "Versandart nicht gefunden")])
        row.method_name, row.carrier, row.pickup = method.name, method.carrier, method.pickup
    if changes.get("tracking_number"):
        # auf Labels steht die Nummer in Gruppen
        number = "".join(changes["tracking_number"].split())
        if len(number) > 60:
            core_api.raise_errors([(("body", "tracking_number"), "Höchstens 60 Zeichen")])
        changes["tracking_number"] = number
    for key, value in changes.items():
        setattr(row, key, value)


@router.get("/orders/{order_id}/shipments", response_model=OrderShipments, dependencies=READ)
async def order_shipments(order_id: uuid.UUID, session: core_api.Session) -> OrderShipments:
    return await order_out(session, await load_order(session, order_id))


@router.post(
    "/orders/{order_id}/shipments",
    response_model=OrderShipments,
    status_code=201,
    dependencies=WRITE,
)
async def create_shipment(
    order_id: uuid.UUID, data: ShipmentIn, session: core_api.Session, auth: core_api.Auth
) -> OrderShipments:
    order = await load_order(session, order_id)
    doc = await session.get(OrderDocument, data.document_id, with_for_update=True)
    if doc is None or doc.order_id != order.id or doc.kind != "delivery_note":
        raise HTTPException(404, "Lieferschein nicht gefunden")
    if doc.cancelled_at is not None:
        raise HTTPException(409, "Der Lieferschein ist storniert")
    row = Shipment(order_id=order.id, document_id=doc.id, created_by=auth.user_id)
    changes = data.model_dump(exclude={"document_id"}, exclude_unset=True)
    await _apply(session, row, {"shipped_on": service.today()} | changes)
    session.add(row)
    record(session, order, "created", f"Sendung erfasst ({describe(row)})")
    await session.commit()
    return await order_out(session, order)


@router.patch("/shipments/{shipment_id}", response_model=OrderShipments, dependencies=WRITE)
async def update_shipment(
    shipment_id: uuid.UUID, data: ShipmentPatch, session: core_api.Session
) -> OrderShipments:
    row, order = await load_shipment(session, shipment_id)
    changes = data.model_dump(exclude_unset=True)
    if row.label_state is not None:
        # was auf dem gekauften Label steht, ändert sich hier nicht
        fixed = ("method_id", "tracking_number", "weight")
        if any(k in changes and changes[k] != getattr(row, k) for k in fixed):
            raise HTTPException(409, "Das Label ist gekauft. Zum Ändern stornieren und neu kaufen.")
    await _apply(session, row, changes)
    record(session, order, "updated", f"Sendung geändert ({describe(row)})")
    await session.commit()
    return await order_out(session, order)


@router.delete("/shipments/{shipment_id}", response_model=OrderShipments, dependencies=WRITE)
async def delete_shipment(shipment_id: uuid.UUID, session: core_api.Session) -> OrderShipments:
    """Falsch erfasste Sendung entfernen, samt Label."""
    row, order = await load_shipment(session, shipment_id)
    if row.label_state not in (None, "cancelled"):
        raise HTTPException(409, "Erst das Label stornieren, sonst wird es trotzdem berechnet")
    record(session, order, "deleted", f"Sendung entfernt ({describe(row)})")
    label = row.label_file_id
    await session.delete(row)
    await session.flush()
    if label is not None:
        await core_api.delete_file(session, label)
    await session.commit()
    return await order_out(session, order)


# ---------- Label ----------


@router.put("/shipments/{shipment_id}/label", response_model=OrderShipments, dependencies=WRITE)
async def upload_label(
    shipment_id: uuid.UUID,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
    file: Annotated[UploadFile, File()],
) -> OrderShipments:
    """Label als PDF ablegen; ersetzt ein vorhandenes. Nur intern, nie im Kundenportal."""
    row, order = await load_shipment(session, shipment_id)
    if row.label_state is not None:
        raise HTTPException(409, "Das Label kommt von Sendcloud und lässt sich nicht ersetzen")
    data = await file.read(MAX_LABEL_MB * 1024 * 1024 + 1)
    if len(data) > MAX_LABEL_MB * 1024 * 1024:
        core_api.raise_errors([(("body", "file"), f"Label höchstens {MAX_LABEL_MB} MB")])
    if data[:5] != b"%PDF-":
        core_api.raise_errors([(("body", "file"), "Bitte das Label als PDF hochladen")])
    stored = await core_api.save_file(
        session,
        request.app.state.settings,
        filename=f"Label_{order.number}.pdf",
        data=data,
        content_type="application/pdf",
        created_by=auth.user_id,
    )
    old, row.label_file_id = row.label_file_id, stored.id
    await session.flush()
    if old is not None:
        await core_api.delete_file(session, old)
    record(session, order, "label", f"Label abgelegt ({describe(row)})")
    await session.commit()
    return await order_out(session, order)


@router.get("/shipments/{shipment_id}/label", dependencies=READ)
async def get_label(
    shipment_id: uuid.UUID, request: Request, session: core_api.Session
) -> Response:
    row = await session.get(Shipment, shipment_id)
    if row is None or row.label_file_id is None:
        raise HTTPException(404, "Label nicht gefunden")
    info, data = await core_api.read_file(session, request.app.state.settings, row.label_file_id)
    return Response(
        content=data,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{url_quote(info.filename)}",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


async def label_files(session, order_ids) -> dict[uuid.UUID, list[uuid.UUID]]:
    """Dateien der Labels je Auftrag, zum Entfernen und für die Auskunft."""
    found: dict[uuid.UUID, list[uuid.UUID]] = {}
    for order_id, file_id in await session.execute(
        select(Shipment.order_id, Shipment.label_file_id)
        .where(Shipment.order_id.in_(order_ids), Shipment.label_file_id.is_not(None))
        .order_by(Shipment.created_at)
    ):
        found.setdefault(order_id, []).append(file_id)
    return found


async def remove_all(session, order_id: uuid.UUID) -> None:
    """Sendungen samt Labels entfernen, bevor der Auftrag gelöscht wird."""
    rows = list(await session.scalars(select(Shipment).where(Shipment.order_id == order_id)))
    for row in rows:
        await session.delete(row)
    await session.flush()
    for file_id in [r.label_file_id for r in rows if r.label_file_id is not None]:
        await core_api.delete_file(session, file_id)


# ---------- Versandmail ----------


@router.post("/orders/{order_id}/shipments/mail", response_model=OrderShipments, dependencies=WRITE)
async def send_mail(
    order_id: uuid.UUID, data: ShipmentMail, session: core_api.Session, auth: core_api.Auth
) -> OrderShipments:
    """Versandmail mit dem Text aus der Oberfläche, auf Wunsch mit den Lieferscheinen."""
    order = await load_order(session, order_id)
    wanted = set(data.shipment_ids)
    rows = list(
        await session.scalars(
            select(Shipment)
            .where(Shipment.order_id == order.id, Shipment.id.in_(wanted))
            .with_for_update()
        )
    )
    if len(rows) != len(wanted):
        raise HTTPException(404, "Sendung nicht gefunden")
    if any(r.label_state not in (None, "bought") for r in rows):
        raise HTTPException(409, "Zu einer Sendung gibt es kein gültiges Label")
    docs = list(
        await session.scalars(
            select(OrderDocument)
            .where(OrderDocument.id.in_({r.document_id for r in rows}))
            .order_by(OrderDocument.revision)
        )
    )
    if any(d.cancelled_at is not None for d in docs):
        raise HTTPException(409, "Der Lieferschein ist storniert")
    to = [str(x) for x in data.to]
    try:
        await core_api.enqueue_mail(
            session,
            purpose="offer",
            to=to,
            cc=[str(x) for x in data.cc],
            bcc=[auth.email] if data.bcc_me else [],
            subject=data.subject,
            body=data.body,
            party_id=order.party_id,
            created_by=auth.user_id,
            attachments=[d.file_id for d in docs] if data.attach_delivery_note else [],
        )
    except core_api.MailNotConfigured as exc:
        await session.rollback()
        raise HTTPException(
            422, "Kein Mailkonto eingerichtet (System → E-Mail, Zweck „Angebote“ oder „Allgemein“)"
        ) from exc
    for row in rows:
        row.sent_at = service.now()
    record(session, order, "sent", f"Versandmail an {', '.join(to)} gesendet")
    await session.commit()
    return await order_out(session, order)


# ---------- Übersicht ----------


@router.get("/shipments", response_model=ShipmentList, dependencies=READ)
async def list_shipments(
    session: core_api.Session,
    q: Annotated[str | None, Query(max_length=100)] = None,
    shipped_from: date | None = None,
    shipped_to: date | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ShipmentList:
    conditions = []
    if q and q.strip():
        like = core_api.like_pattern(q)
        parties = [p.id for p in await core_api.search_parties(session, q, limit=200)]
        conditions.append(
            or_(
                Shipment.tracking_number.ilike(core_api.like_pattern("".join(q.split()))),
                Order.number.ilike(like),
                OrderDocument.number.ilike(like),
                Order.party_id.in_(parties),
            )
        )
    if shipped_from:
        conditions.append(Shipment.shipped_on >= shipped_from)
    if shipped_to:
        conditions.append(Shipment.shipped_on <= shipped_to)
    query = _joined(Order).join(Order, Order.id == Shipment.order_id).where(*conditions)
    total = await session.scalar(select(func.count()).select_from(query.subquery()))
    rows = (
        await session.execute(
            query.order_by(Shipment.shipped_on.desc(), Shipment.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    names = await core_api.party_names(session, [o.party_id for *_, o in rows])
    month = func.to_char(Shipment.shipped_on, "YYYY-MM")
    months = await session.execute(
        select(month, func.count(), func.coalesce(func.sum(Shipment.cost), 0))
        .join(OrderDocument, OrderDocument.id == Shipment.document_id)
        .where(
            Shipment.pickup.is_(False),
            OrderDocument.cancelled_at.is_(None),
            func.coalesce(Shipment.label_state, "").not_in(("pending", "cancelled")),
        )
        .group_by(month)
        .order_by(month.desc())
        .limit(12)
    )
    return ShipmentList(
        items=[
            ShipmentHit(
                **_values(s, d, url),
                order_id=o.id,
                order_number=o.number,
                party_name=names.get(o.party_id, ""),
            )
            for s, d, url, o in rows
        ],
        total=total or 0,
        months=[ShipmentMonth(month=m, count=n, cost=c) for m, n, c in months],
    )
