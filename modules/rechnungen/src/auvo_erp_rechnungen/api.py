"""REST-API für Rechnungen: /api/rechnungen/…"""

import hashlib
import uuid
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Literal
from urllib.parse import quote as url_quote

from auvo_erp import core_api
from auvo_erp_artikel import public as artikel
from auvo_erp_auftraege import public as auftraege
from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from sqlalchemy import and_, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from . import partial, proofs, service
from .models import Invoice, InvoiceFile, InvoiceLine, InvoiceTextBlock, Payment
from .schemas import (
    AdvanceHit,
    DashboardOpen,
    DashboardRevenue,
    EInvoiceCheck,
    FromOrderIn,
    InvoiceCreate,
    InvoiceList,
    InvoiceListItem,
    InvoiceOut,
    InvoicePatch,
    ItemHit,
    LastDunning,
    MonthRevenue,
    OpenInvoice,
    OrderHit,
    PartialLineOut,
    PartialState,
    PartySummary,
    PaymentIn,
    SendIn,
    SettingsOut,
    SlowestInvoice,
    TextIn,
    TextOut,
    TextPatch,
    WriteOffIn,
    YearRevenue,
)
from .search import matches

ENTITY = service.ENTITY
CENT = Decimal("0.01")
READ = [core_api.require("rechnungen.read")]
WRITE = [core_api.require("rechnungen.write")]
PAYMENTS = [core_api.require("rechnungen.payments")]
CANCEL = [core_api.require("rechnungen.cancel")]

router = APIRouter(tags=["Rechnungen"])

# proof: steuerfreie Lieferung, der Nachweis fehlt (seit 0.98)
StatusFilter = Literal["draft", "open", "overdue", "paid", "cancelled", "proof"]
KindFilter = Literal["invoice", "advance", "final", "cancellation", "credit_note"]
Sort = Literal["date", "-date", "due", "-due", "number", "-number", "total", "-total"]


def _conflict(message: str) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, message)


def _unprocessable(message: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, message)


async def _commit(session) -> None:
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        text = str(exc.orig)
        if "uq_rechnungen_invoices_number" in text:
            raise _conflict(
                "Rechnungsnummer ist bereits vergeben (Startwert unter System → Nummernkreise "
                "prüfen)"
            ) from exc
        if "uq_rechnungen_texts_name" in text:
            raise _conflict("Textbaustein mit diesem Namen gibt es schon") from exc
        raise _conflict("Datenkonflikt beim Speichern") from exc


async def _load(session, invoice_id: uuid.UUID) -> Invoice:
    inv = await session.scalar(
        select(Invoice)
        .where(Invoice.id == invoice_id)
        .options(
            selectinload(Invoice.lines),
            selectinload(Invoice.deductions),
            selectinload(Invoice.payments),
            selectinload(Invoice.files),
            selectinload(Invoice.proofs),
        )
        .execution_options(populate_existing=True)
    )
    if inv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Rechnung nicht gefunden")
    return inv


async def _out(session, invoice_id: uuid.UUID) -> InvoiceOut:
    return await service.invoice_out(session, await _load(session, invoice_id))


def _draft(inv: Invoice) -> None:
    if inv.status != "draft":
        raise _conflict("Festgeschriebene Rechnungen sind unveränderbar; Korrektur per Storno")


# ---------- Liste ----------


@router.get("/invoices", response_model=InvoiceList, dependencies=READ)
async def list_invoices(
    session: core_api.Session,
    q: Annotated[str | None, Query(description="Nummer, Betreff, Bestellnummer oder Kunde")] = None,
    status_: Annotated[StatusFilter | None, Query(alias="status")] = None,
    kind: KindFilter | None = None,
    party_id: uuid.UUID | None = None,
    order_id: uuid.UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    sort: Sort = "-date",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> InvoiceList:
    conditions = []
    if status_ == "open":
        conditions.append(Invoice.status.in_(service.OPEN))
    elif status_ == "overdue":
        conditions.append(
            and_(Invoice.status.in_(service.OPEN), Invoice.due_date < service.today())
        )
    elif status_ == "proof":
        conditions.append(proofs.missing())
    elif status_:
        conditions.append(Invoice.status == status_)
    if kind:
        conditions.append(Invoice.kind == kind)
    if party_id:
        conditions.append(Invoice.party_id == party_id)
    if order_id:
        conditions.append(Invoice.order_id == order_id)
    if date_from:
        conditions.append(Invoice.invoice_date >= date_from)
    if date_to:
        conditions.append(Invoice.invoice_date <= date_to)
    if q and q.strip():
        conditions.append(await matches(session, q))
    total = await session.scalar(select(func.count()).select_from(Invoice).where(*conditions))
    open_total = await session.scalar(
        select(func.coalesce(func.sum(Invoice.amount_due - Invoice.paid_amount), 0)).where(
            *conditions, Invoice.status.in_(service.OPEN)
        )
    )
    order_by = {
        "date": (Invoice.invoice_date.asc(), Invoice.number.asc().nulls_last()),
        "-date": (Invoice.invoice_date.desc(), Invoice.number.desc().nulls_first()),
        "due": (Invoice.due_date.asc(),),
        "-due": (Invoice.due_date.desc(),),
        "number": (Invoice.number.asc().nulls_first(),),
        "-number": (Invoice.number.desc().nulls_last(),),
        "total": (Invoice.total_gross.asc(),),
        "-total": (Invoice.total_gross.desc(),),
    }[sort]
    invoices = list(
        await session.scalars(
            select(Invoice)
            .where(*conditions)
            .order_by(*order_by, Invoice.created_at.desc(), Invoice.id)
            .limit(limit)
            .offset(offset)
        )
    )
    names: dict[uuid.UUID, str] = {}
    for pid in {x.party_id for x in invoices}:
        party = await core_api.get_party(session, pid)
        names[pid] = party.display_name if party else ""
    items = []
    for x in invoices:
        item = InvoiceListItem.model_validate(x)
        item.party_name = names[x.party_id]
        item.overdue = service.is_overdue(x)
        items.append(item)
    return InvoiceList(
        items=items,
        total=total or 0,
        limit=limit,
        offset=offset,
        open_total=Decimal(open_total or 0),
        proofs_missing=await session.scalar(
            select(func.count()).select_from(Invoice).where(proofs.missing())
        )
        or 0,
    )


@router.get("/parties/{party_id}/summary", response_model=PartySummary, dependencies=READ)
async def party_summary(party_id: uuid.UUID, session: core_api.Session) -> PartySummary:
    """Offene und überfällige Beträge, Mahnsperren und Umsatz eines Kunden (Kundenakte)."""
    if await core_api.get_party(session, party_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Kunde nicht gefunden")
    rest = Invoice.amount_due - Invoice.paid_amount
    open_ = (Invoice.party_id == party_id, Invoice.status.in_(service.OPEN))
    overdue = (*open_, Invoice.due_date < service.today())

    async def sums(*conditions) -> tuple[Decimal, int]:
        total, count = (
            await session.execute(
                select(func.coalesce(func.sum(rest), 0), func.count()).where(*conditions)
            )
        ).one()
        return Decimal(total).quantize(CENT), count

    open_total, open_count = await sums(*open_)
    overdue_total, overdue_count = await sums(*overdue)
    blocked = await session.scalar(
        select(func.count()).where(*open_, Invoice.dunning_block.is_not(None))
    )
    today = service.today()
    years = [today.year - i for i in range(5)]
    revenue = await service.party_revenue(session, party_id, years)
    since = service.months_ago(today, service.PAYMENT_BEHAVIOUR_MONTHS)
    behaviour = await service.party_payment_behaviour(session, party_id, since)
    dunning = await service.last_dunning(session, party_id)
    return PartySummary(
        open_total=open_total,
        open_count=open_count,
        overdue_total=overdue_total,
        overdue_count=overdue_count,
        blocked_count=blocked or 0,
        revenue=[YearRevenue(year=y, net=revenue[y].quantize(CENT)) for y in years],
        paid_count=behaviour.count,
        payment_days_median=behaviour.days_median,
        on_time_percent=behaviour.on_time_percent,
        slowest_invoice=SlowestInvoice(
            id=behaviour.slowest[0], number=behaviour.slowest[1], days=behaviour.slowest[2]
        )
        if behaviour.slowest
        else None,
        last_dunning=LastDunning.model_validate(dunning, from_attributes=True) if dunning else None,
    )


# ---------- Dashboard (seit 0.10) ----------


@router.get("/dashboard/open", response_model=DashboardOpen, dependencies=READ)
async def dashboard_open(
    session: core_api.Session,
    limit: Annotated[int, Query(ge=1, le=20)] = 5,
    overdue_only: bool = True,
    on: Annotated[date | None, Query(description="Stichtag, sonst heute")] = None,
) -> DashboardOpen:
    """Summen offener und überfälliger Rechnungen, dazu die am längsten fälligen."""
    on = on or service.today()
    rest = Invoice.amount_due - Invoice.paid_amount
    open_ = Invoice.status.in_(service.OPEN)
    overdue = Invoice.due_date < on

    async def sums(*conditions) -> tuple[Decimal, int]:
        total, count = (
            await session.execute(
                select(func.coalesce(func.sum(rest), 0), func.count()).where(*conditions)
            )
        ).one()
        return Decimal(total).quantize(CENT), count

    open_total, open_count = await sums(open_)
    overdue_total, overdue_count = await sums(open_, overdue)
    conditions = (open_, overdue) if overdue_only else (open_,)
    invoices = list(
        await session.scalars(
            select(Invoice)
            .where(*conditions)
            .order_by(Invoice.due_date, Invoice.number.nulls_last(), Invoice.id)
            .limit(limit)
        )
    )
    names: dict[uuid.UUID, str] = {}
    for pid in {x.party_id for x in invoices}:
        party = await core_api.get_party(session, pid)
        names[pid] = party.display_name if party else ""
    return DashboardOpen(
        open_total=open_total,
        open_count=open_count,
        overdue_total=overdue_total,
        overdue_count=overdue_count,
        items=[
            OpenInvoice(
                id=x.id,
                number=x.number,
                party_id=x.party_id,
                party_name=names[x.party_id],
                due_date=x.due_date,
                rest=(x.amount_due - x.paid_amount).quantize(CENT),
                days_overdue=(on - x.due_date).days,
            )
            for x in invoices
        ],
    )


@router.get("/dashboard/revenue", response_model=DashboardRevenue, dependencies=READ)
async def dashboard_revenue(
    session: core_api.Session,
    period: service.Period = "year",
    on: Annotated[date | None, Query(description="Stichtag, sonst heute")] = None,
) -> DashboardRevenue:
    """Umsatz netto nach Rechnungsdatum (wie in der Kundenakte) im Zeitraum bis heute, je
    Monat, und im gleichen Zeitraum des Vorjahres."""
    on = on or service.today()
    start, end = service.period_range(period, on)
    prev_start, prev_end = service.months_ago(start, 12), service.months_ago(end, 12)
    found = await service.monthly_revenue(session, start, end)
    previous = await service.monthly_revenue(session, prev_start, prev_end)
    months = [
        MonthRevenue(year=y, month=m, net=found.get((y, m), Decimal(0)).quantize(CENT))
        for y, m in service.months_between(start, end)
    ]
    return DashboardRevenue(
        period=period,
        date_from=start,
        date_to=end,
        net=sum((x.net for x in months), Decimal(0)).quantize(CENT),
        previous_from=prev_start,
        previous_to=prev_end,
        previous_net=sum(previous.values(), Decimal(0)).quantize(CENT),
        months=months,
    )


# ---------- Anlegen und Bearbeiten ----------


@router.post("/invoices", response_model=InvoiceOut, status_code=201, dependencies=WRITE)
async def create_invoice(
    data: InvoiceCreate, request: Request, session: core_api.Session, auth: core_api.Auth
) -> InvoiceOut:
    party = await service.check_party(session, data.party_id, data.contact_id)
    custom = await core_api.check_custom_fields(session, ENTITY, data.custom, creating=True)
    invoice_date = data.invoice_date or service.today()
    terms = (
        data.payment_terms_days if data.payment_terms_days is not None else party.payment_terms_days
    )
    inv = Invoice(
        id=uuid.uuid4(),
        **data.model_dump(
            exclude={
                "lines",
                "custom",
                "advance_ids",
                "invoice_date",
                "service_date",
                "payment_terms_days",
                "due_date",
                "skonto_percent",
                "skonto_days",
            }
        ),
        invoice_date=invoice_date,
        service_date=data.service_date or invoice_date,
        payment_terms_days=terms,
        due_date=data.due_date or service.due_date(invoice_date, terms),
        custom=custom,
        created_by=auth.user_id,
        status="draft",
    )
    if data.model_fields_set & {"skonto_percent", "skonto_days"}:
        inv.skonto_percent, inv.skonto_days = data.skonto_percent, data.skonto_days
    else:
        service.apply_skonto(
            inv, await service.default_skonto(session, request.app.state.settings, party)
        )
    if "tax_case" not in data.model_fields_set and party.reverse_charge:
        inv.tax_case = "reverse"
    if await service.is_small_business(session):
        inv.tax_case = None
    service.check_dates(inv)
    inv.lines = await service.build_lines(session, data.lines)
    inv.deductions = await service.build_deductions(session, inv, data.advance_ids)
    await service.recalc(session, inv)
    session.add(inv)
    await _commit(session)
    return await _out(session, inv.id)


@router.get(
    "/orders",
    response_model=list[OrderHit],
    dependencies=[*READ, core_api.require("auftraege.read")],
)
async def orders_for_party(party_id: uuid.UUID, session: core_api.Session) -> list[OrderHit]:
    """Bestätigte Aufträge eines Kunden (für „Rechnung aus Auftrag“)."""
    return [
        OrderHit(
            id=o.id,
            number=o.number,
            status=o.status,
            order_date=o.order_date,
            delivery_date=o.delivery_date,
            subject=o.subject,
            total_gross=o.total_gross,
            invoiced=o.invoiced_at is not None,
        )
        for o in await auftraege.orders_for_party(session, party_id)
    ]


async def _open_invoice_for_order(session, order_id: uuid.UUID) -> Invoice | None:
    """Rechnung oder Schlussrechnung zum Auftrag, die nicht storniert ist (auch Entwurf)."""
    return await session.scalar(
        select(Invoice)
        .where(
            Invoice.order_id == order_id,
            Invoice.kind.in_(("invoice", "final")),
            Invoice.status != "cancelled",
        )
        .limit(1)
    )


def _advance_lines(order: auftraege.OrderInfo, percent: Decimal) -> list[InvoiceLine]:
    """Je Steuersatz eine Position mit dem Anteil an der Auftragssumme (nach Rabatt)."""
    totals = core_api.compute_totals(
        order.lines,
        order.discount_percent,
        small_business=order.small_business,
        tax_case=order.tax_case,
    )
    groups = [(g.rate, g.gross, g.is_service) for g in totals.vat_groups if g.gross != 0]
    if order.small_business and totals.total_gross:  # ohne Umsatzsteuer keine Steuergruppen
        groups = [(Decimal(0), totals.total_gross, False)]
    pct = core_api.format_number(percent)
    lines = []
    for rate, gross, is_service in groups:
        suffix = f" ({core_api.format_number(rate)} % USt)" if len(groups) > 1 else ""
        if suffix and order.tax_case:
            suffix = " (Leistungen)" if is_service else " (Waren)"
        lines.append(
            InvoiceLine(
                position=len(lines) + 1,
                kind="free",
                name=f"Abschlag {pct} % zu Auftrag {order.number}{suffix}",
                quantity=Decimal(1),
                unit="C62",
                unit_price_gross=(gross * percent / 100).quantize(Decimal("0.01"), ROUND_HALF_UP),
                price_manual=True,
                discount_percent=Decimal(0),
                tax_rate=rate,
                is_service=is_service,
            )
        )
    return lines


@router.get(
    "/invoices/from-order/{order_id}",
    response_model=PartialState,
    dependencies=[*WRITE, core_api.require("auftraege.read")],
)
async def partial_state(order_id: uuid.UUID, session: core_api.Session) -> PartialState:
    """Was sich vom Auftrag in einer Teilrechnung abrechnen lässt (seit 0.100)."""
    order = await auftraege.get_order(session, order_id)
    if order is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Auftrag nicht gefunden")
    state = await partial.load(session, order)
    return PartialState(
        allowed=state.started or await partial.allowed(session),
        started=state.started,
        problem=state.problem,
        lines=[
            PartialLineOut(
                line_id=r.line.id,
                name=r.line.name,
                unit=r.line.unit,
                ordered=r.line.quantity,
                delivered=r.line.delivered,
                billed=r.billed,
                open=r.open,
                suggested=r.suggested,
            )
            for r in state.rows
        ],
    )


@router.post(
    "/invoices/from-order/{order_id}",
    response_model=InvoiceOut,
    status_code=201,
    dependencies=[*WRITE, core_api.require("auftraege.read")],
)
async def create_from_order(
    order_id: uuid.UUID,
    data: FromOrderIn,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
) -> InvoiceOut:
    """Entwurf aus einem bestätigten Auftrag: Rechnung oder Schlussrechnung mit allen
    Positionen (Schlussrechnung zieht die Abschläge des Auftrags ab), Abschlag in Prozent oder
    Teilrechnung über gewählte Mengen (seit 0.100)."""
    order = await auftraege.get_order(session, order_id, lock=True)
    if order is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Auftrag nicht gefunden")
    if order.status not in ("confirmed", "in_progress", "done"):
        raise _conflict("Nur bestätigte Aufträge lassen sich abrechnen")
    state = await partial.load(session, order)
    chosen = None
    if data.kind == "partial":
        if not (state.started or await partial.allowed(session)):
            raise _conflict("Teilrechnungen sind in den Einstellungen des Moduls ausgeschaltet")
        if state.problem:
            raise _conflict(state.problem)
        chosen = partial.choose(state, data.lines)
    elif state.started:
        raise _conflict(
            "Zu diesem Auftrag gibt es schon Teilrechnungen; den Rest bitte auch als Teilrechnung "
            "abrechnen"
        )
    elif data.kind == "advance":
        if data.advance_percent is None:
            core_api.raise_errors([(("body", "advance_percent"), "Prozentsatz fehlt")])
    else:
        if order.invoiced_at is not None:
            raise _conflict(f"Auftrag {order.number} ist schon abgerechnet")
        existing = await _open_invoice_for_order(session, order_id)
        if existing is not None:
            label = existing.number or "Entwurf"
            raise _conflict(f"Zu diesem Auftrag gibt es schon eine Rechnung ({label})")
    party = await core_api.get_party(session, order.party_id)
    terms = party.payment_terms_days if party else 14
    invoice_date = service.today()
    inv = Invoice(
        id=uuid.uuid4(),
        kind="invoice" if data.kind == "partial" else data.kind,
        partial=data.kind == "partial",
        status="draft",
        party_id=order.party_id,
        contact_id=order.contact_id,
        invoice_date=invoice_date,
        service_date=order.delivery_date or invoice_date,
        payment_terms_days=terms,
        due_date=service.due_date(invoice_date, terms),
        customer_reference=order.customer_reference,
        subject=order.subject,
        discount_percent=order.discount_percent if data.kind != "advance" else Decimal(0),
        tax_case=order.tax_case,
        tax_reason=order.tax_reason,
        order_id=order.id,
        order_number=order.number,
        custom=await core_api.check_custom_fields(session, ENTITY, {}, creating=True),
        created_by=auth.user_id,
    )
    if party is not None:
        service.apply_skonto(
            inv, await service.default_skonto(session, request.app.state.settings, party)
        )
    if data.kind == "advance":
        assert data.advance_percent is not None
        inv.lines = _advance_lines(order, data.advance_percent)
        inv.deductions = []
    else:
        inv.lines = partial.copy_lines(order, chosen)
        advances = []
        if data.kind == "final":
            advances = [
                a.id
                for a in await service.open_advances(session, order.party_id)
                if a.order_id == order.id
            ]
        inv.deductions = await service.build_deductions(session, inv, advances)
    if inv.partial:
        notes = await partial.allocate(session, inv)
        if notes:
            inv.service_date, inv.service_date_end = partial.service_dates(notes)
            inv.intro = partial.intro(notes)
    await service.recalc(session, inv)
    session.add(inv)
    core_api.record_event(
        session,
        action="rechnungen.invoice.from_order",
        summary=f"{service.title(inv)} aus Auftrag {order.number} angelegt",
        entity_type=ENTITY,
        entity_id=inv.id,
    )
    await _commit(session)
    return await _out(session, inv.id)


@router.get("/advances", response_model=list[AdvanceHit], dependencies=READ)
async def advances_for_party(party_id: uuid.UUID, session: core_api.Session) -> list[AdvanceHit]:
    """Abschläge eines Kunden, die noch keine Schlussrechnung abzieht."""
    return [
        AdvanceHit(
            id=a.id,
            number=a.number or "",
            invoice_date=a.invoice_date,
            order_number=a.order_number,
            total_gross=a.total_gross,
            total_net=a.total_net,
            total_vat=a.total_vat,
        )
        for a in await service.open_advances(session, party_id)
    ]


@router.get("/invoices/{invoice_id}", response_model=InvoiceOut, dependencies=READ)
async def get_invoice(invoice_id: uuid.UUID, session: core_api.Session) -> InvoiceOut:
    return await _out(session, invoice_id)


async def _check_partial(session, inv: Invoice) -> None:
    """Mengen einer geänderten Teilrechnung gegen den Auftrag prüfen, Lieferscheine zuordnen."""
    with session.no_autoflush:
        order = await auftraege.get_order(session, inv.order_id)
        if order is None:
            return
        found = await partial.problems(session, inv, order, drafts=True)
        core_api.raise_errors([(("body", "lines", i, "quantity"), text) for i, text in found])
        await partial.allocate(session, inv)


@router.patch("/invoices/{invoice_id}", response_model=InvoiceOut, dependencies=WRITE)
async def update_invoice(
    invoice_id: uuid.UUID, data: InvoicePatch, request: Request, session: core_api.Session
) -> InvoiceOut:
    inv = await _load(session, invoice_id)
    changes = data.model_dump(exclude_unset=True)
    if set(changes) - {"notes"}:
        _draft(inv)  # Notizen bleiben immer änderbar
    for key in (
        "party_id",
        "invoice_date",
        "service_date",
        "payment_terms_days",
        "due_date",
        "discount_percent",
    ):
        if key in changes and changes[key] is None:
            core_api.raise_errors([(("body", key), "Darf nicht leer sein")])
    party_changed = "party_id" in changes and changes["party_id"] != inv.party_id
    if party_changed and "contact_id" not in changes:
        changes["contact_id"] = None
    party = None
    if "party_id" in changes or "contact_id" in changes:
        party = await service.check_party(
            session,
            changes.get("party_id", inv.party_id),
            changes["contact_id"] if "contact_id" in changes else inv.contact_id,
        )
    if party_changed and party is not None and "payment_terms_days" not in changes:
        changes["payment_terms_days"] = party.payment_terms_days
    skonto_from_party = (
        party_changed and party is not None and not {"skonto_percent", "skonto_days"} & set(changes)
    )
    if (custom := changes.pop("custom", None)) is not None:
        inv.custom = await core_api.check_custom_fields(
            session, ENTITY, custom, inv.custom, creating=False
        )
    lines = changes.pop("lines", None)
    advance_ids = changes.pop("advance_ids", None)
    for key, value in changes.items():
        setattr(inv, key, value)
    if skonto_from_party:  # neuer Kunde: dessen Skonto bzw. der Standard
        service.apply_skonto(
            inv, await service.default_skonto(session, request.app.state.settings, party)
        )
    # Fälligkeit folgt Rechnungsdatum und Zahlungsziel, solange sie nicht selbst gesetzt wird
    if ("invoice_date" in changes or "payment_terms_days" in changes) and (
        "due_date" not in changes
    ):
        inv.due_date = service.due_date(inv.invoice_date, inv.payment_terms_days)
    service.check_dates(inv)
    if lines is not None:
        new = await service.build_lines(session, data.lines or [])
        if inv.partial and inv.order_id is not None:
            partial.keep_links(inv, new, [d.id for d in data.lines or []])
        inv.lines = new
        if inv.partial and inv.order_id is not None:
            await _check_partial(session, inv)
    if advance_ids is not None:
        inv.deductions = await service.build_deductions(session, inv, data.advance_ids or [])
    elif party_changed and inv.deductions:
        inv.deductions = []  # Abschläge gehören zum bisherigen Kunden
    if inv.status == "draft":
        await service.recalc(session, inv)
    await _commit(session)
    return await _out(session, invoice_id)


@router.delete("/invoices/{invoice_id}", status_code=204, dependencies=WRITE)
async def delete_invoice(invoice_id: uuid.UUID, session: core_api.Session) -> Response:
    """Nur Entwürfe (sie haben noch keine Nummer); festgeschriebene Rechnungen stornieren."""
    inv = await _load(session, invoice_id)
    if inv.status != "draft":
        raise _conflict("Nur Entwürfe lassen sich löschen; festgeschriebene Rechnungen stornieren")
    await session.delete(inv)
    await _commit(session)
    return Response(status_code=204)


# ---------- Festschreiben und Storno ----------


async def _finalize(session, request: Request, inv: Invoice, user_id: uuid.UUID) -> None:
    try:
        await service.finalize(session, request.app.state.settings, inv, user_id)
    except service.Conflict as exc:
        await session.rollback()
        raise _conflict(str(exc)) from exc
    except (service.Invalid, core_api.DocumentError, core_api.PdfError) as exc:
        await session.rollback()  # gibt auch eine eben vergebene Nummer zurück
        raise _unprocessable(str(exc)) from exc


@router.post("/invoices/{invoice_id}/finalize", response_model=InvoiceOut, dependencies=WRITE)
async def finalize_invoice(
    invoice_id: uuid.UUID, request: Request, session: core_api.Session, auth: core_api.Auth
) -> InvoiceOut:
    """Festschreiben: Nummer, PDF mit Prüfsumme; danach unveränderbar."""
    inv = await _load(session, invoice_id)
    await _finalize(session, request, inv, auth.user_id)
    await _commit(session)
    return await _out(session, invoice_id)


@router.post(
    "/invoices/{invoice_id}/cancel",
    response_model=InvoiceOut,
    status_code=201,
    dependencies=CANCEL,
)
async def cancel_invoice(
    invoice_id: uuid.UUID, request: Request, session: core_api.Session, auth: core_api.Auth
) -> InvoiceOut:
    """Storno-Beleg anlegen und festschreiben; liefert den Storno-Beleg."""
    inv = await _load(session, invoice_id)
    try:
        storno = await service.cancel(session, request.app.state.settings, inv, auth.user_id)
    except service.Conflict as exc:
        await session.rollback()
        raise _conflict(str(exc)) from exc
    except (service.Invalid, core_api.DocumentError, core_api.PdfError) as exc:
        await session.rollback()
        raise _unprocessable(str(exc)) from exc
    storno_id = storno.id
    await _commit(session)
    return await _out(session, storno_id)


@router.post(
    "/invoices/{invoice_id}/credit-note",
    response_model=InvoiceOut,
    status_code=201,
    dependencies=WRITE,
)
async def create_credit_note(
    invoice_id: uuid.UUID, session: core_api.Session, auth: core_api.Auth
) -> InvoiceOut:
    """Entwurf einer Rechnungskorrektur zu einer festgeschriebenen Rechnung."""
    inv = await _load(session, invoice_id)
    try:
        draft = await service.credit_note(session, inv, auth.user_id)
    except service.Conflict as exc:
        await session.rollback()
        raise _conflict(str(exc)) from exc
    draft_id = draft.id
    core_api.record_event(
        session,
        action="rechnungen.invoice.created",
        summary=f"Rechnungskorrektur zu {service.title(inv)} {inv.number} angelegt",
        entity_type=ENTITY,
        entity_id=draft_id,
    )
    await _commit(session)
    return await _out(session, draft_id)


# ---------- Belege und Versand ----------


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


@router.get("/invoices/{invoice_id}/pdf", dependencies=READ)
async def get_pdf(invoice_id: uuid.UUID, request: Request, session: core_api.Session) -> Response:
    """Das beim Festschreiben aufbewahrte PDF (Prüfsumme wird kontrolliert)."""
    inv = await _load(session, invoice_id)
    if inv.pdf_file_id is None:
        raise _conflict("Entwürfe haben noch kein PDF; Vorschau nutzen")
    info, data = await core_api.read_file(session, request.app.state.settings, inv.pdf_file_id)
    if hashlib.sha256(data).hexdigest() != inv.pdf_sha256:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "Prüfsumme des aufbewahrten PDFs stimmt nicht; bitte die Verwaltung informieren",
        )
    return _pdf_response(data, info.filename)


@router.get("/invoices/{invoice_id}/files/{file_id}", dependencies=READ)
async def get_invoice_file(
    invoice_id: uuid.UUID, file_id: uuid.UUID, request: Request, session: core_api.Session
) -> Response:
    """Datei zur Rechnung (seit 0.8, z. B. XRechnung, Prüfbericht); Prüfsumme wird kontrolliert."""
    inv = await _load(session, invoice_id)
    row = next((f for f in inv.files if f.id == file_id), None)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Datei nicht gefunden")
    _meta, data = await core_api.read_file(session, request.app.state.settings, row.file_id)
    if hashlib.sha256(data).hexdigest() != row.sha256:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "Prüfsumme der aufbewahrten Datei stimmt nicht; bitte die Verwaltung informieren",
        )
    return _pdf_response(data, row.filename)


@router.post(
    "/invoices/{invoice_id}/einvoice-check",
    response_model=list[EInvoiceCheck],
    dependencies=READ,
)
async def check_einvoice(
    invoice_id: uuid.UUID, request: Request, session: core_api.Session
) -> list[EInvoiceCheck]:
    """Entwurf gründlich prüfen (seit 0.8; z. B. E-Rechnung erzeugen und validieren). Leer,
    wenn kein Modul mit Haken aktiv ist. Ändert nichts."""
    inv = await _load(session, invoice_id)
    if inv.status != "draft":
        raise _conflict("Nur Entwürfe lassen sich prüfen")
    await service.recalc(session, inv)
    try:
        results = await service.check_einvoice(session, request.app.state.settings, inv)
    finally:
        await session.rollback()  # Prüfung ändert nichts
    return [
        EInvoiceCheck(errors=list(r.errors), warnings=list(r.warnings), summary=r.summary)
        for r in results
    ]


@router.get("/invoices/{invoice_id}/preview", dependencies=READ)
async def preview(
    invoice_id: uuid.UUID, request: Request, session: core_api.Session, auth: core_api.Auth
) -> Response:
    """Vorschau eines Entwurfs (Nummer „Entwurf“), ohne etwas aufzubewahren."""
    inv = await _load(session, invoice_id)
    if inv.status != "draft":
        raise _conflict("Festgeschriebene Rechnungen: aufbewahrtes PDF herunterladen")
    filename = f"{service.title(inv)}_Vorschau.pdf"  # nach dem Rollback abgelaufen
    await service.recalc(session, inv)
    try:
        data = await service.render_pdf(session, request.app.state.settings, inv, auth.user_id)
    except (core_api.DocumentError, core_api.PdfError) as exc:
        raise _unprocessable(str(exc)) from exc
    finally:
        await session.rollback()  # Vorschau ändert nichts
    return _pdf_response(data, filename)


@router.post("/invoices/{invoice_id}/send", response_model=InvoiceOut, dependencies=WRITE)
async def send_invoice(
    invoice_id: uuid.UUID,
    data: SendIn,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
) -> InvoiceOut:
    """Rechnung per Mail (Konto „Rechnungen“) mit dem aufbewahrten PDF. Ein Entwurf wird dabei
    festgeschrieben."""
    inv = await _load(session, invoice_id)
    if inv.status == "draft":
        await _finalize(session, request, inv, auth.user_id)
    assert inv.pdf_file_id is not None and inv.number is not None
    number, label = inv.number, service.title(inv)
    # Dateien aus anderen Modulen (z. B. XRechnung); auch eben beim Festschreiben angefügte
    extra = await session.scalars(
        select(InvoiceFile.file_id)
        .where(InvoiceFile.invoice_id == inv.id, InvoiceFile.send)
        .order_by(InvoiceFile.created_at)
    )
    try:
        await core_api.enqueue_mail(
            session,
            purpose="invoice",
            to=[str(x) for x in data.to],
            cc=[str(x) for x in data.cc],
            bcc=[auth.email] if data.bcc_me else [],
            subject=data.subject,
            body=data.body,
            party_id=inv.party_id,
            created_by=auth.user_id,
            attachments=[inv.pdf_file_id, *extra.all()],
        )
    except core_api.MailNotConfigured as exc:
        await session.rollback()
        raise _unprocessable(
            "Kein Mailkonto eingerichtet (System → E-Mail, Zweck „Rechnungen“ oder „Allgemein“)"
        ) from exc
    inv.sent_at = service.now()
    core_api.record_event(
        session,
        action="rechnungen.invoice.sent",
        summary=f"{label} {number} an {', '.join(str(x) for x in data.to)} gesendet",
        entity_type=ENTITY,
        entity_id=inv.id,
    )
    await _commit(session)
    return await _out(session, invoice_id)


# ---------- Zahlungen ----------


@router.post(
    "/invoices/{invoice_id}/payments",
    response_model=InvoiceOut,
    status_code=201,
    dependencies=PAYMENTS,
)
async def add_payment(
    invoice_id: uuid.UUID, data: PaymentIn, session: core_api.Session, auth: core_api.Auth
) -> InvoiceOut:
    inv = await _load(session, invoice_id)
    try:
        await service.add_payment(
            session,
            inv,
            paid_on=data.paid_on,
            amount=data.amount,
            method=data.method,
            note=data.note,
            write_off_rest=data.write_off_rest,
            user_id=auth.user_id,
        )
    except service.Conflict as exc:
        raise _conflict(str(exc)) from exc
    except service.Invalid as exc:
        if data.amount == 0:
            core_api.raise_errors([(("body", "amount"), str(exc))])
        raise _unprocessable(str(exc)) from exc
    await _commit(session)
    return await _out(session, invoice_id)


@router.post(
    "/invoices/{invoice_id}/write-off",
    response_model=InvoiceOut,
    status_code=201,
    dependencies=PAYMENTS,
)
async def write_off_rest(
    invoice_id: uuid.UUID, data: WriteOffIn, session: core_api.Session, auth: core_api.Auth
) -> InvoiceOut:
    """Offenen Rest ausbuchen (Skonto, Forderungsausfall, Sonstiges); als eigene Zeile bei den
    Zahlungen, wieder entfernbar."""
    inv = await _load(session, invoice_id)
    if inv.status not in service.OPEN:
        raise _conflict("Nur offene oder teilweise bezahlte Rechnungen haben einen Rest")
    if data.reason == "write_off" and not data.note:
        core_api.raise_errors([(("body", "note"), "Bitte den Grund angeben")])
    try:
        await service.write_off(
            session, inv, data.reason, data.booked_on or service.today(), data.note, auth.user_id
        )
    except service.Invalid as exc:
        raise _unprocessable(str(exc)) from exc
    await _commit(session)
    return await _out(session, invoice_id)


@router.delete(
    "/invoices/{invoice_id}/payments/{payment_id}",
    response_model=InvoiceOut,
    dependencies=PAYMENTS,
)
async def delete_payment(
    invoice_id: uuid.UUID, payment_id: uuid.UUID, session: core_api.Session
) -> InvoiceOut:
    """Falsch erfasste Zahlung entfernen (bleibt im Protokoll)."""
    inv = await _load(session, invoice_id)
    payment = await session.get(Payment, payment_id)
    if payment is None or payment.invoice_id != inv.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Zahlung nicht gefunden")
    await service.delete_payment(session, payment)
    await _commit(session)
    return await _out(session, invoice_id)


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
async def list_texts(session: core_api.Session, archived: bool = False) -> list[InvoiceTextBlock]:
    stmt = select(InvoiceTextBlock).order_by(InvoiceTextBlock.kind, InvoiceTextBlock.name)
    if not archived:
        stmt = stmt.where(InvoiceTextBlock.archived_at.is_(None))
    return list(await session.scalars(stmt))


@router.post("/texts", response_model=TextOut, status_code=201, dependencies=WRITE)
async def create_text(data: TextIn, session: core_api.Session) -> InvoiceTextBlock:
    block = InvoiceTextBlock(**data.model_dump())
    session.add(block)
    await _commit(session)
    return block


@router.patch("/texts/{text_id}", response_model=TextOut, dependencies=WRITE)
async def update_text(
    text_id: uuid.UUID, data: TextPatch, session: core_api.Session
) -> InvoiceTextBlock:
    block = await session.get(InvoiceTextBlock, text_id)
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
    company = await core_api.company(session)
    return SettingsOut(
        small_business=bool(company and company.small_business),
        has_iban=bool(company and company.iban),
    )
