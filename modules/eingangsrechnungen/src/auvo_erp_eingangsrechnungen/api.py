"""REST-API für Eingangsrechnungen: /api/eingangsrechnungen/…"""

import hashlib
import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated, Literal
from urllib.parse import quote as url_quote

from auvo_erp import core_api
from fastapi import APIRouter, File, HTTPException, Query, Request, Response, UploadFile, status
from sqlalchemy import and_, case, extract, func, select
from sqlalchemy.exc import IntegrityError

from . import accounts, hooks, items, service, taxcase, transfers
from .models import PurchaseInvoice, PurchaseLine, PurchasePayment
from .schemas import (
    AccountHit,
    AccountsIn,
    CancelIn,
    CreateSupplierIn,
    CreditTarget,
    DashboardDue,
    DueDateIn,
    DueInvoice,
    InvoiceIn,
    InvoiceList,
    InvoiceListItem,
    InvoiceOut,
    InvoicePatch,
    ItemHit,
    NotesIn,
    OffsetIn,
    PartySummary,
    PaymentIn,
    SupplierMatch,
    TaxCasesIn,
    TaxCaseSuggestion,
    YearAmount,
)
from .search import matches

READ = [core_api.require("eingangsrechnungen.read")]
WRITE = [core_api.require("eingangsrechnungen.write")]
PAY = [core_api.require("eingangsrechnungen.pay")]

router = APIRouter(tags=["Eingangsrechnungen"])

# unassigned: gebucht (nicht storniert) mit Positionen ohne Konto; receipt: alle Kleinbelege;
# awaiting: gebuchte Kleinbelege, deren Zahlung im Kontoauszug noch fehlt (seit 0.66)
StatusFilter = Literal[
    "draft", "open", "overdue", "skonto", "paid", "cancelled", "unassigned", "receipt", "awaiting"
]
Sort = Literal["date", "-date", "due", "-due", "number", "-number", "total", "-total"]
# Felder, die ein Entwurf direkt übernimmt
FIELDS = (
    "kind",
    "party_id",
    "supplier_name",
    "supplier_number",
    "invoice_date",
    "service_date",
    "service_date_end",
    "due_date",
    "skonto_percent",
    "skonto_days",
    "prices_gross",
    "iban",
    "payment_reference",
    "credit_for_id",
    "notes",
    "paid_with",
)


def _conflict(message: str) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, message)


def _unprocessable(message: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, message)


async def _commit(session) -> None:
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        if "uq_ei_invoices_number" in str(exc.orig):
            raise _conflict(
                "Belegnummer ist bereits vergeben (Startwert unter System → Nummernkreise prüfen)"
            ) from exc
        raise _conflict("Datenkonflikt beim Speichern") from exc


async def _load(session, invoice_id: uuid.UUID) -> PurchaseInvoice:
    inv = await session.get(PurchaseInvoice, invoice_id)
    if inv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Beleg nicht gefunden")
    return inv


async def _names(session, invoices: list[PurchaseInvoice]) -> dict[uuid.UUID, str]:
    names: dict[uuid.UUID, str] = {}
    for pid in {x.party_id for x in invoices if x.party_id is not None}:
        party = await core_api.get_party(session, pid)
        names[pid] = party.display_name if party else ""
    return names


def _list_item(model, inv: PurchaseInvoice, names: dict[uuid.UUID, str]):
    item = model.model_validate(inv)
    item.supplier = names.get(inv.party_id, "") if inv.party_id else (inv.supplier_name or "")
    item.overdue = service.is_overdue(inv)
    item.skonto_until = service.skonto_until(inv)
    item.skonto_amount = service.skonto_amount(inv)
    item.has_file = any(f.role == "original" for f in inv.files)
    return item


async def _iban_check(session, inv: PurchaseInvoice) -> str | None:
    """IBAN laut Beleg im Lieferantenstamm: gleich, abweichend oder dort keine."""
    if not inv.iban or inv.party_id is None:
        return None
    party = await core_api.get_party(session, inv.party_id)
    if party is None or not party.bank_accounts:
        return "missing"
    known = {b.iban for b in party.bank_accounts}
    return "match" if core_api.normalize_iban(inv.iban) in known else "differs"


async def _out(session, invoice_id: uuid.UUID, notices: list[str] | None = None) -> InvoiceOut:
    session.expire_all()
    inv = await _load(session, invoice_id)
    out = _list_item(InvoiceOut, inv, await _names(session, [inv]))
    out.open_amount = service.open_amount(inv)
    out.transfers = (await transfers.notes_for(session, [inv.id])).get(inv.id, [])
    out.iban_check = await _iban_check(session, inv)
    out.items_enabled = await items.artikel(session) is not None
    out.accounts_enabled = await accounts.konten(session) is not None
    item_labels = await items.labels(session, {ln.item_id for ln in inv.lines if ln.item_id})
    account_labels = await accounts.labels(session, {ln.account for ln in inv.lines if ln.account})
    for line in out.lines:
        if line.item_id is not None:
            line.item_label = item_labels.get(line.item_id)
        if line.account is not None:
            line.account_label = account_labels.get(line.account)
    if inv.credit_for_id is not None:
        base = await session.get(PurchaseInvoice, inv.credit_for_id)
        out.credit_for_number = base.number if base else None
    if inv.status == "draft":
        out.errors = await service.booking_errors(session, inv)
        if inv.party_id is None and inv.supplier_data:
            out.supplier_matches = [
                SupplierMatch(
                    id=m.party.id, number=m.party.number, display_name=m.party.display_name, by=m.by
                )
                for m in await service.supplier_matches(session, inv.supplier_data)
            ]
    if inv.status != "cancelled":
        out.warnings = await service.warnings(session, inv)
        party = await core_api.get_party(session, inv.party_id) if inv.party_id else None
        if found := await taxcase.suggest(session, inv, party):
            out.tax_case_suggestion = TaxCaseSuggestion.model_validate(found)
    out.notices = list(notices or [])
    return out


async def _check(session, inv: PurchaseInvoice) -> None:
    """Bezüge eines Entwurfs prüfen; Fehler am Feld."""
    errors: list[tuple[tuple, str]] = []
    if inv.party_id is not None:
        party = await core_api.get_party(session, inv.party_id)
        if party is None:
            errors.append((("body", "party_id"), "Lieferant nicht gefunden"))
    item_lines = [(i, ln.item_id) for i, ln in enumerate(inv.lines) if ln.item_id is not None]
    if item_lines:
        art = await items.artikel(session)
        for i, item_id in item_lines:
            if art is None:
                errors.append((("body", "lines", i, "item_id"), "Modul Artikel ist nicht aktiv"))
            elif await art.get_item(session, item_id) is None:
                errors.append((("body", "lines", i, "item_id"), "Artikel nicht gefunden"))
    for i, error in await accounts.check(
        session, {i: ln.account for i, ln in enumerate(inv.lines)}
    ):
        errors.append((("body", "lines", i, "account"), error))
    if inv.iban and not core_api.iban_valid(inv.iban):
        errors.append((("body", "iban"), "IBAN ist ungültig"))
    if inv.credit_for_id is not None:
        base = await session.get(PurchaseInvoice, inv.credit_for_id)
        if inv.kind != "credit_note":
            errors.append(
                (("body", "credit_for_id"), "Nur Gutschriften verweisen auf eine Rechnung")
            )
        elif (
            base is None
            or base.kind != "invoice"
            or base.status in ("draft", "cancelled")
            or base.party_id != inv.party_id
        ):
            errors.append((("body", "credit_for_id"), "Keine gebuchte Rechnung dieses Lieferanten"))
    core_api.raise_errors(errors)


def _apply(inv: PurchaseInvoice, data: InvoiceIn | InvoicePatch) -> None:
    sent = data.model_fields_set
    for name in FIELDS:
        if name in sent:
            value = getattr(data, name)
            if name in ("kind", "prices_gross") and value is None:
                continue
            setattr(inv, name, value)
    source = data.lines if data.lines is not None else inv.lines
    lines = [
        service.LineData(
            ln.name,
            ln.quantity,
            ln.unit_price,
            ln.tax_rate,
            ln.unit,
            ln.supplier_item_number,
            ln.gtin,
            ln.item_id,
            ln.no_item,
            ln.item_source,
            ln.account,
            ln.account_source,
            ln.tax_case,
            ln.case_rate,
        )
        for ln in source
    ]
    if data.taxes is not None:
        given = {t.tax_rate.quantize(service.CENT): t.vat for t in data.taxes}
    elif data.lines is None and "prices_gross" not in sent:
        given = {t.tax_rate.quantize(service.CENT): t.vat for t in inv.taxes}
    else:
        given = {}  # neue Positionen: Steuer neu rechnen, außer der Beleg nennt sie
    service.apply_lines(inv, lines, given)


# ---------- Artikel ----------


@router.get("/items", response_model=list[ItemHit], dependencies=WRITE)
async def search_items(session: core_api.Session, q: str = "") -> list[ItemHit]:
    """Artikel und Varianten für die Zuordnung der Positionen (Modul Artikel)."""
    art = await items.artikel(session)
    if art is None or not q.strip():
        return []
    return [
        ItemHit(id=i.id, number=i.number, name=i.display_name, unit=i.unit)
        for i in await art.search_items(session, q, limit=15)
    ]


# ---------- Konten ----------


@router.get("/accounts", response_model=list[AccountHit], dependencies=WRITE)
async def search_accounts(session: core_api.Session, q: str = "") -> list[AccountHit]:
    """Konten für die Kontierung der Positionen (Modul Buchhaltung)."""
    kt = await accounts.konten(session)
    if kt is None:
        return []
    return [
        AccountHit(number=a.number, label=a.label, group=a.group)
        for a in await kt.search_accounts(session, q, limit=30)
    ]


@router.put("/invoices/{invoice_id}/accounts", response_model=InvoiceOut, dependencies=WRITE)
async def change_accounts(
    invoice_id: uuid.UUID, data: AccountsIn, session: core_api.Session
) -> InvoiceOut:
    """Konten der Positionen eines gebuchten Belegs ändern (die Kontierung bleibt änderbar)."""
    inv = await _load(session, invoice_id)
    changes = {ln.position: ln.account for ln in data.lines}
    core_api.raise_errors(
        [
            (("body", "lines", i, "account"), error)
            for i, error in await accounts.check(
                session, {i: ln.account for i, ln in enumerate(data.lines)}
            )
        ]
    )
    try:
        await service.change_accounts(session, inv, changes)
    except service.Conflict as exc:
        await session.rollback()
        raise _conflict(str(exc)) from exc
    except service.Invalid as exc:
        await session.rollback()
        raise _unprocessable(str(exc)) from exc
    await _commit(session)
    return await _out(session, invoice_id)


@router.put("/invoices/{invoice_id}/tax-cases", response_model=InvoiceOut, dependencies=WRITE)
async def change_tax_cases(
    invoice_id: uuid.UUID, data: TaxCasesIn, session: core_api.Session
) -> InvoiceOut:
    """Steuerschuld an den Positionen eines gebuchten Belegs ändern (seit 0.97)."""
    inv = await _load(session, invoice_id)
    if inv.status in ("draft", "cancelled"):
        raise _conflict("Nur bei gebuchten Belegen; Entwürfe über das Formular")
    changes = {
        ln.position: (ln.tax_case, None if ln.case_rate is None else Decimal(ln.case_rate))
        for ln in data.lines
    }
    try:
        await taxcase.change(session, inv, changes, service.ENTITY)
    except ValueError as exc:
        await session.rollback()
        raise _unprocessable(str(exc)) from exc
    await _commit(session)
    return await _out(session, invoice_id)


@router.put("/invoices/{invoice_id}/due-date", response_model=InvoiceOut, dependencies=WRITE)
async def change_due_date(
    invoice_id: uuid.UUID, data: DueDateIn, session: core_api.Session
) -> InvoiceOut:
    """Fälligkeit eines gebuchten Belegs ändern (Zahlungsplanung; der Beleg bleibt unverändert)."""
    inv = await _load(session, invoice_id)
    try:
        service.change_due_date(session, inv, data.due_date, data.reason)
    except service.Conflict as exc:
        raise _conflict(str(exc)) from exc
    except service.Invalid as exc:
        raise _unprocessable(str(exc)) from exc
    await _commit(session)
    return await _out(session, invoice_id)


# ---------- Liste ----------


@router.get("/invoices", response_model=InvoiceList, dependencies=READ)
async def list_invoices(
    session: core_api.Session,
    q: Annotated[str | None, Query(description="Nummer, Lieferant, Verwendungszweck")] = None,
    status_: Annotated[StatusFilter | None, Query(alias="status")] = None,
    kind: Literal["invoice", "credit_note"] | None = None,
    party_id: uuid.UUID | None = None,
    sort: Sort = "-date",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> InvoiceList:
    today = service.today()
    conditions = []
    if status_ in ("open", "overdue", "skonto"):
        conditions.append(PurchaseInvoice.status.in_(service.OPEN))
        conditions.append(PurchaseInvoice.paid_with.is_(None))  # Kleinbelege sind bezahlt
        if status_ == "overdue":
            conditions.append(PurchaseInvoice.due_date < today)
        if status_ == "skonto":
            # Skonto noch möglich: nichts bezahlt, Frist nicht abgelaufen
            conditions.append(PurchaseInvoice.paid_amount == 0)
            conditions.append(PurchaseInvoice.skonto_days.is_not(None))
            conditions.append(
                PurchaseInvoice.invoice_date + PurchaseInvoice.skonto_days
                >= today  # date + int = date
            )
    elif status_ == "receipt":
        conditions.append(PurchaseInvoice.paid_with.is_not(None))
    elif status_ == "awaiting":
        conditions.append(PurchaseInvoice.status.in_(service.OPEN))
        conditions.append(PurchaseInvoice.paid_with.is_not(None))
    elif status_ == "unassigned":
        conditions.append(PurchaseInvoice.status.not_in(("draft", "cancelled")))
        conditions.append(PurchaseInvoice.lines.any(PurchaseLine.account.is_(None)))
    elif status_:
        conditions.append(PurchaseInvoice.status == status_)
    if kind:
        conditions.append(PurchaseInvoice.kind == kind)
    if party_id:
        conditions.append(PurchaseInvoice.party_id == party_id)
    if q and q.strip():
        conditions.append(await matches(session, q))
    total = await session.scalar(
        select(func.count()).select_from(PurchaseInvoice).where(*conditions)
    )
    open_total = await session.scalar(
        select(
            func.coalesce(func.sum(PurchaseInvoice.total_gross - PurchaseInvoice.paid_amount), 0)
        ).where(
            *conditions,
            PurchaseInvoice.status.in_(service.OPEN),
            PurchaseInvoice.kind == "invoice",
            PurchaseInvoice.paid_with.is_(None),
        )
    )
    order_by = {
        "date": (
            PurchaseInvoice.invoice_date.asc().nulls_first(),
            PurchaseInvoice.number.asc().nulls_last(),
        ),
        "-date": (
            PurchaseInvoice.invoice_date.desc().nulls_first(),
            PurchaseInvoice.number.desc().nulls_first(),
        ),
        "due": (PurchaseInvoice.due_date.asc().nulls_last(),),
        "-due": (PurchaseInvoice.due_date.desc().nulls_last(),),
        "number": (PurchaseInvoice.number.asc().nulls_first(),),
        "-number": (PurchaseInvoice.number.desc().nulls_last(),),
        "total": (PurchaseInvoice.total_gross.asc(),),
        "-total": (PurchaseInvoice.total_gross.desc(),),
    }[sort]
    invoices = list(
        await session.scalars(
            select(PurchaseInvoice)
            .where(*conditions)
            .order_by(*order_by, PurchaseInvoice.created_at.desc(), PurchaseInvoice.id)
            .limit(limit)
            .offset(offset)
        )
    )
    names = await _names(session, invoices)
    return InvoiceList(
        items=[_list_item(InvoiceListItem, x, names) for x in invoices],
        total=total or 0,
        limit=limit,
        offset=offset,
        open_total=Decimal(open_total or 0),
    )


async def _open(session, *conditions) -> list[PurchaseInvoice]:
    """Offene und teilbezahlte Belege (Rechnungen und Gutschriften), ohne Kleinbelege: Die sind
    schon bezahlt und warten höchstens auf den Kontoauszug."""
    stmt = select(PurchaseInvoice).where(
        PurchaseInvoice.status.in_(service.OPEN), PurchaseInvoice.paid_with.is_(None), *conditions
    )
    return list(await session.scalars(stmt))


def _open_amount(inv: PurchaseInvoice) -> Decimal:
    return inv.total_gross - inv.paid_amount


def _overdue(inv: PurchaseInvoice, today: date) -> bool:
    return inv.due_date is not None and inv.due_date < today


def _totals(found: list[PurchaseInvoice], today: date) -> tuple[Decimal, Decimal]:
    """Offen und überfällig, nur Rechnungen (offene Gutschriften zählen nicht dazu). Gemeinsam
    für die Lieferantenakte und das Dashboard, damit die Zahlen zusammenpassen."""
    invoices = [x for x in found if x.kind == "invoice"]
    return (
        sum((_open_amount(x) for x in invoices), Decimal(0)),
        sum((_open_amount(x) for x in invoices if _overdue(x, today)), Decimal(0)),
    )


def _skonto_possible(inv: PurchaseInvoice, today: date) -> bool:
    """Skonto noch möglich: nichts bezahlt, Frist nicht abgelaufen (wie der Filter „skonto“)."""
    until = service.skonto_until(inv)
    return inv.paid_amount == 0 and until is not None and until >= today


@router.get("/parties/{party_id}/summary", response_model=PartySummary, dependencies=READ)
async def party_summary(party_id: uuid.UUID, session: core_api.Session) -> PartySummary:
    """Kennzahlen eines Lieferanten: offene und überfällige Beträge, Einkauf netto je Jahr."""
    booked = and_(
        PurchaseInvoice.party_id == party_id, PurchaseInvoice.status.not_in(("draft", "cancelled"))
    )
    count = await session.scalar(select(func.count()).select_from(PurchaseInvoice).where(booked))
    today = service.today()
    open_total, overdue_total = _totals(await _open(session, booked), today)
    year = extract("year", PurchaseInvoice.invoice_date)
    signed = func.sum(
        case(
            (PurchaseInvoice.kind == "credit_note", -PurchaseInvoice.total_net),
            else_=PurchaseInvoice.total_net,
        )
    )
    rows = (
        await session.execute(
            select(year, signed)
            .where(booked, PurchaseInvoice.invoice_date >= date(today.year - 4, 1, 1))
            .group_by(year)
        )
    ).all()
    by_year = {int(y): Decimal(v or 0) for y, v in rows}
    return PartySummary(
        count=count or 0,
        open_total=open_total,
        overdue_total=overdue_total,
        years=[
            YearAmount(year=y, net=by_year.get(y, Decimal(0)))
            for y in range(today.year - 4, today.year + 1)
        ],
    )


# ---------- Entwurf ----------


@router.get("/dashboard", response_model=DashboardDue, dependencies=READ)
async def dashboard(
    session: core_api.Session,
    limit: Annotated[int, Query(ge=1, le=20)] = 5,
    days: Annotated[int, Query(ge=0, le=365)] = 14,
) -> DashboardDue:
    """Widget „Fällige Eingangsrechnungen“ (seit 0.7): zu zahlen, überfällig, Skonto möglich,
    offene Gutschriften und die Rechnungen mit der nächsten Frist (Skonto, solange möglich,
    sonst Fälligkeit) bis `days` Tage ab heute, überfällige vorne. Ohne Fälligkeit gibt es
    gebuchte Rechnungen nicht (beim Buchen gilt dann das Rechnungsdatum)."""
    today = service.today()
    found = await _open(session)
    invoices = [x for x in found if x.kind == "invoice"]
    credits = [x for x in found if x.kind == "credit_note"]
    open_total, overdue_total = _totals(found, today)
    skonto = [x for x in invoices if _skonto_possible(x, today)]

    def deadline(inv: PurchaseInvoice) -> date | None:
        dates = [inv.due_date] if inv.due_date else []
        if _skonto_possible(inv, today):
            dates.append(service.skonto_until(inv))
        return min(dates) if dates else None

    horizon = today + timedelta(days=days)
    due = [(deadline(x), x) for x in invoices]
    due = sorted(
        ((d, x) for d, x in due if d is not None and d <= horizon),
        key=lambda t: (t[0], t[1].invoice_date or t[0], t[1].created_at),
    )
    due = due[:limit]
    names = await _names(session, [x for _, x in due])
    items = []
    for d, x in due:
        possible = _skonto_possible(x, today)
        items.append(
            DueInvoice(
                id=x.id,
                number=x.number,
                supplier=names.get(x.party_id, "") if x.party_id else (x.supplier_name or ""),
                supplier_number=x.supplier_number,
                open_amount=_open_amount(x),
                due_date=x.due_date,
                skonto_until=service.skonto_until(x) if possible else None,
                skonto_amount=service.skonto_amount(x) if possible else None,
                deadline=d,
                days_left=(d - today).days if d else None,
            )
        )
    return DashboardDue(
        open_count=len(invoices),
        open_total=open_total,
        overdue_count=sum(1 for x in invoices if _overdue(x, today)),
        overdue_total=overdue_total,
        skonto_count=len(skonto),
        skonto_total=sum((service.skonto_amount(x) or Decimal(0) for x in skonto), Decimal(0)),
        credit_count=len(credits),
        credit_total=sum((_open_amount(x) for x in credits), Decimal(0)),
        items=items,
    )


@router.post("/invoices", response_model=InvoiceOut, status_code=201, dependencies=WRITE)
async def create_invoice(
    data: InvoiceIn, session: core_api.Session, auth: core_api.Auth
) -> InvoiceOut:
    inv = PurchaseInvoice(created_by=auth.user_id, lines=[], taxes=[], files=[])
    _apply(inv, data)
    await _check(session, inv)
    session.add(inv)
    await session.flush()
    await items.assign(session, inv)
    await accounts.assign(session, inv)
    invoice_id = inv.id
    await _commit(session)
    return await _out(session, invoice_id)


@router.get("/invoices/{invoice_id}", response_model=InvoiceOut, dependencies=READ)
async def get_invoice(invoice_id: uuid.UUID, session: core_api.Session) -> InvoiceOut:
    await _load(session, invoice_id)
    return await _out(session, invoice_id)


@router.patch("/invoices/{invoice_id}", response_model=InvoiceOut, dependencies=WRITE)
async def update_invoice(
    invoice_id: uuid.UUID, data: InvoicePatch, session: core_api.Session
) -> InvoiceOut:
    inv = await _load(session, invoice_id)
    if inv.status != "draft":
        raise _conflict("Gebuchte Belege sind unveränderbar; nur die Notiz lässt sich ändern")
    _apply(inv, data)
    await _check(session, inv)
    await items.assign(session, inv)
    await accounts.assign(session, inv)
    await _commit(session)
    return await _out(session, invoice_id)


@router.post(
    "/invoices/{invoice_id}/create-supplier", response_model=InvoiceOut, dependencies=WRITE
)
async def create_supplier(
    invoice_id: uuid.UUID,
    data: CreateSupplierIn,
    session: core_api.Session,
    auth: core_api.Auth,
) -> InvoiceOut:
    """Lieferanten anlegen und dem Entwurf zuordnen (seit 0.2): aus den erkannten Daten oder
    (seit 0.53) aus den Angaben im Formular, auch ohne erkannte Daten."""
    if not core_api.has_permission(auth, "parties.write"):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Lieferanten anlegen erfordert das Recht „Kunden anlegen und bearbeiten“",
        )
    inv = await _load(session, invoice_id)
    if inv.status != "draft":
        raise _conflict("Nur bei Entwürfen möglich")
    if inv.party_id is not None:
        raise _conflict("Der Beleg hat schon einen Lieferanten")
    if data.supplier is not None:
        values = data.supplier.model_dump(exclude_none=True)
        given = [k for k in ("street", "postal_code", "city") if values.get(k)]
        if given and len(given) < 3:
            raise _unprocessable("Anschrift unvollständig: Straße, PLZ und Ort angeben")
    elif inv.supplier_data and inv.supplier_data.get("name"):
        values = inv.supplier_data
    else:
        raise _conflict("Keine erkannten Lieferantendaten am Beleg")
    if not data.force and (matches := await service.supplier_matches(session, values)):
        names = ", ".join(f"{m.party.display_name} ({m.party.number})" for m in matches)
        raise _conflict(f"Passender Partner im Stamm: {names}. Bitte zuordnen.")
    party, contacts, banks = service.supplier_party_data(values)
    try:
        res = await core_api.create_party(
            session, data=party, contacts=contacts, bank_accounts=banks
        )
    except core_api.ImportRejected as exc:
        message = "Lieferant lässt sich nicht anlegen: " + "; ".join(exc.messages)
        raise _unprocessable(message) from exc
    inv.party_id = res.party_id
    await _commit(session)
    return await _out(session, invoice_id)


@router.delete("/invoices/{invoice_id}", status_code=204, dependencies=WRITE)
async def delete_invoice(invoice_id: uuid.UUID, session: core_api.Session) -> Response:
    inv = await _load(session, invoice_id)
    try:
        await service.delete_draft(session, inv)
    except service.Conflict as exc:
        raise _conflict(str(exc)) from exc
    await _commit(session)
    return Response(status_code=204)


@router.post(
    "/invoices/{invoice_id}/iban-to-supplier",
    response_model=InvoiceOut,
    dependencies=[*READ, core_api.require("parties.write")],
)
async def iban_to_supplier(invoice_id: uuid.UUID, session: core_api.Session) -> InvoiceOut:
    """IBAN laut Beleg als Bankverbindung beim Lieferanten speichern (seit 0.58)."""
    inv = await _load(session, invoice_id)
    if inv.party_id is None:
        raise _conflict("Dem Beleg ist kein Lieferant aus dem Stamm zugeordnet")
    if not inv.iban:
        raise _conflict("Der Beleg nennt keine IBAN")
    try:
        await core_api.add_party_bank_account(session, inv.party_id, inv.iban)
    except ValueError as exc:
        raise _unprocessable(str(exc)) from exc
    await _commit(session)
    return await _out(session, invoice_id)


@router.put("/invoices/{invoice_id}/notes", response_model=InvoiceOut, dependencies=WRITE)
async def update_notes(
    invoice_id: uuid.UUID, data: NotesIn, session: core_api.Session
) -> InvoiceOut:
    """Notiz, auch an gebuchten Belegen."""
    inv = await _load(session, invoice_id)
    inv.notes = data.notes
    await _commit(session)
    return await _out(session, invoice_id)


# ---------- Dateien ----------


@router.post(
    "/invoices/{invoice_id}/files",
    response_model=InvoiceOut,
    status_code=201,
    dependencies=WRITE,
)
async def upload_file(
    invoice_id: uuid.UUID,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
    file: Annotated[UploadFile, File()],
) -> InvoiceOut:
    """Belegdatei anhängen (PDF, XML, PNG, JPEG; höchstens 20 MB). Die erste ist das Original."""
    inv = await _load(session, invoice_id)
    data = await file.read(service.MAX_FILE_SIZE + 1)
    try:
        await service.add_file(
            session,
            request.app.state.settings,
            inv,
            filename=file.filename or "beleg",
            data=data,
            user_id=auth.user_id,
        )
    except service.Conflict as exc:
        await session.rollback()
        raise _conflict(str(exc)) from exc
    except service.Invalid as exc:
        await session.rollback()
        core_api.raise_errors([(("body", "file"), str(exc))])
    await _commit(session)
    return await _out(session, invoice_id)


@router.delete(
    "/invoices/{invoice_id}/files/{file_id}", response_model=InvoiceOut, dependencies=WRITE
)
async def delete_file(
    invoice_id: uuid.UUID, file_id: uuid.UUID, session: core_api.Session
) -> InvoiceOut:
    inv = await _load(session, invoice_id)
    row = next((f for f in inv.files if f.id == file_id), None)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Datei nicht gefunden")
    try:
        await service.remove_file(session, inv, row)
    except service.Conflict as exc:
        raise _conflict(str(exc)) from exc
    await _commit(session)
    return await _out(session, invoice_id)


@router.get("/invoices/{invoice_id}/files/{file_id}", dependencies=READ)
async def download_file(
    invoice_id: uuid.UUID, file_id: uuid.UUID, request: Request, session: core_api.Session
) -> Response:
    """Belegdatei herunterladen; die Prüfsumme wird kontrolliert."""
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
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{url_quote(row.filename)}",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


# ---------- Buchen und Stornieren ----------


async def book_and_pay(session, inv: PurchaseInvoice, auth: core_api.AuthContext) -> list[str]:
    """Buchen ohne Commit; bar bezahlte Kleinbelege sind danach bezahlt. Gibt Hinweise anderer
    Module zurück, Fehler als HTTPException."""
    if inv.paid_with == "cash" and not core_api.has_permission(auth, "eingangsrechnungen.pay"):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Bar bezahlte Kleinbelege buchen erfordert das Recht „Eingangsrechnungen bezahlen“",
        )
    if inv.party_id is not None and not inv.supplier_name:
        # Name zum Zeitpunkt der Buchung festhalten (der Stamm kann sich ändern)
        party = await core_api.get_party(session, inv.party_id)
        inv.supplier_name = party.display_name if party else None
    try:
        await service.book(session, inv, auth.user_id)
        if inv.paid_with == "cash" and service.open_amount(inv) > 0:
            await service.add_payment(
                session,
                inv,
                paid_on=inv.invoice_date,
                amount=service.open_amount(inv),
                method="cash",
                user_id=auth.user_id,
            )
    except service.Conflict as exc:
        await session.rollback()
        raise _conflict(str(exc)) from exc
    except service.Invalid as exc:
        await session.rollback()
        raise _unprocessable(str(exc)) from exc
    return await hooks.notify(session, inv, "booked")


@router.post("/invoices/{invoice_id}/book", response_model=InvoiceOut, dependencies=WRITE)
async def book_invoice(
    invoice_id: uuid.UUID, session: core_api.Session, auth: core_api.Auth
) -> InvoiceOut:
    """Buchen: Belegnummer, danach unveränderbar (GoBD)."""
    inv = await _load(session, invoice_id)
    notices = await book_and_pay(session, inv, auth)
    await _commit(session)
    return await _out(session, invoice_id, notices)


@router.post("/invoices/{invoice_id}/cancel", response_model=InvoiceOut, dependencies=WRITE)
async def cancel_invoice(
    invoice_id: uuid.UUID, data: CancelIn, session: core_api.Session
) -> InvoiceOut:
    """Gebuchten Beleg stornieren (Erfassungsfehler); danach neu erfassen."""
    inv = await _load(session, invoice_id)
    try:
        await service.cancel(session, inv, data.reason)
    except service.Conflict as exc:
        raise _conflict(str(exc)) from exc
    notices = await hooks.notify(session, inv, "cancelled")
    await _commit(session)
    return await _out(session, invoice_id, notices)


# ---------- Zahlungen ----------


@router.post(
    "/invoices/{invoice_id}/payments",
    response_model=InvoiceOut,
    status_code=201,
    dependencies=PAY,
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
            user_id=auth.user_id,
        )
    except service.Conflict as exc:
        raise _conflict(str(exc)) from exc
    except service.Invalid as exc:
        core_api.raise_errors([(("body", "amount"), str(exc))])
    await _commit(session)
    return await _out(session, invoice_id)


@router.delete(
    "/invoices/{invoice_id}/payments/{payment_id}",
    response_model=InvoiceOut,
    dependencies=PAY,
)
async def delete_payment(
    invoice_id: uuid.UUID, payment_id: uuid.UUID, session: core_api.Session
) -> InvoiceOut:
    """Falsch erfasste Zahlung entfernen (bleibt im Protokoll); Verrechnungen paarweise."""
    inv = await _load(session, invoice_id)
    payment = await session.get(PurchasePayment, payment_id)
    if payment is None or payment.invoice_id != inv.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Zahlung nicht gefunden")
    if inv.status == "cancelled":
        raise _conflict("Der Beleg ist storniert")
    await service.delete_payment(session, payment)
    await _commit(session)
    return await _out(session, invoice_id)


@router.get(
    "/invoices/{invoice_id}/credit-targets",
    response_model=list[CreditTarget],
    dependencies=READ,
)
async def credit_targets(invoice_id: uuid.UUID, session: core_api.Session) -> list[CreditTarget]:
    """Offene Rechnungen desselben Lieferanten, mit denen sich die Gutschrift verrechnen lässt."""
    inv = await _load(session, invoice_id)
    if inv.kind != "credit_note" or inv.party_id is None:
        return []
    rows = await session.scalars(
        select(PurchaseInvoice)
        .where(
            PurchaseInvoice.party_id == inv.party_id,
            PurchaseInvoice.kind == "invoice",
            PurchaseInvoice.status.in_(service.OPEN),
        )
        .order_by(PurchaseInvoice.invoice_date)
    )
    return [
        CreditTarget(
            id=x.id,
            number=x.number or "",
            supplier_number=x.supplier_number,
            invoice_date=x.invoice_date,
            open_amount=service.open_amount(x),
        )
        for x in rows
    ]


@router.post(
    "/invoices/{invoice_id}/offset",
    response_model=InvoiceOut,
    status_code=201,
    dependencies=PAY,
)
async def offset_credit(
    invoice_id: uuid.UUID, data: OffsetIn, session: core_api.Session, auth: core_api.Auth
) -> InvoiceOut:
    """Gutschrift mit einer offenen Rechnung desselben Lieferanten verrechnen."""
    credit = await _load(session, invoice_id)
    target = await _load(session, data.invoice_id)
    try:
        await service.offset(
            session, credit, target, data.on or service.today(), user_id=auth.user_id
        )
    except service.Conflict as exc:
        raise _conflict(str(exc)) from exc
    except service.Invalid as exc:
        raise _unprocessable(str(exc)) from exc
    await _commit(session)
    return await _out(session, invoice_id)
