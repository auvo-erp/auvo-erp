"""Schnittstelle des Moduls Bank für andere Module (seit 0.4), z. B. die EÜR.

Was hier steht, bleibt in einer Hauptversion stabil. Zahlungen zu Rechnungen und
Eingangsrechnungen liegen in diesen Modulen (Herkunft `bank`); hier stehen nur die Buchungen
ohne Beleg (mit Konto aus dem Modul Buchhaltung) und die noch nicht erledigten.
"""

import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import BankAccount, BankLine

__all__ = [
    "AccountBooking",
    "StatementCoverage",
    "account_bookings",
    "statement_coverage",
    "unsettled_count",
]


@dataclass(frozen=True)
class AccountBooking:
    """Buchung ohne Beleg: Betrag mit Vorzeichen (Eingang positiv), darin enthaltene Steuer
    zum Satz `tax_rate` (None = ohne Steuer)."""

    id: uuid.UUID
    bank_account_id: uuid.UUID
    bank_account_name: str
    booking_date: date
    amount: Decimal
    account: str | None  # None: erledigt ohne Konto (vor 0.4 oder ohne Modul Buchhaltung)
    tax_rate: Decimal | None
    counterparty_name: str | None
    text: str | None  # Notiz, sonst Verwendungszweck


async def account_bookings(
    session: AsyncSession, date_from: date, date_to: date
) -> list[AccountBooking]:
    """Ohne Beleg erledigte Buchungen mit Buchungstag im Zeitraum (beide Grenzen inklusive),
    nach Datum. Umbuchungen zwischen eigenen Konten gehören nicht dazu."""
    rows = await session.execute(
        select(BankLine, BankAccount.name)
        .join(BankAccount)
        .where(
            BankLine.status == "done",
            BankLine.result == "other",
            BankLine.booking_date >= date_from,
            BankLine.booking_date <= date_to,
        )
        .order_by(BankLine.booking_date, BankLine.created_at)
    )
    return [
        AccountBooking(
            id=line.id,
            bank_account_id=line.account_id,
            bank_account_name=name,
            booking_date=line.booking_date,
            amount=line.amount,
            account=line.account,
            tax_rate=line.tax_rate,
            counterparty_name=line.counterparty_name,
            text=line.note or line.remittance,
        )
        for line, name in rows.all()
    ]


async def unsettled_count(session: AsyncSession, date_from: date, date_to: date) -> int:
    """Geschäftliche Buchungen im Zeitraum, die in einer Auswertung fehlen würden: noch offen
    oder ohne Beleg erledigt, aber ohne Konto (Prüfung wie C4 im Dolibarr-Modul AuVo EÜR)."""
    count = await session.scalar(
        select(func.count())
        .select_from(BankLine)
        .where(
            BankLine.booking_date >= date_from,
            BankLine.booking_date <= date_to,
            or_(
                BankLine.status == "open",
                (BankLine.result == "other") & BankLine.account.is_(None),
            ),
        )
    )
    return count or 0


@dataclass(frozen=True)
class StatementCoverage:
    """Wie weit ein Konto eingelesen ist (seit 0.69). Private Buchungen haben kein Datum und
    fehlen deshalb in `months`."""

    account_id: uuid.UUID
    name: str
    covered_until: date | None  # Stand des letzten Auszugs oder letzte Buchung
    months: frozenset[int]  # Monate des Jahres mit geschäftlichen Buchungen


async def statement_coverage(session: AsyncSession, year: int) -> list[StatementCoverage]:
    """Eingelesene Auszüge je nicht archiviertem Konto, für den Jahresabschluss."""
    accounts = (
        await session.scalars(
            select(BankAccount).where(BankAccount.archived_at.is_(None)).order_by(BankAccount.name)
        )
    ).all()
    last = dict(
        (
            await session.execute(
                select(BankLine.account_id, func.max(BankLine.booking_date)).group_by(
                    BankLine.account_id
                )
            )
        ).all()
    )
    months: dict[uuid.UUID, set[int]] = {}
    for account_id, month in await session.execute(
        select(BankLine.account_id, func.extract("month", BankLine.booking_date))
        .where(BankLine.booking_date.between(date(year, 1, 1), date(year, 12, 31)))
        .distinct()
    ):
        months.setdefault(account_id, set()).add(int(month))
    return [
        StatementCoverage(
            account_id=a.id,
            name=a.name,
            covered_until=max(
                (d for d in (a.balance_date, last.get(a.id)) if d is not None), default=None
            ),
            months=frozenset(months.get(a.id, ())),
        )
        for a in accounts
    ]
