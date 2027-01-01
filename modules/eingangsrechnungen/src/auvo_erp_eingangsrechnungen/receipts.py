"""Kleinbelege (seit 0.66): Kassenbons mit Foto schnell erfassen, später prüfen und buchen.

Ein Kleinbeleg ist eine Eingangsrechnung mit `paid_with`: Er ist beim Erfassen schon bezahlt.
Bar gilt er mit dem Buchen als bezahlt; Karte und PayPal bleiben offen, bis die Buchung im
Kontoauszug erscheint (sonst zählte die Ausgabe doppelt). Zu zahlen ist er nie: Er fehlt in
„Zu zahlen“, „Überfällig“ und bei den Überweisungen.
"""

import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated, Literal

from auvo_erp import core_api
from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlalchemy import select

from . import accounts, service
from .api import READ, WRITE, _check, _commit, _conflict, _out, book_and_pay
from .models import PurchaseInvoice
from .schemas import FileOut, InvoiceOut, LineOut, PaidWith, _Base, _text

router = APIRouter(tags=["Eingangsrechnungen"])

# Wofür: Schlüssel, Bezeichnung (wird die Position), Konto (None = Standardkonto Einkauf)
CATEGORIES = (
    ("material", "Material und Ware", None),
    ("buero", "Bürobedarf", "4930"),
    ("porto", "Porto", "4910"),
    ("verpackung", "Verpackung", "4710"),
    ("werkzeug", "Werkzeug und Kleingeräte", "4985"),
    ("reinigung", "Reinigung", "4250"),
    ("reise", "Parken, Fahrkarten, Reise", "4670"),
    ("sonstiges", "Sonstiges", "4980"),
)
LABELS = {key: label for key, label, _ in CATEGORIES}


class AmountIn(_Base):
    tax_rate: Annotated[Decimal, Field(ge=0, le=100, decimal_places=2)]
    gross: Annotated[Decimal, Field(gt=0, le=10**6, decimal_places=2)]


class ReceiptIn(_Base):
    supplier: Annotated[str, Field(min_length=1, max_length=200)]
    day: date
    category: Literal[tuple(LABELS)]  # type: ignore[valid-type]
    paid_with: PaidWith
    amounts: Annotated[list[AmountIn], Field(min_length=1, max_length=5)]
    notes: _text(10000) = None

    @field_validator("day")
    @classmethod
    def _day(cls, v: date) -> date:
        # ein Tag Luft: Der Server kann in einer anderen Zeitzone laufen als das Handy
        if v > service.today() + timedelta(days=1):
            raise ValueError("Das Datum liegt in der Zukunft")
        return v

    @field_validator("amounts")
    @classmethod
    def _rates(cls, v: list[AmountIn]) -> list[AmountIn]:
        if len({a.tax_rate for a in v}) != len(v):
            raise ValueError("Jeden Steuersatz nur einmal angeben")
        return v


class CategoryOut(BaseModel):
    key: str
    label: str
    account: str | None = None
    account_label: str | None = None


class SupplierHint(BaseModel):
    name: str
    category: str | None  # zuletzt genutzt


class ReceiptOptions(BaseModel):
    categories: list[CategoryOut]
    suppliers: list[SupplierHint]


class Duplicate(BaseModel):
    id: uuid.UUID
    number: str | None


class ReceiptDraft(BaseModel):
    id: uuid.UUID
    supplier: str
    day: date | None
    total_gross: Decimal
    paid_with: str
    notes: str | None
    lines: list[LineOut]
    file: FileOut | None
    errors: list[str]
    warnings: list[str]


class BookIn(BaseModel):
    ids: Annotated[list[uuid.UUID], Field(min_length=1, max_length=200)]


class BookFailure(BaseModel):
    id: uuid.UUID
    supplier: str
    message: str


class BookResult(BaseModel):
    booked: int
    failed: list[BookFailure]
    notices: list[str]


async def _categories(session) -> list[CategoryOut]:
    kt = await accounts.konten(session)
    out = []
    for key, label, number in CATEGORIES:
        item = CategoryOut(key=key, label=label)
        if kt is not None:
            info = await kt.get_account(
                session, number or await kt.default_account(session, "purchase")
            )
            if info is not None:
                item.account, item.account_label = info.number, info.label
        out.append(item)
    return out


def _category_of(inv: PurchaseInvoice, categories: list[CategoryOut]) -> str | None:
    """Zuletzt genutzte Kategorie: das Konto zählt vor der Bezeichnung (es kann beim Prüfen
    geändert worden sein)."""
    if not inv.lines:
        return None
    line = inv.lines[0]
    named = next((c for c in categories if c.label == line.name), None)
    if named is not None and (line.account is None or named.account == line.account):
        return named.key
    by_account = next((c for c in categories if c.account and c.account == line.account), None)
    return (by_account or named).key if by_account or named else None


@router.get("/receipts/options", response_model=ReceiptOptions, dependencies=WRITE)
async def options(session: core_api.Session) -> ReceiptOptions:
    """Kategorien mit Konto und bekannte Händler mit der zuletzt genutzten Kategorie."""
    categories = await _categories(session)
    rows = await session.scalars(
        select(PurchaseInvoice)
        .where(
            PurchaseInvoice.paid_with.is_not(None),
            PurchaseInvoice.supplier_name.is_not(None),
            PurchaseInvoice.status != "cancelled",
        )
        .order_by(PurchaseInvoice.created_at.desc())
        .limit(500)
    )
    known: dict[str, SupplierHint] = {}
    for inv in rows:
        key = inv.supplier_name.strip().lower()
        if key not in known:
            known[key] = SupplierHint(
                name=inv.supplier_name, category=_category_of(inv, categories)
            )
    return ReceiptOptions(categories=categories, suppliers=list(known.values()))


@router.get("/receipts/duplicates", response_model=list[Duplicate], dependencies=WRITE)
async def duplicates(
    session: core_api.Session,
    supplier: Annotated[str, Query(max_length=200)],
    day: date,
    gross: Annotated[Decimal, Query(gt=0, le=10**7)],
) -> list[Duplicate]:
    """Belege mit gleichem Händler, Datum und Betrag (Warnung vor dem Speichern)."""
    found = await service.same_receipts(session, supplier, day, gross)
    return [Duplicate(id=x.id, number=x.number) for x in found]


@router.post("/receipts", response_model=InvoiceOut, status_code=201, dependencies=WRITE)
async def create_receipt(
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
    data: Annotated[str, Form(description="ReceiptIn als JSON", max_length=20000)],
    file: Annotated[UploadFile, File()],
) -> InvoiceOut:
    """Kleinbeleg als Entwurf speichern, Angaben und Foto in einem Schritt."""
    try:
        values = ReceiptIn.model_validate_json(data)
    except ValidationError as exc:
        core_api.raise_errors(
            [
                (("body", *e["loc"]), e["msg"].removeprefix("Value error, "))
                for e in exc.errors(include_url=False)
            ]
        )
        raise  # nicht erreichbar, raise_errors wirft immer
    categories = {c.key: c for c in await _categories(session)}
    category = categories[values.category]
    inv = PurchaseInvoice(
        created_by=auth.user_id,
        supplier_name=values.supplier,
        invoice_date=values.day,
        paid_with=values.paid_with,
        prices_gross=True,
        notes=values.notes,
        lines=[],
        taxes=[],
        files=[],
    )
    lines = [
        service.LineData(
            category.label,
            Decimal(1),
            a.gross,
            a.tax_rate,
            no_item=True,
            item_source="manual",
            account=category.account,
            account_source="manual" if category.account else None,
        )
        for a in values.amounts
    ]
    service.apply_lines(inv, lines, {})
    await _check(session, inv)
    session.add(inv)
    await session.flush()
    await accounts.assign(session, inv)
    try:
        await service.add_file(
            session,
            request.app.state.settings,
            inv,
            filename=file.filename or "beleg.jpg",
            data=await file.read(service.MAX_FILE_SIZE + 1),
            user_id=auth.user_id,
        )
    except service.Conflict as exc:
        await session.rollback()
        raise _conflict(str(exc)) from exc
    except service.Invalid as exc:
        await session.rollback()
        core_api.raise_errors([(("body", "file"), str(exc))])
    invoice_id = inv.id
    await _commit(session)
    return await _out(session, invoice_id)


@router.get("/receipts/drafts", response_model=list[ReceiptDraft], dependencies=READ)
async def drafts(session: core_api.Session) -> list[ReceiptDraft]:
    """Kleinbelege, die noch zu prüfen und zu buchen sind, älteste zuerst."""
    rows = list(
        await session.scalars(
            select(PurchaseInvoice)
            .where(PurchaseInvoice.paid_with.is_not(None), PurchaseInvoice.status == "draft")
            .order_by(PurchaseInvoice.invoice_date, PurchaseInvoice.created_at)
            .limit(200)
        )
    )
    labels = await accounts.labels(
        session, {ln.account for inv in rows for ln in inv.lines if ln.account}
    )
    names = await core_api.party_names(session, [inv.party_id for inv in rows])
    out = []
    for inv in rows:
        lines = [LineOut.model_validate(ln) for ln in inv.lines]
        for line in lines:
            line.account_label = labels.get(line.account)
        original = next((f for f in inv.files if f.role == "original"), None)
        out.append(
            ReceiptDraft(
                id=inv.id,
                supplier=names.get(inv.party_id) or inv.supplier_name or "",
                day=inv.invoice_date,
                total_gross=inv.total_gross,
                paid_with=inv.paid_with,
                notes=inv.notes,
                lines=lines,
                file=FileOut.model_validate(original) if original else None,
                errors=await service.booking_errors(session, inv),
                warnings=await service.warnings(session, inv),
            )
        )
    return out


@router.post("/receipts/book", response_model=BookResult, dependencies=WRITE)
async def book_receipts(data: BookIn, session: core_api.Session, auth: core_api.Auth) -> BookResult:
    """Geprüfte Kleinbelege buchen, jeden für sich: Ein Fehler hält die übrigen nicht auf."""
    result = BookResult(booked=0, failed=[], notices=[])
    for invoice_id in dict.fromkeys(data.ids):
        inv = await session.get(PurchaseInvoice, invoice_id)
        if inv is None or inv.paid_with is None:
            result.failed.append(
                BookFailure(id=invoice_id, supplier="", message="Kleinbeleg nicht gefunden")
            )
            continue
        supplier = inv.supplier_name or ""
        try:
            notices = await book_and_pay(session, inv, auth)
            await _commit(session)
        except HTTPException as exc:
            await session.rollback()
            result.failed.append(
                BookFailure(id=invoice_id, supplier=supplier, message=str(exc.detail))
            )
            continue
        result.booked += 1
        result.notices += [n for n in notices if n not in result.notices]
    return result
