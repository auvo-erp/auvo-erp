"""Umsatzlisten beliebiger Banken einlesen (seit 0.99): Vorschau, Zuordnung merken, übernehmen.
Gelesen wird in `tabular.py`, eingeordnet wie jeder Auszug in `service.import_items`."""

import asyncio
import uuid

from auvo_erp import core_api
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from . import c24, paypal, service, tabular
from .models import BankAccount
from .schemas import (
    ImportOut,
    TableColumn,
    TableIn,
    TableLayout,
    TablePreview,
    TableResult,
    TableRow,
    TableTarget,
)
from .service import Invalid

MAX_PROBLEMS = 10
TARGETS = [
    TableTarget(key=key, label=label, repeat=key in tabular.REPEAT)
    for key, (label, _) in tabular.TARGETS.items()
]


async def _rows(data: bytes) -> core_api.RawTable:
    try:
        return await asyncio.to_thread(core_api.read_rows, data)
    except core_api.TableError as exc:
        raise Invalid(str(exc)) from exc


def _known_format(data: bytes) -> bool:
    return not paypal.looks_like(data) or c24.looks_like(data) or paypal.recognized(data)


async def _account(session: AsyncSession, account_id: uuid.UUID) -> BankAccount:
    account = await session.get(BankAccount, account_id)
    if account is None or account.archived_at is not None:
        raise Invalid("Konto nicht gefunden oder archiviert")
    if account.kind == "paypal":
        raise Invalid("Für ein PayPal-Konto den PayPal-Bericht als CSV einlesen")
    return account


def _check_iban(account: BankAccount, found: set[str]) -> None:
    if account.iban and found and account.iban not in found:
        raise Invalid(f"Die Datei gehört nicht zum Konto „{account.name}“: andere IBAN")


def _layout(given: TableLayout) -> tabular.Layout:
    return tabular.Layout(given.header, given.mapping, given.flip)


def _result(report: tabular.Report) -> TableResult:
    entries = [e for e, _ in report.rows]
    days = [e.booking_date for e in entries if e.booking_date]
    return TableResult(
        rows=len(entries),
        date_from=min(days, default=None),
        date_to=max(days, default=None),
        incoming=sum(e.amount for e in entries if e.amount > 0),
        outgoing=sum(e.amount for e in entries if e.amount < 0),
        pending=report.pending,
        failed=report.failed,
        ignored=report.ignored,
        problems=report.problems[:MAX_PROBLEMS],
        more_problems=max(0, len(report.problems) - MAX_PROBLEMS),
        balance_check=report.balance_check,
        sample=[
            TableRow(
                booking_date=e.booking_date,
                amount=e.amount,
                counterparty_name=e.counterparty_name,
                remittance=e.remittance,
            )
            for e in entries[:5]
        ],
    )


async def _by_headers(session: AsyncSession, table: core_api.RawTable) -> BankAccount | None:
    """Das einzige Konto, dessen gemerkte Überschriften in der Datei stehen."""
    accounts = await session.scalars(
        select(BankAccount).where(
            BankAccount.table_format.is_not(None), BankAccount.archived_at.is_(None)
        )
    )
    found = [a for a in accounts if tabular.find(table, a.table_format)[1]]
    return found[0] if len(found) == 1 else None


async def preview(session: AsyncSession, data: bytes, given: TableIn) -> TablePreview:
    """Datei ansehen, ohne etwas zu speichern. Invalid mit deutschem Text."""
    if _known_format(data):
        return TablePreview(recognized=True)
    table = await _rows(data)
    layout, _ = tabular.find(table, None)
    found: set[str] = set()
    if given.account_id is not None:
        account = await _account(session, given.account_id)
    else:
        # steht eine IBAN in der Datei, entscheidet nur sie über das Konto
        found = tabular.own_ibans(table, layout)
        account = await session.scalar(
            select(BankAccount).where(
                BankAccount.iban.in_(found), BankAccount.archived_at.is_(None)
            )
        )
    guessed = False
    if account is None and given.account_id is None and given.layout is None and not found:
        account = await _by_headers(session, table)
        guessed = account is not None
    remembered = False
    if given.layout is not None:
        layout = _layout(given.layout)
        # andere Zeile gewählt, noch nichts zugeordnet: aus ihr vorschlagen
        if not layout.mapping and 0 <= layout.header < min(len(table.rows), tabular.SCAN):
            names = tabular.headers(table, layout.header)
            layout = tabular.Layout(layout.header, tabular.suggest(names), layout.flip)
    elif account is not None:
        layout, remembered = tabular.find(table, account.table_format)
    top = table.rows[: tabular.SCAN]
    if layout.header >= len(top):
        raise Invalid("Die Zeile mit den Überschriften gibt es nicht")
    if account is not None:
        _check_iban(account, tabular.own_ibans(table, layout))
    body = table.rows[layout.header + 1 :]
    out = TablePreview(
        account_id=account.id if account else None,
        layout=TableLayout(header=layout.header, mapping=layout.mapping, flip=layout.flip),
        remembered=remembered,
        guessed=guessed,
        first_lines=[f"Zeile {n}: {' | '.join(cells)}"[:120] for n, cells in top],
        columns=[
            TableColumn(
                index=i,
                header=name,
                samples=[c[i][:60] for _, c in body[:50] if i < len(c) and c[i]][:3],
            )
            for i, name in enumerate(tabular.headers(table, layout.header))
        ],
        targets=TARGETS,
    )
    out.problem = tabular.check_layout(table, layout)
    if out.problem is None:
        out.result = _result(await asyncio.to_thread(tabular.parse, table, layout))
    return out


async def run(
    session: AsyncSession, settings, data: bytes, given: TableIn, user_id: uuid.UUID | None
) -> ImportOut:
    """Umsatzliste übernehmen und die Zuordnung am Konto merken."""
    if given.account_id is None or given.layout is None:
        raise Invalid("Konto und Zuordnung der Spalten fehlen")
    if _known_format(data):
        raise Invalid("Diese Datei braucht keine Zuordnung")
    account = await _account(session, given.account_id)
    table = await _rows(data)
    layout = _layout(given.layout)
    try:
        report = await asyncio.to_thread(tabular.parse, table, layout)
    except tabular.TabularError as exc:
        raise Invalid(str(exc)) from exc
    _check_iban(account, tabular.own_ibans(table, layout))
    if not report.rows:
        raise Invalid("In der Datei stehen keine gebuchten Umsätze")
    if not given.confirm and (report.problems or report.balance_check in ("flipped", "mismatch")):
        raise Invalid("Die Vorschau zeigt Unstimmigkeiten: bitte prüfen und bestätigen")
    items = [service._Item(tabular.row_hash(account.hash_salt, ref), e) for e, ref in report.rows]
    account.table_format = tabular.remembered(table, layout)
    return await service.import_items(
        session,
        settings,
        account,
        items,
        report.closing,
        report.pending,
        report.failed + len(report.problems),
        user_id,
        "Umsatzliste",
    )
