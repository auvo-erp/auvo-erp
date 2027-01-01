"""Labels über Sendcloud kaufen und stornieren (seit 0.90).

Ein Kauf kostet Geld und lässt sich nicht zurückrollen. Deshalb steht die Sendung als `pending`
in der Datenbank, bevor die Anfrage hinausgeht. Kommt keine klare Antwort, bleibt sie so stehen,
und der Benutzer sieht bei Sendcloud nach (`check`). Von selbst wird nie noch einmal gekauft.
"""

import re
import uuid
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from auvo_erp import core_api
from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import select

from . import sendcloud, service, shipping
from .models import CarrierAccount, OrderDocument, Shipment, ShippingMethod
from .schemas import (
    AccountIn,
    AccountOut,
    LabelBuy,
    LabelIn,
    LabelQuote,
    MethodOut,
    OptionOut,
    OptionsIn,
    OrderShipments,
    Recipient,
)

PURPOSE = "auftraege.sendcloud"
READ = [core_api.require("auftraege.read")]
WRITE = [core_api.require("auftraege.write")]
VAT = Decimal("1.19")
# so lange kann eine Anfrage noch unterwegs sein; vorher heißt „nicht gefunden“ nichts
WAIT = timedelta(minutes=2)

router = APIRouter(tags=["Aufträge"])


# ---------- Zugang ----------


async def account(session) -> CarrierAccount | None:
    return await session.scalar(select(CarrierAccount))


async def _access(session, request: Request) -> sendcloud.Access:
    row = await account(session)
    if row is None:
        raise HTTPException(409, "Sendcloud ist nicht verbunden (Verkauf → Versand → Sendcloud)")
    secret = core_api.decrypt_text(request.app.state.settings, PURPOSE, row.secret_encrypted)
    return sendcloud.Access(row.public_key, secret)


async def _sender(session) -> dict:
    company = await core_api.company(session)
    if company is None or not (company.street and company.postal_code and company.city):
        raise HTTPException(409, "In den Firmendaten fehlt die Anschrift (System → Firma)")
    out = {
        "name": company.name,
        "company_name": company.name,
        **split_street(company.street),
        "address_line_2": company.street2,
        "postal_code": company.postal_code,
        "city": company.city,
        "country_code": company.country or "DE",
        "email": company.email,
        "phone_number": company.phone,
    }
    return {k: v for k, v in out.items() if v}


def split_street(street: str) -> dict[str, str]:
    """„Hafenstraße 3a“ in Straße und Hausnummer; ohne erkennbare Nummer alles in der Straße."""
    m = re.fullmatch(r"(.*\S)\s+(\d+\s?[a-zA-Z]?(?:\s?[-/+]\s?\d+\s?[a-zA-Z]?)?)", street.strip())
    if m is None:
        return {"address_line_1": street.strip()}
    return {"address_line_1": m[1], "house_number": m[2]}


@router.get("/sendcloud/account", response_model=AccountOut, dependencies=READ)
async def get_account(session: core_api.Session) -> AccountOut:
    row = await account(session)
    return AccountOut(connected=row is not None, public_key=row.public_key if row else None)


@router.put("/sendcloud/account", response_model=AccountOut, dependencies=WRITE)
async def save_account(data: AccountIn, request: Request, session: core_api.Session) -> AccountOut:
    """Schlüssel speichern, nur wenn Sendcloud sie annimmt."""
    access = sendcloud.Access(data.public_key, data.secret_key)
    try:
        await sendcloud.options(access, await _sender(session))
    except sendcloud.SendcloudError as exc:
        raise HTTPException(409, str(exc)) from exc
    secret = core_api.encrypt_text(request.app.state.settings, PURPOSE, data.secret_key)
    row = await account(session)
    if row is None:
        session.add(CarrierAccount(public_key=data.public_key, secret_encrypted=secret))
    else:
        row.public_key, row.secret_encrypted = data.public_key, secret
    await session.commit()
    return AccountOut(connected=True, public_key=data.public_key)


@router.delete("/sendcloud/account", status_code=204, dependencies=WRITE)
async def delete_account(session: core_api.Session) -> None:
    waiting = await session.scalar(
        select(Shipment.id).where(Shipment.label_state.in_(("pending", "cancelling"))).limit(1)
    )
    if waiting is not None:
        raise HTTPException(
            409, "Zu einer Sendung steht die Antwort von Sendcloud noch aus. Erst dort nachsehen."
        )
    row = await account(session)
    if row is not None:
        await session.delete(row)
        await session.commit()


# ---------- Versandarten übernehmen ----------


async def _options(session, request: Request) -> list[sendcloud.Option]:
    access = await _access(session, request)
    try:
        return await sendcloud.options(access, await _sender(session))
    except sendcloud.SendcloudError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/sendcloud/options", response_model=list[OptionOut], dependencies=WRITE)
async def list_options(request: Request, session: core_api.Session) -> list[OptionOut]:
    """Versandarten aus dem Sendcloud-Konto; `added`: schon übernommen."""
    found = await _options(session, request)
    known = {(m.option_code, m.contract_id) for m in await shipping.methods(session)}
    return [
        OptionOut(
            code=o.code,
            name=o.name,
            carrier=o.carrier,
            contract_id=o.contract_id,
            contract_name=o.contract_name,
            max_weight=o.max_weight,
            dimensions=o.dimensions,
            test=o.code == sendcloud.TEST_CODE,
            added=(o.code, o.contract_id) in known,
        )
        for o in found
    ]


@router.post(
    "/sendcloud/options", response_model=list[MethodOut], status_code=201, dependencies=WRITE
)
async def add_options(
    data: OptionsIn, request: Request, session: core_api.Session
) -> list[ShippingMethod]:
    """Ausgewählte Versandarten übernehmen; schon vorhandene bleiben, wie sie sind."""
    found = {(o.code, o.contract_id): o for o in await _options(session, request)}
    existing = await shipping.methods(session, archived=True)
    known = {(m.option_code, m.contract_id): m for m in existing}
    position = max((m.position for m in existing), default=0)
    for key in dict.fromkeys((x.code, x.contract_id) for x in data.options):
        o = found.get(key)
        if o is None:
            raise HTTPException(404, "Versandart gibt es im Sendcloud-Konto nicht mehr")
        if key in known:
            known[key].archived_at = None
            continue
        position += 1
        row = ShippingMethod(
            position=position,
            name=o.name[:80],
            carrier=o.carrier[:40] or None,
            dimensions=o.dimensions,
            max_weight=o.max_weight,
            liability=o.insurance,
            tracking_url=shipping.DHL if o.carrier_code == "dhl_de" else None,
            option_code=o.code,
            contract_id=o.contract_id,
        )
        session.add(row)
        await session.flush()
        shipping.record_method(session, row, "aus Sendcloud übernommen")
    await session.commit()
    return await shipping.methods(session)


# ---------- Preis und Kauf ----------


async def _prepare(session, order_id: uuid.UUID, data: LabelIn):
    order = await shipping.load_order(session, order_id)
    doc = await session.get(OrderDocument, data.document_id)
    if doc is None or doc.order_id != order.id or doc.kind != "delivery_note":
        raise HTTPException(404, "Lieferschein nicht gefunden")
    if doc.cancelled_at is not None:
        raise HTTPException(409, "Der Lieferschein ist storniert")
    method = await session.get(ShippingMethod, data.method_id)
    if method is None or method.archived_at is not None or method.option_code is None:
        core_api.raise_errors([(("body", "method_id"), "Versandart nicht gefunden")])
    return order, doc, method


def _parcel(data: LabelIn) -> dict:
    out: dict = {"weight": {"value": f"{data.weight:f}", "unit": "kg"}}
    if data.length and data.width and data.height:
        sides = {k: f"{getattr(data, k):f}" for k in ("length", "width", "height")}
        out["dimensions"] = sides | {"unit": "cm"}
    return out


def _address(to: Recipient, needs: tuple[str, ...] = ()) -> dict:
    """Empfänger für Sendcloud; E-Mail und Telefon nur, wenn die Versandart sie verlangt."""
    out = {
        "name": to.contact or to.name,
        "company_name": to.name if to.contact else None,
        **split_street(to.street),
        "address_line_2": to.extra,
        "postal_code": to.postal_code,
        "city": to.city,
        "country_code": "DE",
        "email": to.email if "to_email" in needs else None,
        "phone_number": to.phone if "to_telephone" in needs else None,
    }
    return {k: v for k, v in out.items() if v}


async def _quote(access, sender: dict, method: ShippingMethod, data: LabelIn) -> sendcloud.Option:
    try:
        return await sendcloud.quote(
            access,
            sender,
            _address(data.recipient),
            _parcel(data),
            method.option_code,
            method.contract_id,
        )
    except sendcloud.SendcloudError as exc:
        raise HTTPException(409, str(exc)) from exc


def gross(net: Decimal) -> Decimal:
    return (net * VAT).quantize(Decimal("0.01"), ROUND_HALF_UP)


@router.post("/orders/{order_id}/shipments/quote", response_model=LabelQuote, dependencies=WRITE)
async def quote_label(
    order_id: uuid.UUID, data: LabelIn, request: Request, session: core_api.Session
) -> LabelQuote:
    """Aktueller Preis für dieses Paket. Kauft nichts und speichert nichts."""
    _, _, method = await _prepare(session, order_id, data)
    access = await _access(session, request)
    o = await _quote(access, await _sender(session), method, data)
    return LabelQuote(
        purchase_id=uuid.uuid4(),
        price=o.price,
        price_gross=gross(o.price) if o.price is not None else None,
        surcharges=o.surcharges,
        needs=list(o.needs),
    )


def _missing(data: LabelBuy, needs: tuple[str, ...]) -> None:
    given = {
        "to_email": (data.recipient.email, ("recipient", "email"), "E-Mail"),
        "to_telephone": (data.recipient.phone, ("recipient", "phone"), "Telefon"),
        "length": (data.length, ("length",), "Länge"),
        "width": (data.width, ("width",), "Breite"),
        "height": (data.height, ("height",), "Höhe"),
    }
    errors = [
        (("body", *given[n][1]), f"{given[n][2]} verlangt diese Versandart")
        for n in needs
        if not given[n][0]
    ]
    if errors:
        core_api.raise_errors(errors)


@router.post(
    "/orders/{order_id}/shipments/label", response_model=OrderShipments, dependencies=WRITE
)
async def buy_label(
    order_id: uuid.UUID,
    data: LabelBuy,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
) -> OrderShipments:
    """Label kaufen, zum bestätigten Preis. `purchase_id` aus der Preisabfrage verhindert, dass
    ein doppelter Klick zweimal kauft."""
    order, doc, method = await _prepare(session, order_id, data)
    if await session.get(Shipment, data.purchase_id) is not None:
        raise HTTPException(409, "Dieses Label wird schon gekauft. Bitte die Seite neu laden.")
    access = await _access(session, request)
    sender = await _sender(session)
    o = await _quote(access, sender, method, data)
    _missing(data, o.needs)
    if o.price is not None and (data.price is None or o.price > data.price):
        shown = core_api.format_money(o.price)
        raise HTTPException(409, f"Der Preis ist jetzt {shown} netto. Bitte neu bestätigen.")
    company = await core_api.company(session)
    cost = o.price
    if cost is not None and company is not None and company.small_business:
        cost = gross(cost)  # ohne Vorsteuerabzug zählt, was wirklich bezahlt wird
    row = Shipment(
        id=data.purchase_id,
        order_id=order.id,
        document_id=doc.id,
        method_id=method.id,
        method_name=method.name,
        carrier=method.carrier,
        shipped_on=data.shipped_on or service.today(),
        weight=data.weight,
        cost=cost,
        note=data.note,
        label_state="pending",
        created_by=auth.user_id,
    )
    session.add(row)
    shipping.record(session, order, "label_requested", f"Label wird gekauft ({method.name})")
    await session.commit()  # vor der Anfrage: So bleibt ein Kauf ohne Antwort sichtbar

    try:
        parcel = await sendcloud.buy(
            access,
            reference=str(data.purchase_id),
            sender=sender,
            to=_address(data.recipient, o.needs),
            parcel=_parcel(data),
            code=method.option_code,
            contract_id=method.contract_id,
            order_number=order.number or "",
        )
    except sendcloud.Uncertain:
        return await shipping.order_out(session, order)  # bleibt „pending“
    except sendcloud.SendcloudError as exc:
        await _drop(session, data.purchase_id, order)
        raise HTTPException(409, str(exc)) from exc
    await _apply(session, request, access, data.purchase_id, order, parcel, auth.user_id)
    return await shipping.order_out(session, order)


async def _drop(session, shipment_id: uuid.UUID, order) -> None:
    """Sicher nichts gekauft: Eintrag entfernen."""
    row = await session.get(Shipment, shipment_id, with_for_update=True)
    if row is not None and row.label_state == "pending":
        shipping.record(session, order, "label_failed", f"Kein Label gekauft ({row.method_name})")
        await session.delete(row)
    await session.commit()


async def _apply(session, request, access, shipment_id, order, parcel, user_id) -> None:
    """Antwort von Sendcloud übernehmen, das Label nachladen, wenn es fehlt."""
    if parcel.state == "failed":
        await _drop(session, shipment_id, order)
        raise HTTPException(
            409, parcel.message or "Der Paketdienst hat die Sendung nicht angenommen"
        )
    pdf = parcel.label
    if pdf is None and parcel.parcel_id is not None and parcel.state == "bought":
        pdf = await sendcloud.label(access, parcel.parcel_id)
    row = await session.get(Shipment, shipment_id, with_for_update=True, populate_existing=True)
    if row is None:
        raise HTTPException(
            409, "Die Sendung wurde inzwischen gelöscht. Das Label im Sendcloud-Konto stornieren."
        )
    before = row.label_state
    row.label_state = parcel.state
    row.external_id = parcel.external_id[:100]
    row.parcel_id = parcel.parcel_id
    row.tracking_number = parcel.tracking_number or row.tracking_number
    row.tracking_url = parcel.tracking_url or row.tracking_url
    if pdf is not None and row.label_file_id is None:
        stored = await core_api.save_file(
            session,
            request.app.state.settings,
            filename=f"Label_{order.number}.pdf",
            data=pdf,
            content_type="application/pdf",
            created_by=user_id,
        )
        row.label_file_id = stored.id
    if before != parcel.state:
        text = {
            "bought": "Label über Sendcloud gekauft",
            "cancelling": "Storno des Labels angefragt",
            "cancelled": "Label storniert",
        }[parcel.state]
        if before == "cancelling" and parcel.state == "bought":
            text = "Storno abgelehnt, das Label gilt weiter"
        shipping.record(
            session, order, f"label_{parcel.state}", f"{text} ({shipping.describe(row)})"
        )
    await session.commit()


@router.post(
    "/shipments/{shipment_id}/label/check", response_model=OrderShipments, dependencies=WRITE
)
async def check_label(
    shipment_id: uuid.UUID, request: Request, session: core_api.Session, auth: core_api.Auth
) -> OrderShipments:
    """Bei Sendcloud nachsehen: nach einem Kauf ohne Antwort, bei fehlendem Label oder ob der
    Storno durch ist."""
    row, order = await shipping.load_shipment(session, shipment_id)
    if row.label_state is None:
        raise HTTPException(409, "Dieses Label wurde nicht über Sendcloud gekauft")
    pending, fresh = row.label_state == "pending", service.now() - row.created_at < WAIT
    await session.commit()  # Sperre lösen, die Abfrage kann dauern
    access = await _access(session, request)
    try:
        parcel = await sendcloud.find(access, str(shipment_id))
    except sendcloud.SendcloudError as exc:
        raise HTTPException(409, str(exc)) from exc
    if parcel is None:
        if not pending:
            raise HTTPException(409, "Sendcloud kennt diese Sendung nicht mehr")
        if fresh:
            raise HTTPException(
                409, "Sendcloud kennt den Kauf noch nicht. Bitte in zwei Minuten noch einmal."
            )
        await _drop(session, shipment_id, order)
        return await shipping.order_out(session, order)
    await _apply(session, request, access, shipment_id, order, parcel, auth.user_id)
    return await shipping.order_out(session, order)


@router.post(
    "/shipments/{shipment_id}/label/cancel", response_model=OrderShipments, dependencies=WRITE
)
async def cancel_label(
    shipment_id: uuid.UUID, request: Request, session: core_api.Session
) -> OrderShipments:
    row, order = await shipping.load_shipment(session, shipment_id)
    if row.label_state != "bought" or not row.external_id:
        raise HTTPException(409, "Hier gibt es kein Label zu stornieren")
    external_id = row.external_id
    await session.commit()
    access = await _access(session, request)
    try:
        done = await sendcloud.cancel(access, external_id)
    except sendcloud.SendcloudError as exc:
        raise HTTPException(409, f"Nicht storniert. {exc}") from exc
    row, order = await shipping.load_shipment(session, shipment_id)
    row.label_state = "cancelled" if done else "cancelling"
    what = "Label storniert" if done else "Storno des Labels angefragt"
    shipping.record(
        session, order, f"label_{row.label_state}", f"{what} ({shipping.describe(row)})"
    )
    await session.commit()
    return await shipping.order_out(session, order)


# ---------- Empfänger aus der Lieferanschrift ----------


def parse_recipient(lines: list[str], party: core_api.PartyInfo | None) -> Recipient | None:
    """Vorbelegung aus den Zeilen der Lieferanschrift; None, wenn sie sich nicht deuten lässt.
    Der Benutzer prüft sie vor dem Kauf."""
    rows = list(lines)
    if rows and rows[-1].upper() in ("DE", "DEUTSCHLAND", "GERMANY"):
        rows.pop()
    m = re.fullmatch(r"(?:D-?\s?)?(\d{5})\s+(\S.*)", rows[-1]) if len(rows) >= 3 else None
    if m is None:
        return None
    rows.pop()
    # Straße: letzte Zeile mit Hausnummer, was danach kommt, ist ein Zusatz
    at = next((i for i in range(len(rows) - 1, 0, -1) if re.search(r"\d", rows[i])), len(rows) - 1)
    between = rows[1:at]
    return Recipient(
        name=rows[0][:100],
        contact=between[0][:100] if between else None,
        street=rows[at][:150],
        extra=", ".join([*between[1:], *rows[at + 1 :]])[:150] or None,
        postal_code=m[1],
        city=m[2][:100],
        email=party.email if party else None,
        phone=party.phone if party else None,
    )
