"""Schnittstelle für andere Module (Eingangsrechnungen, Artikel, Bank): Konten suchen, prüfen und
ihren EÜR-Code lesen, Standardkonten. Andere Module importieren nur hieraus, nie die Modelle.

Konten werden in anderen Modulen als Kontonummer (Text) gespeichert. Ausgeblendete Konten
gelten weiter (bestehende Kontierungen), werden aber nicht mehr zur Auswahl angeboten.

Alle Funktionen arbeiten im Mandanten der Sitzung und committen nicht.
"""

from dataclasses import dataclass
from typing import Literal

from auvo_erp import core_api
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .konten.chart import CHARTS, EUR_CODES, GROUPS
from .konten.models import LedgerAccount
from .settings import BuchhaltungSettings

__all__ = [
    "EUR_CODES",
    "GROUPS",
    "AccountInfo",
    "accounts",
    "default_account",
    "get_account",
    "search_accounts",
    "validate_account",
]

MODULE_ID = "buchhaltung"


@dataclass(frozen=True)
class AccountInfo:
    number: str
    label: str
    eur_code: str | None  # None nur bei angepassten Konten ohne Zuordnung
    eur_label: str | None
    group: str | None  # income | expense | neutral | private
    own: bool  # eigenes Konto (nicht im Kontenrahmen)
    changed: bool  # Standardkonto mit Anpassung
    hidden: bool

    @property
    def display(self) -> str:
        return f"{self.number} {self.label}"


async def settings(session: AsyncSession) -> BuchhaltungSettings:
    return await core_api.module_settings(session, MODULE_ID, BuchhaltungSettings)


async def accounts(session: AsyncSession, *, include_hidden: bool = False) -> list[AccountInfo]:
    """Alle Konten des Mandanten: Kontenrahmen mit Anpassungen und eigene, nach Nummer."""
    chart = CHARTS[(await settings(session)).chart]
    rows = {r.number: r for r in await session.scalars(select(LedgerAccount))}
    out: list[AccountInfo] = []
    for acc in chart:
        row = rows.pop(acc.number, None)
        out.append(_info(acc.number, acc.label, acc.eur_code, row))
    for row in rows.values():
        if row.own:
            out.append(_info(row.number, row.label or "", row.eur_code, row))
    out.sort(key=lambda a: a.number)
    return [a for a in out if include_hidden or not a.hidden]


def _info(number: str, label: str, eur_code: str | None, row: LedgerAccount | None) -> AccountInfo:
    own = bool(row and row.own)
    if row is not None:
        label = row.label or label
        eur_code = row.eur_code or eur_code
    code = EUR_CODES.get(eur_code or "")
    return AccountInfo(
        number=number,
        label=label,
        eur_code=eur_code,
        eur_label=code.label if code else None,
        group=code.group if code else None,
        own=own,
        changed=row is not None and not own and bool(row.label or row.eur_code or row.hidden),
        hidden=bool(row and row.hidden),
    )


async def get_account(session: AsyncSession, number: str) -> AccountInfo | None:
    """Konto mit dieser Nummer (auch ausgeblendet), sonst None."""
    number = (number or "").strip()
    return next(
        (a for a in await accounts(session, include_hidden=True) if a.number == number), None
    )


async def search_accounts(
    session: AsyncSession,
    q: str = "",
    *,
    group: Literal["income", "expense", "neutral", "private"] | None = None,
    limit: int = 20,
) -> list[AccountInfo]:
    """Sichtbare Konten nach Nummer (Anfang) oder Bezeichnung/EÜR-Bezeichnung (Teil)."""
    q = q.strip().lower()
    hits = [
        a
        for a in await accounts(session)
        if (group is None or a.group == group)
        and (
            not q
            or a.number.startswith(q)
            or q in a.label.lower()
            or q in (a.eur_label or "").lower()
        )
    ]
    return hits[: min(max(limit, 1), 200)]


async def validate_account(session: AsyncSession, number: str | None) -> str | None:
    """Deutscher Fehlertext, wenn die Nummer kein Konto ist, sonst None (auch für leer)."""
    if not number:
        return None
    if await get_account(session, number) is None:
        return f"Konto {number} gibt es nicht"
    return None


async def default_account(
    session: AsyncSession, purpose: Literal["purchase", "revenue", "revenue_small_business"]
) -> str:
    """Standardkonto aus den Einstellungen des Moduls."""
    return getattr(await settings(session), purpose)
