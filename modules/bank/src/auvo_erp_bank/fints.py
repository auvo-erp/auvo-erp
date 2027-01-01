"""FinTS-Abruf mit Datenbank (seit 0.63): Zugang je Bankkonto, Ablauf mit Rückfragen, Einlesen.

Nur von Hand: Die PIN gibt der Benutzer bei jedem Abruf ein (siehe `fints_client`).
"""

import asyncio
import base64
import json
import re
import uuid
from datetime import date, timedelta

from auvo_erp import core_api
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from . import camt, fints_client, service
from .fints_client import SESSIONS, Access, Ask, FintsError, Session
from .models import BankAccount, BankLine
from .schemas import (
    FintsAccessIn,
    FintsAccount,
    FintsOption,
    FintsStatus,
    FintsStep,
    ImportOut,
)
from .service import Conflict, Invalid
from .settings import BankEinstellungen

PURPOSE = "bank-fints"  # eigener Schlüssel aus AUVO_SECRET_KEY
OVERLAP = timedelta(days=5)  # Nachbuchungen; Bekanntes erkennt die Prüfsumme
FIRST = timedelta(days=60)  # erster Abruf ohne früheren Auszug
MAX_DAYS = 730
PRODUCT_ID = re.compile(r"[0-9A-Za-z]{25}")


def product_id_of(conf: BankEinstellungen) -> str | None:
    value = conf.fints_product_id.get_secret_value() if conf.fints_product_id else ""
    value = "".join(value.split())
    return value if PRODUCT_ID.fullmatch(value) else None


def default_since(account: BankAccount) -> date:
    """Ab dem Stand des letzten Auszugs mit Überlappung."""
    today = date.today()
    last = account.balance_date or (
        account.last_import_at.astimezone().date() if account.last_import_at else None
    )
    return min(last, today) - OVERLAP if last else today - FIRST


async def status(session: AsyncSession, settings) -> FintsStatus:
    conf = await core_api.module_settings(session, settings, BankEinstellungen)
    accounts = await session.scalars(
        select(BankAccount)
        .where(BankAccount.fints_url.is_not(None), BankAccount.archived_at.is_(None))
        .order_by(BankAccount.name)
    )
    return FintsStatus(
        ready=product_id_of(conf) is not None,
        accounts=[FintsAccount(id=a.id, name=a.name, since=default_since(a)) for a in accounts],
    )


def set_access(session: AsyncSession, settings, account: BankAccount, data: FintsAccessIn) -> None:
    """Zugang speichern; ohne neue Benutzerkennung bleiben beide Kennungen."""
    if account.kind != "bank":
        raise Invalid("FinTS gibt es nur für Bankkonten")
    try:
        account.fints_url = fints_client.check_url(data.url)
    except ValueError as exc:
        core_api.raise_errors([(("body", "url"), str(exc))])
    if data.user:
        access = {"user": data.user, "customer": data.customer}
        account.fints_access = core_api.encrypt_text(settings, PURPOSE, json.dumps(access))
    elif account.fints_access is None:
        core_api.raise_errors([(("body", "user"), "Benutzerkennung fehlt")])
    account.fints_blz = data.blz
    account.fints_state = None
    # die Kennungen stehen nicht im Audit-Log, dass sie gesetzt wurden schon
    core_api.record_event(
        session,
        action="bank.fints_access",
        summary=f"FinTS-Zugang für „{account.name}“ gespeichert",
        entity_type="bank.account",
        entity_id=account.id,
    )


def clear_access(account: BankAccount) -> None:
    account.fints_url = account.fints_blz = None
    account.fints_access = account.fints_state = None


async def start(
    session: AsyncSession,
    settings,
    account_id: uuid.UUID,
    pin: SecretStr,
    since: date | None,
    *,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
    version: str,
) -> FintsStep:
    account = await session.get(BankAccount, account_id)
    if account is None or account.fints_url is None:
        raise LookupError("Für dieses Konto ist kein FinTS-Zugang eingerichtet")
    if account.archived_at is not None:
        raise Invalid(f"Konto „{account.name}“ ist archiviert")
    today = date.today()
    begin = since or default_since(account)
    if begin > today or begin < today - timedelta(days=MAX_DAYS):
        core_api.raise_errors([(("body", "since"), "Datum in den letzten zwei Jahren angeben")])
    conf = await core_api.module_settings(session, settings, BankEinstellungen)
    product_id = product_id_of(conf)
    if product_id is None:
        raise Invalid("Die FinTS-Registrierungsnummer (25 Stellen) fehlt: System → Module → Bank")
    client = open_client(settings, account, pin, product_id, version)
    running = Session(
        client,
        fints_client.flow(client, account.iban or "", begin, today),
        user_id=user_id,
        tenant_id=tenant_id,
        account_id=account.id,
    )
    try:
        SESSIONS.add(running)
    except FintsError as exc:
        raise Invalid(str(exc)) from exc
    return await _step(session, settings, account, running, None, user_id)


def open_client(settings, account: BankAccount, pin: SecretStr, product_id: str, version: str):
    """Client der Bibliothek mit dem gespeicherten Zugang des Kontos."""
    stored = json.loads(core_api.decrypt_text(settings, PURPOSE, account.fints_access or ""))
    state = (
        base64.b64decode(core_api.decrypt_text(settings, PURPOSE, account.fints_state))
        if account.fints_state
        else None
    )
    access = Access(
        blz=account.fints_blz or "",
        url=account.fints_url,
        user=stored["user"],
        customer=stored.get("customer"),
        iban=account.iban or "",
        product_id=product_id,
        version=version,
    )
    return fints_client.make_client(access, pin.get_secret_value(), state)


async def proceed(
    session: AsyncSession,
    settings,
    token: str,
    answer: SecretStr,
    *,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
) -> FintsStep:
    running = SESSIONS.get(token, user_id, tenant_id)
    if running is None or running.transfer_ids:
        raise LookupError("Der Abruf ist abgelaufen, bitte neu starten")
    if running.lock.locked():
        raise Conflict("Der Abruf läuft gerade, bitte kurz warten")
    account = await session.get(BankAccount, running.account_id)
    if account is None:
        raise LookupError("Konto nicht gefunden")
    return await _step(session, settings, account, running, answer.get_secret_value(), user_id)


def cancel(token: str, user_id: uuid.UUID, tenant_id: uuid.UUID) -> None:
    running = SESSIONS.get(token, user_id, tenant_id)
    if running is not None and not running.transfer_ids:
        SESSIONS.remove(running)


async def _step(
    session: AsyncSession,
    settings,
    account: BankAccount,
    running: Session,
    answer: str | None,
    user_id: uuid.UUID,
) -> FintsStep:
    keep = False
    try:
        outcome = await asyncio.to_thread(running.step, answer)
        if isinstance(outcome, Ask):
            save_state(settings, account, running)
            keep = True
            return FintsStep(
                session=running.token,
                ask=outcome.kind,
                text=outcome.text,
                options=[FintsOption(id=o.id, label=o.label) for o in outcome.options],
                image=outcome.image,
                waiting=outcome.waiting,
            )
        save_state(settings, account, running)
        return FintsStep(result=await _import(session, settings, account, outcome, user_id))
    except FintsError as exc:
        raise Invalid(str(exc)) from exc
    finally:
        if not keep:
            SESSIONS.remove(running)


def save_state(settings, account: BankAccount, running: Session) -> None:
    state = running.state()
    if state is not None:
        account.fints_state = core_api.encrypt_text(
            settings, PURPOSE, base64.b64encode(state).decode()
        )


async def _import(
    session: AsyncSession,
    settings,
    account: BankAccount,
    files: list[bytes],
    user_id: uuid.UUID,
) -> ImportOut:
    """Alle Auszüge des Abrufs wie eine Datei einlesen (gleiche Prüfsummen wie beim Upload)."""
    entries: list[camt.Entry] = []
    closing = None
    for data in files:
        try:
            statement = camt.parse(data)
        except camt.CamtError as exc:
            raise Invalid(f"Umsätze der Bank nicht lesbar: {exc}") from exc
        if statement.iban != account.iban:
            raise Invalid("Die Bank hat Umsätze eines anderen Kontos geliefert")
        entries += statement.entries
        balance = statement.closing_balance
        if balance and (closing is None or balance[1] >= closing[1]):
            closing = balance
    hashes = camt.entry_hashes(account.hash_salt, account.iban or "", entries)
    items = [service._Item(h, e) for h, e in zip(hashes, entries, strict=True)]
    # Konten mit Umsatzliste (seit 0.99): Gleiche werden gar nicht erst übernommen
    similar = 0 if account.table_format else await _similar(session, account, items)
    result = await service.import_items(
        session, settings, account, items, closing, 0, 0, user_id, "FinTS-Abruf"
    )
    return result.model_copy(update={"similar": similar})


async def _similar(session: AsyncSession, account: BankAccount, items: list) -> int:
    """Neue Buchungen, die einer früher eingelesenen gleichen, deren Prüfsumme der Abruf aber
    nicht enthält: Die Bank schreibt den Verwendungszweck dann über FinTS anders als in der
    Datei. Nur ein Hinweis, zwei gleiche Zahlungen am selben Tag sind möglich."""
    booked = [i for i in items if i.entry.status == "BOOK" and i.entry.booking_date]
    if not booked:
        return 0
    hashes = {i.hash for i in booked}
    rows = await session.execute(
        select(
            BankLine.entry_hash,
            BankLine.booking_date,
            BankLine.amount,
            BankLine.counterparty_iban,
        ).where(
            BankLine.account_id == account.id,
            BankLine.booking_date >= min(i.entry.booking_date for i in booked),
        )
    )
    known = set(
        await session.scalars(
            select(BankLine.entry_hash).where(
                BankLine.account_id == account.id, BankLine.entry_hash.in_(hashes)
            )
        )
    )
    others = {(r[1], r[2], r[3] or "") for r in rows if r[0] not in hashes}
    return sum(
        i.hash not in known
        and (i.entry.booking_date, i.entry.amount, i.entry.counterparty_iban) in others
        for i in booked
    )
