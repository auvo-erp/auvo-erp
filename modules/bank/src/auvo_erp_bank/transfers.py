"""Überweisen über FinTS mit Datenbank (seit 0.88): Aufträge aus den Eingangsrechnungen, einzeln
oder mehrere in einem Sammelauftrag (seit 0.95, je Überweisung eine Zeile in `bank_transfers`).

Reihenfolge gegen doppeltes Überweisen: Bevor eine Nachricht hinausgeht, die Geld bewegen kann,
steht der Auftrag als `sending` in der Datenbank und der Vermerk der Eingangsrechnungen als
`pending`. Ein eindeutiger Index lässt je Vermerk nur einen solchen Auftrag zu. Bricht danach
etwas ab, bleibt er so stehen und gilt ohne laufende Sitzung als unklar.
"""

import asyncio
import hashlib
import uuid
from datetime import UTC, datetime
from decimal import Decimal

from auvo_erp import core_api
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from . import fints, links
from .fints_client import SESSIONS, Busy, FintsError, Session
from .fints_transfer import Batch, Done, Payee, Progress, Unclear, flow
from .models import BankAccount, BankTransfer
from .schemas import (
    BatchItem,
    BatchStart,
    BatchView,
    FintsOption,
    PayeeCheck,
    TransferAccountOut,
    TransferOrderOut,
    TransferStart,
    TransferStep,
    TransferView,
)
from .service import Conflict, Invalid
from .settings import BankEinstellungen

NO_MODULE = "Das Modul Eingangsrechnungen ist nicht aktiv"


async def _purchases(session: AsyncSession):
    module = await links.purchases(session)
    if module is None:
        raise LookupError(NO_MODULE)
    return module


def _limit_problem(conf: BankEinstellungen, amount: Decimal) -> str | None:
    limit = conf.fints_transfer_limit
    if limit == 0:
        return "Überweisen über FinTS ist abgeschaltet (System → Module → Bank)"
    if amount > limit:
        return (
            f"Der Betrag liegt über dem Höchstbetrag von {core_api.format_money(limit)} € "
            "(System → Module → Bank)"
        )
    return None


async def _last(session: AsyncSession, transfer_id: uuid.UUID, lock: bool = False):
    query = (
        select(BankTransfer)
        .where(BankTransfer.transfer_id == transfer_id)
        .order_by(BankTransfer.created_at.desc())
        .limit(1)
        .execution_options(populate_existing=True)
    )
    return await session.scalar(query.with_for_update() if lock else query)


async def _own(session: AsyncSession, running: Session) -> list[BankTransfer]:
    """Aufträge der Sitzung, gesperrt, in der Reihenfolge der Überweisungen."""
    rows = {
        r.id: r
        for r in await session.scalars(
            select(BankTransfer)
            .where(BankTransfer.id.in_(running.order_ids))
            .order_by(BankTransfer.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    }
    return [rows[i] for i in running.order_ids]


async def _order_out(session: AsyncSession, row: BankTransfer | None) -> TransferOrderOut | None:
    if row is None:
        return None
    account = await session.get(BankAccount, row.account_id)
    names = await core_api.user_names(session, [row.created_by] if row.created_by else [])
    status = row.status
    # abgelaufen oder Dienst neu gestartet: niemand wartet mehr auf die Antwort
    if status == "sending" and not SESSIONS.transfer_open(row.transfer_id):
        status = "unclear"
    return TransferOrderOut(
        id=row.id,
        status=status,
        recipient=row.recipient,
        amount=row.amount,
        account_name=account.name if account else "",
        payee=PayeeCheck(result=row.payee_result, name=row.payee_name)
        if row.payee_result
        else None,
        message=row.message,
        created_at=row.created_at,
        created_by=names.get(row.created_by) if row.created_by else None,
        resolved=row.resolved_by is not None,
        transfer_id=row.transfer_id,
    )


async def _orders_out(session: AsyncSession, rows: list[BankTransfer]) -> list[TransferOrderOut]:
    return [await _order_out(session, row) for row in rows]


async def _accounts(session: AsyncSession) -> list[TransferAccountOut]:
    accounts = await session.scalars(
        select(BankAccount)
        .where(BankAccount.fints_url.is_not(None), BankAccount.archived_at.is_(None))
        .order_by(BankAccount.name)
    )
    return [TransferAccountOut(id=a.id, name=a.name, iban=a.iban or "") for a in accounts]


async def view(session: AsyncSession, settings, transfer_id: uuid.UUID) -> TransferView:
    purchases = await _purchases(session)
    info = await purchases.transfer_info(session, transfer_id)
    if info is None:
        raise LookupError("Überweisung nicht gefunden")
    conf = await core_api.module_settings(session, settings, BankEinstellungen)
    problem = None
    if info.state is None:
        try:
            await purchases.transfer_order(session, transfer_id)
        except purchases.TransferError as exc:
            problem = str(exc)
        problem = problem or _limit_problem(conf, info.amount)
    return TransferView(
        ready=fints.product_id_of(conf) is not None,
        accounts=await _accounts(session),
        limit=conf.fints_transfer_limit,
        recipient=info.recipient,
        iban=info.iban,
        amount=info.amount,
        reference=info.reference,
        problem=problem,
        order=await _order_out(session, await _last(session, transfer_id)),
    )


async def start(
    session: AsyncSession,
    settings,
    transfer_id: uuid.UUID,
    data: TransferStart,
    *,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
    version: str,
) -> TransferStep:
    return await _start(
        session,
        settings,
        [transfer_id],
        data,
        batch_id=None,
        user_id=user_id,
        tenant_id=tenant_id,
        version=version,
    )


async def batch_view(session: AsyncSession, settings, batch_id: uuid.UUID) -> BatchView:
    """Sammelauftrag mit Hindernissen und letztem Versuch je Überweisung."""
    purchases = await _purchases(session)
    infos = await purchases.transfer_batch(session, batch_id)
    if not infos:
        raise LookupError("Sammelauftrag nicht gefunden")
    conf = await core_api.module_settings(session, settings, BankEinstellungen)
    items = []
    for info in infos:
        problem = None
        if info.state is None:
            try:
                await purchases.transfer_order(session, info.id)
            except purchases.TransferError as exc:
                problem = str(exc)
            problem = problem or _limit_problem(conf, info.amount)
        items.append(
            BatchItem(
                id=info.id,
                recipient=info.recipient,
                iban=info.iban,
                amount=info.amount,
                reference=info.reference,
                problem=problem,
                order=await _order_out(session, await _last(session, info.id)),
            )
        )
    return BatchView(
        ready=fints.product_id_of(conf) is not None,
        accounts=await _accounts(session),
        limit=conf.fints_batch_limit,
        items=items,
    )


async def start_batch(
    session: AsyncSession,
    settings,
    batch_id: uuid.UUID,
    data: BatchStart,
    *,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
    version: str,
) -> TransferStep:
    """Überweisungen eines Sammelauftrags mit einer Freigabe senden (seit 0.95)."""
    purchases = await _purchases(session)
    known = [t.id for t in await purchases.transfer_batch(session, batch_id)]
    if not known:
        raise LookupError("Sammelauftrag nicht gefunden")
    wanted = set(data.transfer_ids)
    if len(wanted) < 2:
        raise Invalid("Ein Sammelauftrag braucht mindestens zwei Überweisungen")
    if not wanted <= set(known):
        raise Conflict("Der Sammelauftrag hat sich geändert, bitte neu laden")
    return await _start(
        session,
        settings,
        [i for i in known if i in wanted],
        data,
        batch_id=batch_id,
        user_id=user_id,
        tenant_id=tenant_id,
        version=version,
    )


async def _start(
    session: AsyncSession,
    settings,
    transfer_ids: list[uuid.UUID],
    data: TransferStart,
    *,
    batch_id: uuid.UUID | None,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
    version: str,
) -> TransferStep:
    purchases = await _purchases(session)
    if any(SESSIONS.transfer_open(i) for i in transfer_ids):
        raise Conflict("Diese Überweisung wird gerade gesendet")
    try:
        orders = await purchases.transfer_orders(session, transfer_ids)
    except purchases.TransferError as exc:
        raise Conflict(str(exc)) from exc
    conf = await core_api.module_settings(session, settings, BankEinstellungen)
    for order in orders:
        if problem := _limit_problem(conf, order.amount):
            raise Invalid(f"{order.recipient}: {problem}" if batch_id else problem)
    batch = None
    if batch_id is not None:
        batch = Batch(
            {o.id.hex: o.recipient for o in orders}, sum((o.amount for o in orders), Decimal(0))
        )
        if conf.fints_batch_limit == 0:
            raise Invalid("Sammelaufträge über FinTS sind abgeschaltet (System → Module → Bank)")
        if batch.total > conf.fints_batch_limit:
            raise Invalid(
                f"Die Summe {core_api.format_money(batch.total)} € liegt über dem Höchstbetrag je "
                f"Sammelauftrag von {core_api.format_money(conf.fints_batch_limit)} € "
                "(System → Module → Bank)"
            )
    account = await session.get(BankAccount, data.account_id)
    if account is None or account.fints_url is None or account.archived_at is not None:
        raise LookupError("Für dieses Konto ist kein FinTS-Zugang eingerichtet")
    if any(order.iban == account.iban for order in orders):
        raise Invalid("Empfänger und eigenes Konto sind gleich")
    product_id = fints.product_id_of(conf)
    if product_id is None:
        raise Invalid("Die FinTS-Registrierungsnummer (25 Stellen) fehlt: System → Module → Bank")
    try:
        xml = await purchases.transfers_xml(session, transfer_ids, debtor_iban=account.iban or "")
    except purchases.TransferError as exc:
        raise Invalid(str(exc)) from exc
    now = datetime.now(UTC)
    rows = [
        BankTransfer(
            id=uuid.uuid4(),
            account_id=account.id,
            transfer_id=order.id,
            batch_id=batch_id,
            status="check",
            recipient=order.recipient,
            iban=order.iban,
            amount=order.amount,
            reference=order.reference,
            created_by=user_id,
            created_at=now,
        )
        for order in orders
    ]
    progress = Progress()

    def build(name: str, bic: str) -> bytes:
        content = xml(name, bic)
        progress.order_hash = hashlib.sha256(content).hexdigest()
        return content

    client = fints.open_client(settings, account, data.pin, product_id, version)
    running = Session(
        client,
        flow(client, account.iban or "", build, progress, batch),
        user_id=user_id,
        tenant_id=tenant_id,
        account_id=account.id,
        transfer_ids=transfer_ids,
        progress=progress,
    )
    running.order_ids = [row.id for row in rows]
    try:
        SESSIONS.add(running)
    except FintsError as exc:
        raise Conflict(str(exc)) from exc
    try:
        session.add_all(rows)
        await session.commit()
    except BaseException:
        SESSIONS.remove(running)
        raise
    return await _step(session, settings, running, None)


async def proceed(
    session: AsyncSession,
    settings,
    token: str,
    answer: SecretStr,
    *,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
) -> TransferStep:
    running = SESSIONS.get(token, user_id, tenant_id)
    if running is None or not running.transfer_ids:
        raise LookupError("Die Sitzung mit der Bank ist abgelaufen")
    if running.lock.locked():
        raise Conflict("Die Bank wird gerade gefragt, bitte kurz warten")
    return await _step(session, settings, running, answer.get_secret_value())


async def _step(
    session: AsyncSession, settings, running: Session, answer: str | None
) -> TransferStep:
    keep = False
    progress: Progress = running.progress
    try:
        while True:
            try:
                outcome = await asyncio.to_thread(running.step, answer)
            except Busy as exc:
                keep = True
                raise Conflict(str(exc)) from exc
            except FintsError as exc:
                status = "unclear" if isinstance(exc, Unclear) or progress.risk else "rejected"
                orders = await _finish(session, settings, running, status, str(exc))
                return TransferStep(order=orders[0], orders=orders)
            if isinstance(outcome, Done):
                orders = await _finish(session, settings, running, "accepted", outcome.text)
                return TransferStep(order=orders[0], orders=orders)
            if outcome.kind != "ready":
                break
            await _mark_sending(session, running)
            answer = ""
        rows = await _save(session, settings, running, "sending" if progress.risk else "check")
        await session.commit()
        keep = True
        payee: Payee | None = outcome.payee
        orders = await _orders_out(session, rows)
        return TransferStep(
            session=running.token,
            ask=outcome.kind,
            text=outcome.text,
            options=[FintsOption(id=o.id, label=o.label) for o in outcome.options],
            image=outcome.image,
            waiting=outcome.waiting,
            payee=PayeeCheck(result=payee.result, name=payee.name) if payee else None,
            order=orders[0],
            orders=orders,
        )
    finally:
        if not keep:
            SESSIONS.remove(running)


async def _mark_sending(session: AsyncSession, running: Session) -> None:
    """Vor dem Senden: noch einmal alles prüfen und festhalten, dass Geld fließen kann."""
    if all(row.status == "sending" for row in await _own(session, running)):
        return  # schon festgehalten: Die Bank hat den Auftrag nach der Prüfung zurückgestellt
    purchases = await _purchases(session)
    try:
        await purchases.transfer_orders(session, list(running.transfer_ids))
    except purchases.TransferError as exc:
        raise Conflict(str(exc)) from exc
    for row in await _own(session, running):
        row.status = "sending"
        await purchases.set_transfer_state(session, row.transfer_id, "pending")
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise Conflict("Diese Überweisung wurde schon gesendet") from exc


async def _save(
    session: AsyncSession, settings, running: Session, status: str
) -> list[BankTransfer]:
    """Stand an den Aufträgen und Vermerken; Bankparameter für das nächste Mal am Konto."""
    progress: Progress = running.progress
    rows = await _own(session, running)
    purchases = await links.purchases(session)
    state = {"accepted": "accepted", "sending": "pending", "unclear": "pending"}.get(status)
    for row in rows:
        row.status = status
        row.order_hash = progress.order_hash
        row.codes = " ".join(dict.fromkeys(progress.codes)) or None
        payee = progress.payees.get(row.transfer_id.hex) if row.batch_id else progress.payee
        if payee is not None:
            row.payee_result, row.payee_name = payee.result, payee.name
        if purchases is not None:
            await purchases.set_transfer_state(session, row.transfer_id, state)
    if settings is not None:
        account = await session.get(BankAccount, running.account_id)
        fints.save_state(settings, account, running)
    return rows


TEXTS = {
    "accepted": "von der Bank angenommen",
    "rejected": "nicht ausgeführt",
    "unclear": "unklar, bitte im Konto prüfen",
}


async def _finish(
    session: AsyncSession, settings, running: Session, status: str, text: str
) -> list[TransferOrderOut]:
    rows = await _save(session, settings, running, status)
    for row in rows:
        row.message = text[:2000]
        row.finished_at = datetime.now(UTC)
        _record(session, row, TEXTS[status])
    await session.commit()
    # die Sitzung ist zu Ende: „läuft noch“ gilt nicht mehr
    return await _orders_out(session, rows)


def _record(session: AsyncSession, row: BankTransfer, text: str) -> None:
    core_api.record_event(
        session,
        action=f"bank.transfer.{row.status}",
        summary=("Sammelauftrag, " if row.batch_id else "")
        + f"Überweisung über FinTS an {row.recipient}, "
        f"{core_api.format_money(row.amount)} €: {text}",
        entity_type="bank.transfer",
        entity_id=row.id,
    )


async def cancel(
    session: AsyncSession, token: str, *, user_id: uuid.UUID, tenant_id: uuid.UUID
) -> TransferOrderOut | None:
    running = SESSIONS.get(token, user_id, tenant_id)
    if running is None or not running.transfer_ids:
        return None
    if running.lock.locked():
        raise Conflict("Die Bank wird gerade gefragt, bitte kurz warten")
    try:
        if running.progress.risk:
            status, text = (
                "unclear",
                "Abgebrochen, während der Auftrag zur Freigabe bei der Bank lag",
            )
        else:
            status, text = "rejected", "Abgebrochen, nicht überwiesen"
        return (await _finish(session, None, running, status, text))[0]
    finally:
        SESSIONS.remove(running)


async def resolve(
    session: AsyncSession, transfer_id: uuid.UUID, executed: bool, *, user_id: uuid.UUID
) -> TransferOrderOut:
    """Unklaren Auftrag von Hand klären."""
    purchases = await _purchases(session)
    row = await _last(session, transfer_id, lock=True)
    if row is None:
        raise LookupError("Überweisung nicht gefunden")
    if not _is_unclear(row):
        raise Conflict("Diese Überweisung ist nicht unklar")
    await _settle(session, purchases, row, executed, user_id)
    await session.commit()
    return await _order_out(session, row)


async def resolve_batch(
    session: AsyncSession, settings, batch_id: uuid.UUID, executed: bool, *, user_id: uuid.UUID
) -> BatchView:
    """Alle unklaren Überweisungen eines Sammelauftrags auf einmal klären (seit 0.95)."""
    purchases = await _purchases(session)
    rows = [
        row
        for info in await purchases.transfer_batch(session, batch_id)
        if (row := await _last(session, info.id, lock=True)) is not None and _is_unclear(row)
    ]
    if not rows:
        raise Conflict("In diesem Sammelauftrag ist nichts unklar")
    for row in rows:
        await _settle(session, purchases, row, executed, user_id)
    await session.commit()
    return await batch_view(session, settings, batch_id)


def _is_unclear(row: BankTransfer) -> bool:
    return row.status in ("sending", "unclear") and not SESSIONS.transfer_open(row.transfer_id)


async def _settle(
    session: AsyncSession, purchases, row: BankTransfer, executed: bool, user_id: uuid.UUID
) -> None:
    row.status = "accepted" if executed else "rejected"
    row.resolved_by = user_id
    row.finished_at = datetime.now(UTC)
    await purchases.set_transfer_state(session, row.transfer_id, "accepted" if executed else None)
    _record(session, row, "von Hand geklärt, " + ("ausgeführt" if executed else "nicht ausgeführt"))
