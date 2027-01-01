"""REST-API Märkte: /api/maerkte/…"""

import uuid
from collections import Counter, defaultdict
from datetime import date

from auvo_erp import core_api
from auvo_erp_artikel import public as artikel
from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from . import assortment, closing, deposits, pos, printing, service
from .models import SECRET_PURPOSE, AssortmentItem, Closing, Market, PosAccount, Sale, SaleLine
from .schemas import (
    AccountIn,
    AccountOut,
    AssignIn,
    AssignOut,
    AssortmentIn,
    AssortmentOut,
    ClosingIn,
    ClosingView,
    CopyIn,
    CopyOut,
    DayTotals,
    FetchOut,
    InvoiceHit,
    ItemHit,
    LeftoverOut,
    LineOut,
    MarketDetail,
    MarketIn,
    MarketOut,
    PushOut,
    QuantitiesIn,
    SaleOut,
    Totals,
    VariantHit,
)

READ = [core_api.require("maerkte.read")]
WRITE = [core_api.require("maerkte.write")]

router = APIRouter(tags=["Märkte"])


def _conflict(message: str) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, message)


# ---------- Zugang zu PayPal POS ----------


@router.get("/account", response_model=AccountOut, dependencies=READ)
async def get_account(session: core_api.Session) -> AccountOut:
    row = await service.account(session)
    return AccountOut(connected=row is not None, client_id=row.client_id if row else None)


@router.put("/account", response_model=AccountOut, dependencies=WRITE)
async def save_account(data: AccountIn, request: Request, session: core_api.Session) -> AccountOut:
    """Zugang speichern, nur wenn PayPal POS ihn annimmt."""
    try:
        missing = await pos.missing_scopes(await pos.token(data.client_id, data.key))
    except pos.PosError as exc:
        raise _conflict(str(exc)) from exc
    row = await service.account(session)
    encrypted = core_api.encrypt_text(request.app.state.settings, SECRET_PURPOSE, data.key)
    if row is None:
        session.add(PosAccount(client_id=data.client_id, key_encrypted=encrypted))
    else:
        row.client_id, row.key_encrypted = data.client_id, encrypted
    await session.commit()
    return AccountOut(connected=True, client_id=data.client_id, missing=missing)


@router.post("/account/test", response_model=AccountOut, dependencies=WRITE)
async def test_account(request: Request, session: core_api.Session) -> AccountOut:
    row = await service.account(session)
    try:
        access = await service.access(session, request.app.state.settings)
        missing = await pos.missing_scopes(access)
    except (pos.PosError, service.MarketError) as exc:
        raise _conflict(str(exc)) from exc
    return AccountOut(connected=True, client_id=row.client_id, missing=missing)


@router.delete("/account", status_code=204, dependencies=WRITE)
async def delete_account(session: core_api.Session) -> None:
    row = await service.account(session)
    if row is not None:
        await session.delete(row)
        await session.commit()


# ---------- Märkte ----------


async def _market(session, market_id: uuid.UUID, *, lock: bool = False) -> Market:
    stmt = select(Market).where(Market.id == market_id)
    row = await session.scalar(stmt.with_for_update() if lock else stmt)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Markt nicht gefunden")
    return row


def _add(t: Totals, s: Sale) -> None:
    if s.refund:
        t.refunds += 1
    else:
        t.count += 1
    t.amount += s.amount
    t.cash += s.cash
    t.card += s.card
    t.other += s.other


async def _outs(session, rows: list[Market]) -> list[MarketOut]:
    totals: dict[uuid.UUID, Totals] = defaultdict(Totals)
    ids = [m.id for m in rows]
    for s in await session.scalars(select(Sale).where(Sale.market_id.in_(ids))):
        _add(totals[s.market_id], s)
    opened = dict(
        (
            await session.execute(
                select(Sale.market_id, func.count())
                .join(SaleLine, SaleLine.sale_id == Sale.id)
                .where(Sale.market_id.in_(ids), SaleLine.assignment == "open")
                .group_by(Sale.market_id)
            )
        ).all()
    )
    return [
        MarketOut(
            id=m.id,
            name=m.name,
            location=m.location,
            date_from=m.date_from,
            date_to=m.date_to,
            booth_fee=m.booth_fee,
            note=m.note,
            fetched_at=m.fetched_at,
            totals=totals[m.id],
            open_lines=opened.get(m.id, 0),
        )
        for m in rows
    ]


@router.get("/markets", response_model=list[MarketOut], dependencies=READ)
async def list_markets(session: core_api.Session) -> list[MarketOut]:
    rows = await session.scalars(select(Market).order_by(Market.date_from.desc()))
    return await _outs(session, list(rows))


async def _apply(session, market: Market, data: MarketIn) -> None:
    other = await session.scalar(
        select(Market.name).where(
            Market.id != market.id,
            Market.date_from <= data.date_to,
            Market.date_to >= data.date_from,
        )
    )
    if other is not None:  # sonst wäre offen, zu welchem Markt ein Verkauf gehört
        raise _conflict(f"An diesen Tagen ist schon der Markt „{other}“")
    market.name, market.location = data.name, data.location or None
    market.date_from, market.date_to = data.date_from, data.date_to
    market.booth_fee, market.note = data.booth_fee, data.note or None


@router.post("/markets", response_model=MarketOut, status_code=201, dependencies=WRITE)
async def create_market(data: MarketIn, session: core_api.Session) -> MarketOut:
    market = Market(id=uuid.uuid4())
    await _apply(session, market, data)
    session.add(market)
    await session.commit()
    return (await _outs(session, [market]))[0]


@router.get("/markets/{market_id}", response_model=MarketDetail, dependencies=READ)
async def get_market(market_id: uuid.UUID, session: core_api.Session) -> MarketDetail:
    market = await _market(session, market_id)
    out = (await _outs(session, [market]))[0]
    sales = list(
        await session.scalars(
            select(Sale)
            .where(Sale.market_id == market_id)
            .options(selectinload(Sale.lines))
            .order_by(Sale.sold_at.desc(), Sale.number.desc())
        )
    )
    lines = [x for s in sales for x in s.lines]
    opened = Counter(_product(x) for x in lines if x.assignment == "open")
    live = await deposits.payments(session, lines)
    items = {}
    for item_id in {x.item_id for x in lines if x.item_id}:
        items[item_id] = await artikel.get_item(session, item_id)
    days: dict = {}
    sale_outs = []
    for s in sales:
        day = service.day_of(s.sold_at)
        _add(days.setdefault(day, DayTotals(day=day)), s)
        sale_outs.append(
            SaleOut(
                id=s.id,
                number=s.number,
                sold_at=s.sold_at,
                day=day,
                amount=s.amount,
                cash=s.cash,
                card=s.card,
                other=s.other,
                refund=s.refund,
                lines=[
                    _line(x, items.get(x.item_id), opened, live.get(x.payment_id)) for x in s.lines
                ],
            )
        )
    return MarketDetail(**out.model_dump(), days=[days[d] for d in sorted(days)], sales=sale_outs)


def _product(line: SaleLine) -> tuple[str | None, str]:
    return line.variant_uuid, line.name


def _line(x: SaleLine, item: artikel.ItemInfo | None, opened: Counter, payment) -> LineOut:
    return LineOut(
        id=x.id,
        name=x.name,
        comment=x.comment,
        quantity=x.quantity,
        amount=x.amount,
        assignment=x.assignment,
        item_id=x.item_id,
        item_number=item.number if item else None,
        item_name=item.display_name if item else None,
        invoice_id=x.invoice_id,
        # None: die Zahlung wurde in der Rechnung entfernt, der Betrag zählt wieder hier
        invoice_number=(payment.invoice_number or "Rechnung") if payment else None,
        stock_booked=x.stock_booked,
        same_open=opened[_product(x)] - 1 if x.assignment == "open" else 0,
    )


@router.put("/markets/{market_id}", response_model=MarketOut, dependencies=WRITE)
async def update_market(
    market_id: uuid.UUID, data: MarketIn, session: core_api.Session
) -> MarketOut:
    market = await _market(session, market_id, lock=True)
    if data.date_from > market.date_from or data.date_to < market.date_to:
        outside = await session.scalar(
            select(func.count()).where(
                Sale.market_id == market_id,
                Sale.refund.is_(False),
                (Sale.sold_at < service.midnight(data.date_from))
                | (Sale.sold_at >= service.midnight(data.date_to + service.ONE_DAY)),
            )
        )
        if outside:
            raise _conflict("An den weggelassenen Tagen gibt es schon übernommene Verkäufe")
    await _apply(session, market, data)
    await session.commit()
    return (await _outs(session, [market]))[0]


@router.delete("/markets/{market_id}", status_code=204, dependencies=WRITE)
async def delete_market(market_id: uuid.UUID, session: core_api.Session) -> None:
    """Markt mit seinen übernommenen Verkäufen löschen; in PayPal POS bleibt alles.
    Nicht, solange Abgleiche, Lagerbuchungen oder Anzahlungen daran hängen."""
    market = await _market(session, market_id, lock=True)
    if await session.scalar(select(func.count()).where(Closing.market_id == market_id)):
        raise _conflict("Zu diesem Markt gibt es Kassenberichte; sie sind aufzubewahren")
    tied = await session.scalar(
        select(func.count())
        .select_from(SaleLine)
        .join(Sale, Sale.id == SaleLine.sale_id)
        .where(
            Sale.market_id == market_id,
            SaleLine.stock_booked | (SaleLine.assignment == "deposit"),
        )
    )
    if tied:
        raise _conflict("Bitte zuerst Lagerbuchung und Anzahlungen zurücknehmen")
    await session.delete(market)
    await session.commit()


@router.post("/markets/{market_id}/fetch", response_model=FetchOut, dependencies=WRITE)
async def fetch_sales(
    market_id: uuid.UUID, request: Request, session: core_api.Session
) -> FetchOut:
    market = await _market(session, market_id, lock=True)
    try:
        added, warning = await service.fetch(session, request.app.state.settings, market)
    except (pos.PosError, service.MarketError) as exc:
        await session.rollback()
        raise _conflict(str(exc)) from exc
    await session.commit()
    return FetchOut(added=added, warning=warning)


# ---------- Sortiment ----------


@router.get(
    "/markets/{market_id}/assortment", response_model=list[AssortmentOut], dependencies=READ
)
async def get_assortment(market_id: uuid.UUID, session: core_api.Session) -> list[AssortmentOut]:
    await _market(session, market_id)
    return await assortment.rows(session, market_id)


@router.put("/markets/{market_id}/assortment/{item_id}", status_code=204, dependencies=WRITE)
async def put_assortment(
    market_id: uuid.UUID, item_id: uuid.UUID, data: AssortmentIn, session: core_api.Session
) -> None:
    """Artikel ins Sortiment nehmen oder Menge, Preis und „gepackt“ ändern."""
    await _market(session, market_id, lock=True)
    row = await assortment.find(session, market_id, item_id)
    if row is None:
        row = await _new_entry(session, market_id, item_id)
    row.quantity, row.price, row.packed = data.quantity, data.price, data.packed
    await session.commit()


async def _new_entry(session, market_id: uuid.UUID, item_id: uuid.UUID) -> AssortmentItem:
    item = await artikel.get_item(session, item_id)
    if item is None or item.archived or not item.can_sell:
        core_api.raise_errors([(("path", "item_id"), "Artikel nicht gefunden")])
    if item.parent_id is None and await artikel.variants_of(session, item_id):
        core_api.raise_errors([(("path", "item_id"), "Bitte eine Variante wählen")])
    row = AssortmentItem(market_id=market_id, item_id=item_id, packed=False)
    session.add(row)
    return row


@router.put("/markets/{market_id}/assortment", status_code=204, dependencies=WRITE)
async def put_quantities(
    market_id: uuid.UUID, data: QuantitiesIn, session: core_api.Session
) -> None:
    """Mengen mehrerer Artikel (z. B. aller Varianten) auf einmal; ohne Menge kommt der Artikel
    nicht mit. Preis und „gepackt“ bleiben, nicht genannte Artikel auch."""
    await _market(session, market_id, lock=True)
    # doppelt genannt: die letzte Angabe zählt
    for item_id, quantity in {i.item_id: i.quantity for i in data.items}.items():
        row = await assortment.find(session, market_id, item_id)
        if quantity is None:
            if row is not None:
                await session.delete(row)
            continue
        if row is None:
            row = await _new_entry(session, market_id, item_id)
        row.quantity = quantity
    await session.commit()


@router.delete("/markets/{market_id}/assortment/{item_id}", status_code=204, dependencies=WRITE)
async def delete_assortment(
    market_id: uuid.UUID, item_id: uuid.UUID, session: core_api.Session
) -> None:
    row = await assortment.find(session, market_id, item_id)
    if row is not None:
        await session.delete(row)
        await session.commit()


@router.post("/markets/{market_id}/assortment/copy", response_model=CopyOut, dependencies=WRITE)
async def copy_assortment(market_id: uuid.UUID, data: CopyIn, session: core_api.Session) -> CopyOut:
    """Sortiment eines anderen Markts übernehmen; schon vorhandene Artikel bleiben."""
    await _market(session, market_id, lock=True)
    await _market(session, data.market_id)
    added = await assortment.copy(session, data.market_id, market_id)
    await session.commit()
    return CopyOut(added=added)


@router.post("/markets/{market_id}/push", response_model=PushOut, dependencies=WRITE)
async def push_assortment(
    market_id: uuid.UUID, request: Request, session: core_api.Session
) -> PushOut:
    """Sortiment mit Marktpreisen in die App übertragen, dazu „Sonstiges“ und „Anzahlung“."""
    await _market(session, market_id)
    try:
        return await assortment.push(session, request.app.state.settings, market_id)
    except (pos.PosError, service.MarketError) as exc:
        raise _conflict(str(exc)) from exc


@router.get("/leftovers", response_model=list[LeftoverOut], dependencies=READ)
async def get_leftovers(session: core_api.Session) -> list[LeftoverOut]:
    """Einzelprodukte der App, die ein gemeinsames Produkt mit Varianten ersetzt hat."""
    return [
        LeftoverOut(number=item.number, name=item.display_name)
        for _, item in await assortment.leftovers(session)
    ]


@router.delete("/leftovers", status_code=204, dependencies=WRITE)
async def clear_leftovers(session: core_api.Session) -> None:
    """Der Benutzer hat sie in der App gelöscht. Die Kennungen bleiben für frühere Verkäufe."""
    for row, _ in await assortment.leftovers(session):
        row.pushed = row.pushed_at = None
    await session.commit()


@router.get("/markets/{market_id}/print/{kind}", dependencies=READ)
async def print_document(
    market_id: uuid.UUID,
    kind: printing.Kind,
    request: Request,
    session: core_api.Session,
    count: int = Query(20, ge=1, le=100),
) -> Response:
    """PDF: Packliste, Preisschilder oder `count` Bestellzettel bzw. Notbelege."""
    market = await _market(session, market_id)
    try:
        data = await printing.render(session, request.app.state.settings, market, kind, count)
    except (core_api.DocumentError, core_api.PdfError) as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except service.MarketError as exc:
        raise _conflict(str(exc)) from exc
    return Response(
        data,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{kind}.pdf"'},
    )


# ---------- Zuordnung ----------


@router.put("/lines/{line_id}/assignment", response_model=AssignOut, dependencies=WRITE)
async def assign_line(
    line_id: uuid.UUID, data: AssignIn, session: core_api.Session, auth: core_api.Auth
) -> AssignOut:
    line = await session.get(SaleLine, line_id, with_for_update=True)
    if line is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Verkauf nicht gefunden")
    if line.stock_booked:
        raise _conflict("Schon vom Lager abgebucht; bitte zuerst die Abbuchung zurücknehmen")
    if "deposit" in (line.assignment, data.assignment):
        _may_pay(auth)
        try:
            if data.assignment == "deposit":
                sale = await session.get(Sale, line.sale_id)
                await deposits.assign(session, line, sale, data.invoice_id, auth.user_id)
                await session.commit()
                return AssignOut(changed=1)
            await deposits.release(session, line)
        except service.MarketError as exc:
            await session.rollback()
            raise _conflict(str(exc)) from exc
    if data.item_id is not None and await artikel.get_item(session, data.item_id) is None:
        core_api.raise_errors([(("body", "item_id"), "Artikel nicht gefunden")])
    rows = [line]
    if data.same:
        sale = await session.get(Sale, line.sale_id)
        rows += await session.scalars(
            select(SaleLine)
            .join(Sale, Sale.id == SaleLine.sale_id)
            .where(
                Sale.market_id == sale.market_id,
                SaleLine.id != line.id,
                SaleLine.assignment == "open",
                SaleLine.name == line.name,
                SaleLine.variant_uuid.is_not_distinct_from(line.variant_uuid),
            )
        )
    for row in rows:
        row.assignment, row.item_id = data.assignment, data.item_id
    await session.commit()
    return AssignOut(changed=len(rows))


def _may_pay(auth) -> None:
    if not core_api.has_permission(auth, "rechnungen.payments"):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Für Anzahlungen fehlt das Recht „Zahlungen erfassen“"
        )


@router.get("/invoices", response_model=list[InvoiceHit], dependencies=WRITE)
async def search_invoices(
    session: core_api.Session, auth: core_api.Auth, q: str = Query("", max_length=100)
) -> list[InvoiceHit]:
    """Offene Rechnungen für eine Anzahlung, Abschlagsrechnungen zuerst."""
    _may_pay(auth)
    return [
        InvoiceHit(
            id=inv.id,
            number=inv.number,
            kind=inv.kind,
            party_name=name,
            order_number=inv.order_number,
            open_amount=inv.amount_due - inv.paid_amount,
        )
        for inv, name in await deposits.open_invoices(session, q)
    ]


# ---------- Abschluss ----------


@router.get("/markets/{market_id}/closing", response_model=ClosingView, dependencies=READ)
async def get_closing(market_id: uuid.UUID, session: core_api.Session) -> ClosingView:
    market = await _market(session, market_id)
    sales = await closing.sales_of(session, market_id)
    return ClosingView(
        days=await closing.days(session, market, sales),
        stock=await closing.stock_state(session, sales),
        result=await closing.result(session, market, sales),
    )


@router.put("/markets/{market_id}/closings/{day}", status_code=204, dependencies=WRITE)
async def put_closing(
    market_id: uuid.UUID,
    day: date,
    data: ClosingIn,
    session: core_api.Session,
    auth: core_api.Auth,
) -> None:
    """Kassenabgleich eines Tages speichern; die Barverkäufe kommen aus den Verkäufen."""
    market = await _market(session, market_id, lock=True)
    cash = closing.cash_by_day(await closing.sales_of(session, market_id))
    if not market.date_from <= day <= market.date_to and not cash[day]:
        raise _conflict("An diesem Tag war kein Markt")
    if day > service.day_of(service.now()):
        raise _conflict("Dieser Tag kommt erst noch")
    row = await closing.find(session, market_id, day)
    if row is None:
        row = Closing(market_id=market_id, day=day, created_by=auth.user_id)
        session.add(row)
    row.opening, row.paid_in, row.paid_out = data.opening, data.paid_in, data.paid_out
    row.counted, row.note, row.cash_sales = data.counted, data.note or None, cash[day]
    row.updated_at = service.now()
    await session.commit()


@router.get("/markets/{market_id}/closings/{day}/print", dependencies=READ)
async def print_closing(
    market_id: uuid.UUID, day: date, request: Request, session: core_api.Session
) -> Response:
    """Kassenbericht als PDF."""
    market = await _market(session, market_id)
    row = await closing.find(session, market_id, day)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Kein Abgleich für diesen Tag")
    try:
        data = await printing.cash_report(
            session, request.app.state.settings, market, row, closing.expected(row)
        )
    except (core_api.DocumentError, core_api.PdfError) as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    return Response(
        data,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="kassenbericht-{day}.pdf"'},
    )


@router.post("/markets/{market_id}/stock", status_code=204, dependencies=WRITE)
async def book_stock(market_id: uuid.UUID, session: core_api.Session, auth: core_api.Auth) -> None:
    """Verkäufe vom Lager abbuchen, soweit noch nicht geschehen."""
    market = await _market(session, market_id, lock=True)
    try:
        await closing.book_stock(session, market, auth.user_id)
    except service.MarketError as exc:
        await session.rollback()
        raise _conflict(str(exc)) from exc
    await session.commit()


@router.delete("/markets/{market_id}/stock", status_code=204, dependencies=WRITE)
async def undo_stock(market_id: uuid.UUID, session: core_api.Session, auth: core_api.Auth) -> None:
    market = await _market(session, market_id, lock=True)
    try:
        await closing.undo_stock(session, market, auth.user_id)
    except service.MarketError as exc:
        await session.rollback()
        raise _conflict(str(exc)) from exc
    await session.commit()


@router.get("/items", response_model=list[ItemHit], dependencies=WRITE)
async def search_items(
    session: core_api.Session, q: str = Query("", max_length=100), grouped: bool = False
) -> list[ItemHit]:
    """Artikel und Varianten für die Zuordnung. `grouped` (für das Sortiment): Passen mehrere
    Varianten eines Artikels, steht dafür einmal der Grundartikel."""
    if not q.strip():
        return []
    found = [
        i
        for i in await artikel.search_items(session, q, limit=200 if grouped else 20)
        if i.can_sell
    ]
    counts = Counter(i.parent_id for i in found if grouped and i.parent_id)
    out: dict[uuid.UUID, ItemHit] = {}
    for i in found:
        many = counts[i.parent_id] > 1
        if many and i.parent_id in out:
            continue
        if many and (parent := await artikel.get_item(session, i.parent_id)) is not None:
            i = parent
        out[i.id] = ItemHit(
            id=i.id,
            number=i.number,
            name=i.display_name,
            price_gross=i.price_gross,
            has_variants=many,
        )
        if len(out) == 20:
            break
    return list(out.values())


@router.get("/items/{item_id}/variants", response_model=list[VariantHit], dependencies=WRITE)
async def item_variants(item_id: uuid.UUID, session: core_api.Session) -> list[VariantHit]:
    """Verkäufliche Varianten eines Grundartikels in der Reihenfolge der Ausprägungen."""
    found = [
        v
        for v in await artikel.variants_of(session, item_id)
        if v.info.can_sell and not v.info.archived
    ]
    stock = await assortment.stocks(session, [v.info.id for v in found])
    return [
        VariantHit(
            id=v.info.id,
            number=v.info.number,
            label=v.info.variant_label or v.info.name,
            price_gross=v.info.price_gross,
            stock=stock.get(v.info.id),
        )
        for v in sorted(found, key=lambda v: (v.positions, v.info.number))
    ]
