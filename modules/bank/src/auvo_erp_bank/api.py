"""REST-API der Bank: /api/bank/…"""

import re
import uuid
from datetime import timedelta
from typing import Annotated, Literal

from auvo_erp import core_api
from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile, status
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from . import __version__, camt, fints, links, service, tables, transfers
from .matching import format_iban, iban_valid, normalize_iban
from .models import BankAccount, BankLine, BankLinePayment, BankRule
from .schemas import (
    AccountHit,
    AccountIn,
    AccountOut,
    AccountPatch,
    AssignIn,
    BatchStart,
    BatchView,
    DashboardLines,
    FintsAccessIn,
    FintsAccessOut,
    FintsAnswer,
    FintsStart,
    FintsStatus,
    FintsStep,
    ImportOut,
    InvoiceCandidate,
    LineList,
    LineOut,
    LinePayment,
    MatchIn,
    OtherIn,
    PaypalStatus,
    PrivateIn,
    PromoteIn,
    PurchaseCandidate,
    PurchasesIn,
    RuleIn,
    RuleOut,
    RulesMigrated,
    StaleAccount,
    TableIn,
    TablePreview,
    TransferCandidate,
    TransferIn,
    TransferOrderOut,
    TransferResolve,
    TransferStart,
    TransferStep,
    TransferView,
)

READ = [core_api.require("bank.read")]
IMPORT = [core_api.require("bank.import")]
MANAGE = [core_api.require("bank.manage")]
PAY = [core_api.require("bank.pay"), core_api.require("eingangsrechnungen.pay")]

router = APIRouter(tags=["Bank"])

# einfache Prüfung der PayPal-Adressen (Konto, Regeln nach E-Mail)
EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


def _conflict(message: str) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, message)


def _unprocessable(message: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, message)


def _not_found(message: str) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, message)


async def _commit(session) -> None:
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        text = str(exc.orig)
        if "uq_bank_accounts_iban" in text:
            raise _conflict("Ein Konto mit dieser IBAN gibt es schon") from exc
        if "uq_bank_accounts_email" in text:
            raise _conflict("Ein PayPal-Konto mit dieser E-Mail gibt es schon") from exc
        if "uq_bank_rules_pattern" in text:
            raise _conflict("Eine Regel mit diesem Muster gibt es schon") from exc
        if "uq_bank_line_payments_payment" in text:
            raise _conflict("Zahlung ist schon einer anderen Buchung zugeordnet") from exc
        raise _conflict("Datenkonflikt beim Speichern") from exc


async def _run(session, coro) -> None:
    """Fehler der Logik in HTTP-Antworten übersetzen und speichern."""
    try:
        await coro
    except LookupError as exc:
        raise _not_found(str(exc)) from exc
    except service.Conflict as exc:
        raise _conflict(str(exc)) from exc
    except service.Invalid as exc:
        raise _unprocessable(str(exc)) from exc
    await _commit(session)


# ---------- Konten ----------


async def _account_out(session, a: BankAccount) -> AccountOut:
    open_count = await session.scalar(
        select(func.count())
        .select_from(BankLine)
        .where(BankLine.account_id == a.id, BankLine.status == "open")
    )
    return AccountOut(
        id=a.id,
        name=a.name,
        kind=a.kind,
        iban=format_iban(a.iban) if a.iban else None,
        email=a.email,
        business_only=a.business_only,
        bic=a.bic,
        balance=a.balance,
        balance_date=a.balance_date,
        last_import_at=a.last_import_at,
        archived=a.archived_at is not None,
        open_count=open_count or 0,
        fints=FintsAccessOut(blz=a.fints_blz or "", url=a.fints_url) if a.fints_url else None,
    )


@router.get("/accounts", response_model=list[AccountOut], dependencies=READ)
async def list_accounts(session: core_api.Session, archived: bool = False) -> list[AccountOut]:
    stmt = select(BankAccount).order_by(BankAccount.name)
    if not archived:
        stmt = stmt.where(BankAccount.archived_at.is_(None))
    return [await _account_out(session, a) for a in await session.scalars(stmt)]


def _checked_iban(value: str | None) -> str:
    iban = normalize_iban(value or "")
    if not iban:
        core_api.raise_errors([(("body", "iban"), "IBAN fehlt")])
    if not iban_valid(iban):
        core_api.raise_errors([(("body", "iban"), "IBAN ist ungültig (Prüfziffer)")])
    return iban


def _checked_email(value: str | None) -> str:
    email = (value or "").strip().lower()
    if not EMAIL.fullmatch(email):
        core_api.raise_errors([(("body", "email"), "E-Mail des PayPal-Kontos fehlt")])
    return email


@router.post("/accounts", response_model=AccountOut, status_code=201, dependencies=MANAGE)
async def create_account(data: AccountIn, session: core_api.Session) -> AccountOut:
    iban = email = None
    if data.kind == "card" and not data.iban:
        pass  # klassische Kreditkarte (seit 0.99)
    elif data.kind != "paypal":
        iban = _checked_iban(data.iban)
    else:
        email = _checked_email(data.email)
    account = BankAccount(
        name=data.name,
        kind=data.kind,
        iban=iban,
        email=email,
        bic=data.bic.upper() if data.bic and data.kind != "paypal" else None,
        business_only=data.business_only,
        hash_salt=service.new_salt(),
    )
    session.add(account)
    await _commit(session)
    return await _account_out(session, account)


@router.patch("/accounts/{account_id}", response_model=AccountOut, dependencies=MANAGE)
async def update_account(
    account_id: uuid.UUID, data: AccountPatch, session: core_api.Session
) -> AccountOut:
    account = await session.get(BankAccount, account_id)
    if account is None:
        raise _not_found("Konto nicht gefunden")
    fields = data.model_dump(exclude_unset=True)
    if "name" in fields and fields["name"]:
        account.name = fields["name"]
    # seit 0.44: Art (Bankkonto ↔ Karte), IBAN und E-Mail; Änderungen stehen im Audit-Log
    kind = fields.get("kind") or account.kind
    if kind != account.kind:
        if "paypal" in (kind, account.kind):
            core_api.raise_errors([(("body", "kind"), "PayPal-Konten bleiben PayPal-Konten")])
        if kind == "bank" and not account.iban:
            _checked_iban(fields.get("iban"))  # ein Bankkonto braucht eine IBAN
        account.kind = kind
        if kind != "bank":
            fints.clear_access(account)
    # leer heißt bei Karten: hat keine IBAN (seit 0.99)
    plain = account.kind == "card" and "iban" in fields and not fields["iban"]
    if plain or (fields.get("iban") is not None and account.kind != "paypal"):
        iban = None if plain else _checked_iban(fields["iban"])
        if iban != account.iban:
            used = await session.scalar(
                select(BankLine.id).where(BankLine.account_id == account.id).limit(1)
            )
            # eine Karte ohne IBAN darf sie nachtragen: ihre Prüfsummen enthalten keine
            if used is not None and account.iban:
                raise _conflict(
                    "Die IBAN lässt sich nach dem ersten Einlesen nicht mehr ändern "
                    "(eingelesene Buchungen würden sonst doppelt erkannt); neues Konto anlegen"
                )
            account.iban = iban
    if fields.get("email") is not None and account.kind == "paypal":
        account.email = _checked_email(fields["email"])
    if "bic" in fields:
        account.bic = fields["bic"].upper() if fields["bic"] else None
    if fields.get("business_only") is not None:
        account.business_only = fields["business_only"]
    if "archived" in fields and fields["archived"] is not None:
        account.archived_at = service.now() if fields["archived"] else None
    await _commit(session)
    return await _account_out(session, account)


@router.put("/accounts/{account_id}/fints", response_model=AccountOut, dependencies=MANAGE)
async def set_fints(
    request: Request, account_id: uuid.UUID, data: FintsAccessIn, session: core_api.Session
) -> AccountOut:
    """Zugang für den Abruf über FinTS speichern (seit 0.63); die PIN gehört nicht dazu."""
    account = await session.get(BankAccount, account_id)
    if account is None:
        raise _not_found("Konto nicht gefunden")
    try:
        fints.set_access(session, request.app.state.settings, account, data)
    except service.Invalid as exc:
        raise _unprocessable(str(exc)) from exc
    await _commit(session)
    return await _account_out(session, account)


@router.delete("/accounts/{account_id}/fints", response_model=AccountOut, dependencies=MANAGE)
async def remove_fints(account_id: uuid.UUID, session: core_api.Session) -> AccountOut:
    account = await session.get(BankAccount, account_id)
    if account is None:
        raise _not_found("Konto nicht gefunden")
    fints.clear_access(account)
    await _commit(session)
    return await _account_out(session, account)


# ---------- Einlesen ----------


@router.post("/imports", response_model=ImportOut, status_code=201, dependencies=IMPORT)
async def import_statement(
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
    file: Annotated[UploadFile, File()],
    account_id: Annotated[uuid.UUID | None, Form()] = None,
) -> ImportOut:
    """Kontoauszug (CAMT.052/053), seit 0.5 PayPal-Aktivitäten und seit 0.44 C24-Umsätze (CSV)
    einlesen. Die Datei wird nicht gespeichert; als privat ausgeblendete Buchungen stehen nur
    in dieser Antwort.
    `account_id` wählt bei mehreren PayPal-Konten das Konto."""
    data = await file.read(camt.MAX_BYTES + 1)
    try:
        result = await service.import_statement(
            session, request.app.state.settings, data, auth.user_id, account_id
        )
    except service.Invalid as exc:
        raise _unprocessable(str(exc)) from exc
    await _commit(session)
    return result


def _table_in(data: str) -> TableIn:
    try:
        return TableIn.model_validate_json(data)
    except ValidationError as exc:
        raise _unprocessable("Zuordnung der Spalten ist nicht lesbar") from exc


@router.post("/imports/preview", response_model=TablePreview, dependencies=IMPORT)
async def preview_table(
    session: core_api.Session,
    file: Annotated[UploadFile, File()],
    data: Annotated[str, Form(max_length=50_000)] = "{}",
) -> TablePreview:
    """Umsatzliste einer Bank (CSV, Excel) ansehen und Spalten zuordnen (seit 0.99)."""
    content = await file.read(camt.MAX_BYTES + 1)
    try:
        return await tables.preview(session, content, _table_in(data))
    except service.Invalid as exc:
        raise _unprocessable(str(exc)) from exc


@router.post("/imports/table", response_model=ImportOut, status_code=201, dependencies=IMPORT)
async def import_table(
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
    file: Annotated[UploadFile, File()],
    data: Annotated[str, Form(max_length=50_000)],
) -> ImportOut:
    """Umsatzliste mit der Zuordnung aus der Vorschau einlesen (seit 0.99)."""
    content = await file.read(camt.MAX_BYTES + 1)
    try:
        result = await tables.run(
            session, request.app.state.settings, content, _table_in(data), auth.user_id
        )
    except service.Invalid as exc:
        raise _unprocessable(str(exc)) from exc
    await _commit(session)
    return result


@router.get("/paypal", response_model=PaypalStatus, dependencies=READ)
async def paypal_status(request: Request, session: core_api.Session) -> PaypalStatus:
    """Stand des Abrufs über die PayPal-API (seit 0.45) für die Karte „Kontoauszug einlesen“."""
    conf = await core_api.module_settings(
        session, request.app.state.settings, service.BankEinstellungen
    )
    if not conf.paypal_api_enabled:
        return PaypalStatus(enabled=False)
    try:
        account = await service.paypal_api_account(session, conf)
    except service.Invalid as exc:
        return PaypalStatus(enabled=True, problem=str(exc))
    job = await core_api.job_status(session, "bank.paypal")
    return PaypalStatus(
        enabled=True,
        account_id=account.id,
        account_name=account.name,
        automatic=account.business_only,
        last_import_at=account.last_import_at,
        last_run_at=job.finished_at if job else None,
        error=job.error if job else None,
    )


@router.post("/paypal/fetch", response_model=ImportOut, dependencies=IMPORT)
async def paypal_fetch(
    request: Request, session: core_api.Session, auth: core_api.Auth
) -> ImportOut:
    """Jetzt über die PayPal-API abrufen (seit 0.45); Antwort wie beim Hochladen, mit den als
    privat ausgeblendeten Buchungen."""
    try:
        result = await service.fetch_paypal(session, request.app.state.settings, auth.user_id)
    except service.Invalid as exc:
        raise _unprocessable(str(exc)) from exc
    await _commit(session)
    return result


@router.get("/fints", response_model=FintsStatus, dependencies=READ)
async def fints_status(request: Request, session: core_api.Session) -> FintsStatus:
    """Bankkonten mit eingerichtetem FinTS-Zugang (seit 0.63)."""
    return await fints.status(session, request.app.state.settings)


async def _fints_step(session, coro) -> FintsStep:
    try:
        step = await coro
    except LookupError as exc:
        raise _not_found(str(exc)) from exc
    except service.Conflict as exc:
        raise _conflict(str(exc)) from exc
    except service.Invalid as exc:
        raise _unprocessable(str(exc)) from exc
    await _commit(session)
    return step


@router.post("/fints/{account_id}/start", response_model=FintsStep, dependencies=IMPORT)
async def fints_start(
    request: Request,
    account_id: uuid.UUID,
    data: FintsStart,
    session: core_api.Session,
    auth: core_api.Auth,
) -> FintsStep:
    """Umsätze bei der Bank abrufen. Antwort ist eine Rückfrage (Verfahren, Freigabe, TAN) oder
    gleich das Ergebnis. Die PIN bleibt nur bis zum Ende des Abrufs im Arbeitsspeicher."""
    return await _fints_step(
        session,
        fints.start(
            session,
            request.app.state.settings,
            account_id,
            data.pin,
            data.since,
            user_id=auth.user_id,
            tenant_id=auth.tenant_id,
            version=__version__,
        ),
    )


@router.post("/fints/sessions/{token}", response_model=FintsStep, dependencies=IMPORT)
async def fints_answer(
    request: Request,
    token: str,
    data: FintsAnswer,
    session: core_api.Session,
    auth: core_api.Auth,
) -> FintsStep:
    """Rückfrage beantworten; bei einer Freigabe in der App ohne `answer`."""
    return await _fints_step(
        session,
        fints.proceed(
            session,
            request.app.state.settings,
            token,
            data.answer,
            user_id=auth.user_id,
            tenant_id=auth.tenant_id,
        ),
    )


@router.delete("/fints/sessions/{token}", status_code=204, dependencies=IMPORT)
async def fints_cancel(token: str, auth: core_api.Auth) -> None:
    fints.cancel(token, auth.user_id, auth.tenant_id)


# ---------- Überweisen über FinTS (seit 0.88) ----------


@router.get("/transfers/{transfer_id}", response_model=TransferView, dependencies=PAY)
async def transfer_view(
    request: Request, transfer_id: uuid.UUID, session: core_api.Session
) -> TransferView:
    """Vorbereitete Überweisung aus den Eingangsrechnungen: Konten, Hindernis, letzter Versuch."""
    return await _transfer(transfers.view(session, request.app.state.settings, transfer_id))


async def _transfer(coro):
    try:
        return await coro
    except LookupError as exc:
        raise _not_found(str(exc)) from exc
    except service.Conflict as exc:
        raise _conflict(str(exc)) from exc
    except service.Invalid as exc:
        raise _unprocessable(str(exc)) from exc


@router.post("/transfers/{transfer_id}/start", response_model=TransferStep, dependencies=PAY)
async def transfer_start(
    request: Request,
    transfer_id: uuid.UUID,
    data: TransferStart,
    session: core_api.Session,
    auth: core_api.Auth,
) -> TransferStep:
    """Überweisung an die Bank senden. Antwort ist eine Rückfrage (Empfänger, Freigabe, TAN) oder
    das Ergebnis. Der Stand ist gespeichert, bevor der Auftrag hinausgeht."""
    return await _transfer(
        transfers.start(
            session,
            request.app.state.settings,
            transfer_id,
            data,
            user_id=auth.user_id,
            tenant_id=auth.tenant_id,
            version=__version__,
        )
    )


@router.get("/transfer-batches/{batch_id}", response_model=BatchView, dependencies=PAY)
async def batch_view(request: Request, batch_id: uuid.UUID, session: core_api.Session) -> BatchView:
    """Sammelauftrag aus den Eingangsrechnungen (seit 0.95): Konten, Hindernisse, letzter Stand."""
    return await _transfer(transfers.batch_view(session, request.app.state.settings, batch_id))


@router.post("/transfer-batches/{batch_id}/start", response_model=TransferStep, dependencies=PAY)
async def batch_start(
    request: Request,
    batch_id: uuid.UUID,
    data: BatchStart,
    session: core_api.Session,
    auth: core_api.Auth,
) -> TransferStep:
    """Mehrere Überweisungen in einem Auftrag senden. Rückfragen laufen wie bei der einzelnen
    Überweisung über `/transfers/sessions/{token}`."""
    return await _transfer(
        transfers.start_batch(
            session,
            request.app.state.settings,
            batch_id,
            data,
            user_id=auth.user_id,
            tenant_id=auth.tenant_id,
            version=__version__,
        )
    )


@router.post("/transfer-batches/{batch_id}/resolve", response_model=BatchView, dependencies=PAY)
async def batch_resolve(
    request: Request,
    batch_id: uuid.UUID,
    data: TransferResolve,
    session: core_api.Session,
    auth: core_api.Auth,
) -> BatchView:
    """Alle unklaren Überweisungen des Sammelauftrags klären: ausgeführt oder nicht."""
    return await _transfer(
        transfers.resolve_batch(
            session, request.app.state.settings, batch_id, data.executed, user_id=auth.user_id
        )
    )


@router.post("/transfers/sessions/{token}", response_model=TransferStep, dependencies=PAY)
async def transfer_answer(
    request: Request,
    token: str,
    data: FintsAnswer,
    session: core_api.Session,
    auth: core_api.Auth,
) -> TransferStep:
    """Rückfrage beantworten: TAN, `ok` für den Empfänger, leer nach der Freigabe in der App."""
    return await _transfer(
        transfers.proceed(
            session,
            request.app.state.settings,
            token,
            data.answer,
            user_id=auth.user_id,
            tenant_id=auth.tenant_id,
        )
    )


@router.delete(
    "/transfers/sessions/{token}", response_model=TransferOrderOut | None, dependencies=PAY
)
async def transfer_cancel(
    token: str, session: core_api.Session, auth: core_api.Auth
) -> TransferOrderOut | None:
    """Abbrechen. Liegt der Auftrag schon zur Freigabe bei der Bank, gilt er als unklar."""
    return await transfers.cancel(session, token, user_id=auth.user_id, tenant_id=auth.tenant_id)


@router.post("/transfers/{transfer_id}/resolve", response_model=TransferOrderOut, dependencies=PAY)
async def transfer_resolve(
    transfer_id: uuid.UUID, data: TransferResolve, session: core_api.Session, auth: core_api.Auth
) -> TransferOrderOut:
    """Unklare Überweisung nach einem Blick ins Konto klären: ausgeführt oder nicht."""
    return await _transfer(
        transfers.resolve(session, transfer_id, data.executed, user_id=auth.user_id)
    )


@router.post("/imports/promote", dependencies=IMPORT)
async def promote(data: PromoteIn, session: core_api.Session, auth: core_api.Auth) -> dict:
    """Als privat ausgeblendete Buchungen doch als geschäftlich übernehmen."""
    try:
        count = await service.promote(session, data.account_id, data.items, data.rule, auth.user_id)
    except service.Invalid as exc:
        raise _unprocessable(str(exc)) from exc
    await _commit(session)
    return {"promoted": count}


# ---------- Buchungen ----------


async def _line_out(
    session,
    line: BankLine,
    names: dict[uuid.UUID, str],
    ctx: service.Context | None,
    labels: dict[str, str] | None = None,
) -> LineOut:
    found = list(
        await session.scalars(select(BankLinePayment).where(BankLinePayment.line_id == line.id))
    )
    infos = {}
    for module in {x.module for x in found}:
        api = await service.payment_api(session, module)
        if api is not None:
            ids = [x.payment_id for x in found if x.module == module]
            infos |= {p.id: p for p in await api.payments_by_ids(session, ids)}
    payments = []
    for x in found:
        p = infos.get(x.payment_id)
        payments.append(
            LinePayment(
                id=x.payment_id,
                kind=x.kind,
                module=x.module,
                invoice_id=p.invoice_id if p else None,
                invoice_number=p.invoice_number if p else None,
                amount=p.amount if p else None,
                method=p.method if p else None,
            )
        )
    suggestion = None
    if ctx is not None and line.status == "open":
        _, suggestion = await service.suggest(session, ctx, service._booking(line))
        if suggestion.account:
            found_labels = await links.account_labels(session, {suggestion.account})
            suggestion.account_label = found_labels.get(suggestion.account)
    transfer = None
    if line.transfer_line_id is not None:
        other = await session.get(BankLine, line.transfer_line_id)
        if other is not None:
            transfer = TransferCandidate(
                id=other.id,
                account_id=other.account_id,
                account_name=names.get(other.account_id, "–"),
                booking_date=other.booking_date,
                amount=other.amount,
                counterparty_name=other.counterparty_name,
            )
    if labels is None:
        labels = await links.account_labels(session, {line.account} if line.account else set())
    return LineOut(
        id=line.id,
        account_id=line.account_id,
        account_name=names.get(line.account_id, "–"),
        status=line.status,
        booking_date=line.booking_date,
        value_date=line.value_date,
        amount=line.amount,
        currency=line.currency,
        counterparty_name=line.counterparty_name,
        counterparty_iban=format_iban(line.counterparty_iban) if line.counterparty_iban else None,
        counterparty_email=line.counterparty_email,
        remittance=line.remittance,
        info=line.info,
        result=line.result,
        note=line.note,
        account=line.account,
        account_label=labels.get(line.account) if line.account else None,
        tax_rate=line.tax_rate,
        transfer=transfer,
        created_at=line.created_at,
        done_at=line.done_at,
        payments=payments,
        suggestion=suggestion,
    )


async def _names(session) -> dict[uuid.UUID, str]:
    rows = await session.execute(select(BankAccount.id, BankAccount.name))
    return dict(rows.all())


@router.get("/lines", response_model=LineList, dependencies=READ)
async def list_lines(
    request: Request,
    session: core_api.Session,
    status_: Annotated[Literal["open", "done"], Query(alias="status")] = "open",
    account_id: uuid.UUID | None = None,
    direction: Literal["in", "out"] | None = None,
    unassigned: bool = False,
    q: str = "",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> LineList:
    """Offene Buchungen mit Vorschlägen bzw. erledigte, neueste zuerst. Zahlungen, die in den
    Rechnungen entfernt wurden, öffnen ihre Buchung dabei wieder. `direction`: nur Eingänge
    bzw. Ausgänge; `unassigned`: ohne Beleg erledigt, aber ohne Konto (seit 0.4)."""
    if await service.sync_removed(session):
        await _commit(session)
    stmt = select(BankLine).where(BankLine.status == status_)
    if account_id is not None:
        stmt = stmt.where(BankLine.account_id == account_id)
    if direction == "in":
        stmt = stmt.where(BankLine.amount > 0)
    elif direction == "out":
        stmt = stmt.where(BankLine.amount < 0)
    if unassigned:
        stmt = stmt.where(BankLine.result == "other", BankLine.account.is_(None))
    if q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            BankLine.counterparty_name.ilike(like)
            | BankLine.remittance.ilike(like)
            | BankLine.note.ilike(like)
        )
    total = await session.scalar(select(func.count()).select_from(stmt.subquery()))
    stmt = stmt.order_by(BankLine.booking_date.desc(), BankLine.created_at.desc(), BankLine.id)
    lines = list(await session.scalars(stmt.limit(limit).offset(offset)))
    names = await _names(session)
    ctx = (
        await service.load_context(session, request.app.state.settings)
        if status_ == "open"
        else None
    )
    labels = await links.account_labels(session, {x.account for x in lines if x.account})
    return LineList(
        items=[await _line_out(session, line, names, ctx, labels) for line in lines],
        total=total or 0,
    )


@router.get("/dashboard", response_model=DashboardLines, dependencies=READ)
async def dashboard(
    session: core_api.Session,
    limit: Annotated[int, Query(ge=1, le=20)] = 5,
    only_open: bool = False,
    stale_days: Annotated[int, Query(ge=1, le=365)] = 7,
) -> DashboardLines:
    """Widget „Bankbuchungen“ (seit 0.6): die letzten Buchungen der Firma, neueste zuerst
    (private sind nie dabei, von ihnen gibt es nur die Prüfsumme), Zahl der offenen und der
    nicht kontierten Buchungen und Konten, deren letzter Auszug älter als `stale_days` Tage ist.
    Kontostände gibt es bewusst nicht: Auf den Konten liegen auch private Buchungen."""
    if await service.sync_removed(session):
        await _commit(session)
    open_count = await session.scalar(
        select(func.count()).select_from(BankLine).where(BankLine.status == "open")
    )
    unassigned = None
    if await links.konten(session) is not None:
        unassigned = await session.scalar(
            select(func.count())
            .select_from(BankLine)
            .where(
                BankLine.status == "done", BankLine.result == "other", BankLine.account.is_(None)
            )
        )
    stmt = select(BankLine).where(BankLine.status.in_(("open",) if only_open else ("open", "done")))
    stmt = stmt.order_by(BankLine.booking_date.desc(), BankLine.created_at.desc(), BankLine.id)
    lines = list(await session.scalars(stmt.limit(limit)))
    names = await _names(session)
    labels = await links.account_labels(session, {x.account for x in lines if x.account})
    today = service.now().astimezone().date()
    stale = []
    accounts = await session.scalars(
        select(BankAccount).where(BankAccount.archived_at.is_(None)).order_by(BankAccount.name)
    )
    for a in accounts:
        last = a.last_import_at.astimezone().date() if a.last_import_at else None
        if last is None or last < today - timedelta(days=stale_days):
            stale.append(
                StaleAccount(
                    id=a.id,
                    name=a.name,
                    last_import_at=a.last_import_at,
                    days=(today - last).days if last else None,
                )
            )
    return DashboardLines(
        open_count=open_count or 0,
        unassigned_count=unassigned,
        stale=stale,
        items=[await _line_out(session, line, names, None, labels) for line in lines],
    )


@router.get("/lines/{line_id}", response_model=LineOut, dependencies=READ)
async def get_line(request: Request, line_id: uuid.UUID, session: core_api.Session) -> LineOut:
    line = await session.get(BankLine, line_id)
    if line is None or line.status == "private":
        raise _not_found("Buchung nicht gefunden")
    ctx = await service.load_context(session, request.app.state.settings)
    return await _line_out(session, line, await _names(session), ctx)


async def _after(request: Request, session, line_id: uuid.UUID) -> LineOut:
    return await get_line(request, line_id, session)


@router.post("/lines/{line_id}/invoices", response_model=LineOut, dependencies=IMPORT)
async def assign_invoices(
    request: Request,
    line_id: uuid.UUID,
    data: AssignIn,
    session: core_api.Session,
    auth: core_api.Auth,
) -> LineOut:
    """Auf Rechnungen verteilen (je Rechnung eine Zahlung, Rest auf Wunsch ausbuchen)."""
    allocations = [(a.invoice_id, a.amount, a.write_off_rest) for a in data.allocations]
    line = await session.get(BankLine, line_id)
    # IBAN beim Kunden speichern ändert den Kundenstamm: nur mit parties.write (seit 0.2)
    learn = data.learn and core_api.has_permission(auth, "parties.write")
    await _run(session, service.assign_invoices(session, line, allocations, learn, auth.user_id))
    return await _after(request, session, line_id)


@router.post("/lines/{line_id}/purchases", response_model=LineOut, dependencies=IMPORT)
async def assign_purchases(
    request: Request,
    line_id: uuid.UUID,
    data: PurchasesIn,
    session: core_api.Session,
    auth: core_api.Auth,
) -> LineOut:
    """Auf Belege der Eingangsrechnungen verteilen (seit 0.4): Ausgang bezahlt Rechnungen,
    Eingang erstattet Gutschriften; Rest auf Wunsch als Skonto."""
    allocations = [(a.invoice_id, a.amount, a.skonto_rest) for a in data.allocations]
    line = await session.get(BankLine, line_id)
    learn = data.learn and core_api.has_permission(auth, "parties.write")
    await _run(session, service.assign_purchases(session, line, allocations, learn, auth.user_id))
    return await _after(request, session, line_id)


@router.post("/lines/{line_id}/match", response_model=LineOut, dependencies=IMPORT)
async def match_payments(
    request: Request,
    line_id: uuid.UUID,
    data: MatchIn,
    session: core_api.Session,
    auth: core_api.Auth,
) -> LineOut:
    """Schon erfasste Zahlungen zuordnen (Rechnungen oder seit 0.4 Eingangsrechnungen)."""
    line = await session.get(BankLine, line_id)
    await _run(
        session,
        service.match_payments(session, line, data.payment_ids, auth.user_id, data.module),
    )
    return await _after(request, session, line_id)


async def _account_errors(session, account, tax_rate, *, note=None, need: bool) -> list:
    """Konto und Steuersatz prüfen; `need`: Konto ist Pflicht, wenn das Modul Buchhaltung aktiv ist
    (sonst die Notiz)."""
    errors = []
    active = await links.konten(session) is not None
    if account:
        if error := await links.check_account(session, account):
            errors.append((("body", "account"), error))
    elif need and active:
        errors.append((("body", "account"), "Bitte ein Konto wählen"))
    elif need and not note:
        errors.append((("body", "note"), "Bitte eine Notiz angeben"))
    if tax_rate is not None and not account:
        errors.append((("body", "tax_rate"), "Ein Steuersatz gehört zu einem Konto"))
    return errors


@router.post("/lines/{line_id}/other", response_model=LineOut, dependencies=IMPORT)
async def mark_other(
    request: Request,
    line_id: uuid.UUID,
    data: OtherIn,
    session: core_api.Session,
    auth: core_api.Auth,
) -> LineOut:
    """Geschäftlich ohne Beleg erledigen: mit dem Modul Buchhaltung auf ein Konto (seit 0.4, mit
    Steuersatz), sonst mit Notiz."""
    line = await session.get(BankLine, line_id)
    core_api.raise_errors(
        await _account_errors(session, data.account, data.tax_rate, note=data.note, need=True)
    )
    await _run(
        session,
        service.mark_other(
            session,
            line,
            data.note,
            auth.user_id,
            account=data.account,
            tax_rate=data.tax_rate,
            rule=data.rule,
        ),
    )
    return await _after(request, session, line_id)


@router.post("/lines/{line_id}/transfer", response_model=LineOut, dependencies=IMPORT)
async def transfer(
    request: Request,
    line_id: uuid.UUID,
    data: TransferIn,
    session: core_api.Session,
    auth: core_api.Auth,
) -> LineOut:
    """Umbuchung zwischen eigenen Konten: beide Buchungen zusammen erledigen (seit 0.4)."""
    line = await session.get(BankLine, line_id)
    other = await session.get(BankLine, data.line_id)
    await _run(session, service.transfer(session, line, other, auth.user_id))
    return await _after(request, session, line_id)


@router.post("/lines/{line_id}/private", status_code=204, dependencies=IMPORT)
async def make_private(
    line_id: uuid.UUID, data: PrivateIn, session: core_api.Session, auth: core_api.Auth
) -> None:
    """Als privat markieren: Inhalt wird gelöscht, nur die Prüfsumme bleibt."""
    line = await session.get(BankLine, line_id)
    await _run(session, service.make_private(session, line, data.rule, auth.user_id))


@router.post("/lines/{line_id}/undo", response_model=LineOut, dependencies=IMPORT)
async def undo(
    request: Request, line_id: uuid.UUID, session: core_api.Session, auth: core_api.Auth
) -> LineOut:
    """Zuordnung rückgängig: angelegte Zahlungen entfernen, zugeordnete lösen."""
    line = await session.get(BankLine, line_id)
    await _run(session, service.undo(session, line, auth.user_id))
    return await _after(request, session, line_id)


@router.get("/invoices", response_model=list[InvoiceCandidate], dependencies=READ)
async def search_invoices(
    request: Request,
    session: core_api.Session,
    q: str = "",
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> list[InvoiceCandidate]:
    """Offene Rechnungen für die Auswahl von Hand (Nummer oder Kunde)."""
    ctx = await service.load_context(session, request.app.state.settings)
    needle = q.strip().lower()
    out: list[InvoiceCandidate] = []
    for inv in ctx.invoices:
        open_ = service.open_amount(inv)
        if open_ <= 0:
            continue
        name = await service.party_name(session, ctx, inv.party_id)
        if needle and needle not in (inv.number or "").lower() and needle not in name.lower():
            continue
        out.append(
            InvoiceCandidate(
                id=inv.id,
                number=inv.number,
                kind=inv.kind,
                party_id=inv.party_id,
                party_name=name,
                invoice_date=inv.invoice_date,
                due_date=inv.due_date,
                amount_due=inv.amount_due,
                open=open_,
                why="search",
                skonto_amount=inv.skonto_amount,
                skonto_until=inv.skonto_until,
            )
        )
        if len(out) >= limit:
            break
    return out


@router.get("/purchases", response_model=list[PurchaseCandidate], dependencies=READ)
async def search_purchases(
    request: Request,
    session: core_api.Session,
    q: str = "",
    kind: Literal["invoice", "credit_note"] = "invoice",
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> list[PurchaseCandidate]:
    """Offene Belege der Eingangsrechnungen für die Auswahl von Hand (Belegnummer,
    Rechnungsnummer des Lieferanten oder Lieferant; seit 0.4). Leer ohne das Modul."""
    ctx = await service.load_context(session, request.app.state.settings)
    needle = q.strip().lower()
    out: list[PurchaseCandidate] = []
    for inv in ctx.purchases:
        if inv.kind != kind or inv.open_amount <= 0:
            continue
        supplier = (
            await service.party_name(session, ctx, inv.party_id)
            if inv.party_id
            else inv.supplier_name or "–"
        )
        texts = (inv.number or "", inv.supplier_number or "", supplier)
        if needle and not any(needle in t.lower() for t in texts):
            continue
        out.append(service.purchase_candidate(inv, supplier, "search"))
        if len(out) >= limit:
            break
    return out


@router.get("/ledger-accounts", response_model=list[AccountHit], dependencies=READ)
async def search_ledger_accounts(session: core_api.Session, q: str = "") -> list[AccountHit]:
    """Konten aus dem Modul Buchhaltung für Buchungen ohne Beleg und Regeln (seit 0.4)."""
    kt = await links.konten(session)
    if kt is None:
        return []
    return [
        AccountHit(number=a.number, label=a.label, group=a.group)
        for a in await kt.search_accounts(session, q, limit=30)
    ]


# ---------- Regeln ----------


async def _rule_out(session, r: BankRule, labels: dict[str, str] | None = None) -> RuleOut:
    name = None
    if r.party_id is not None:
        info = await core_api.get_party(session, r.party_id)
        name = info.display_name if info else None
    if labels is None:
        labels = await links.account_labels(session, {r.account} if r.account else set())
    return RuleOut(
        id=r.id,
        kind=r.kind,
        pattern=format_iban(r.pattern) if r.kind == "iban" else r.pattern,
        classification=r.classification,
        party_id=r.party_id,
        party_name=name,
        account=r.account,
        account_label=labels.get(r.account) if r.account else None,
        tax_rate=r.tax_rate,
        note=r.note,
        created_at=r.created_at,
    )


@router.get("/rules", response_model=list[RuleOut], dependencies=READ)
async def list_rules(session: core_api.Session) -> list[RuleOut]:
    rules = list(await session.scalars(select(BankRule).order_by(BankRule.kind, BankRule.pattern)))
    labels = await links.account_labels(session, {r.account for r in rules if r.account})
    return [await _rule_out(session, r, labels) for r in rules]


@router.post("/rules", response_model=RuleOut, status_code=201, dependencies=MANAGE)
async def create_rule(data: RuleIn, session: core_api.Session, auth: core_api.Auth) -> RuleOut:
    pattern = data.pattern
    errors = []
    if data.kind == "iban":
        pattern = normalize_iban(pattern)
        if not iban_valid(pattern):
            errors.append((("body", "pattern"), "IBAN ist ungültig (Prüfziffer)"))
    elif data.kind == "email":
        pattern = pattern.lower()
        if not EMAIL.fullmatch(pattern):
            errors.append((("body", "pattern"), "E-Mail-Adresse ist ungültig"))
    if data.party_id is not None and data.kind == "iban":
        errors.append(
            (
                ("body", "party_id"),
                "Konto eines Kunden bitte als Bankverbindung in der Kundenakte eintragen",
            )
        )
    elif data.party_id is not None:
        if data.classification != "business":
            errors.append((("body", "party_id"), "Nur geschäftliche Regeln haben einen Kunden"))
        elif await core_api.get_party(session, data.party_id) is None:
            errors.append((("body", "party_id"), "Kunde nicht gefunden"))
    if data.account and data.classification != "business":
        errors.append((("body", "account"), "Nur geschäftliche Regeln haben ein Konto"))
    else:
        errors += await _account_errors(session, data.account, data.tax_rate, need=False)
    core_api.raise_errors(errors)
    rule = BankRule(
        kind=data.kind,
        pattern=pattern,
        classification=data.classification,
        party_id=data.party_id,
        account=data.account,
        tax_rate=data.tax_rate.quantize(service.CENT) if data.tax_rate is not None else None,
        note=data.note,
        created_by=auth.user_id,
    )
    session.add(rule)
    await _commit(session)
    return await _rule_out(session, rule)


@router.post("/rules/migrate", response_model=RulesMigrated, dependencies=MANAGE)
async def migrate_rules(session: core_api.Session, auth: core_api.Auth) -> RulesMigrated:
    """IBAN-Regeln mit Kunde als Bankverbindung in den Kundenstamm übernehmen (einmalig, per
    Knopf; wiederholbar für Regeln, die nicht übernommen werden konnten)."""
    if not core_api.has_permission(auth, "parties.write"):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Zum Übernehmen fehlt das Recht, Kunden zu bearbeiten"
        )
    moved, failed = await service.migrate_rules(session)
    await _commit(session)
    return RulesMigrated(moved=moved, failed=failed)


@router.delete("/rules/{rule_id}", status_code=204, dependencies=MANAGE)
async def delete_rule(rule_id: uuid.UUID, session: core_api.Session) -> None:
    rule = await session.get(BankRule, rule_id)
    if rule is None:
        raise _not_found("Regel nicht gefunden")
    await session.delete(rule)
    await _commit(session)
