"""Globale Suche (seit 0.65): Treffer aus Kern und Modulen für das Suchfeld in der Kopfzeile.

Module melden mit `ctx.add_search(name, label, fn, permission=…)` eine Funktion an, die zu einem
Suchbegriff die ersten Treffer und ihre Gesamtzahl liefert. `POST /api/search` fragt alle ab, die
der Benutzer sehen darf. Am besten nutzt die Funktion dieselben Bedingungen wie die Liste des
Moduls, damit „Alle anzeigen“ (`list_path?q=…`) dasselbe zeigt. Suchbegriffe werden nicht
gespeichert und nicht protokolliert.
"""

import re
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import Select, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

MIN_LENGTH = 2


@dataclass(frozen=True)
class SearchHit:
    """Ein Treffer. `path` ist die Seite im Frontend; `status` steht als Text in der Trefferzeile.
    `keys`: weitere Nummern, die bei genauer Eingabe als Volltreffer zählen (z. B. EAN)."""

    id: uuid.UUID
    title: str
    path: str
    number: str | None = None
    subtitle: str | None = None
    day: date | None = None
    amount: Decimal | None = None
    status: str | None = None
    keys: tuple[str | None, ...] = ()

    def exact(self, q: str) -> bool:
        wanted = q.strip().casefold()
        return any(k and k.casefold() == wanted for k in (self.number, *self.keys))


SearchFn = Callable[[AsyncSession, str, int], Awaitable[tuple[list[SearchHit], int]]]


@dataclass(frozen=True)
class SearchDef:
    key: str  # <modul>.<name>, im Kern „core.<name>“
    module: str | None  # None = Kern, immer aktiv
    label: str  # Überschrift der Gruppe, z. B. „Rechnungen“
    permission: str
    fn: SearchFn
    list_path: str | None = None  # Liste, die `?q=` versteht
    order: int = 100


SEARCHES: dict[str, SearchDef] = {}


def register_search(definition: SearchDef) -> None:
    SEARCHES[definition.key] = definition


def like_pattern(q: str) -> str:
    """Muster für `ilike`, „enthält q“; `%`, `_` und `\\` im Suchbegriff gelten wörtlich."""
    return "%" + re.sub(r"([\\%_])", r"\\\1", q.strip()) + "%"


_AMOUNT = re.compile(r"(\d{1,3}(?:\.\d{3})+|\d{1,12})(?:,(\d{1,2}))?")
_AMOUNT_POINT = re.compile(r"(\d{1,12})\.(\d{1,2})")


def search_amount(q: str) -> Decimal | None:
    """Betrag im Suchbegriff („142,50“, „1.234,56 €“, „142.50“, „142“), sonst None."""
    text = q.strip().removesuffix("€").removesuffix("EUR").strip().lstrip("-−")
    if m := _AMOUNT_POINT.fullmatch(text):
        return Decimal(f"{m[1]}.{m[2]}")
    if m := _AMOUNT.fullmatch(text):
        return Decimal(f"{m[1].replace('.', '')}.{m[2] or '0'}")
    return None


def search_phone(q: str) -> str | None:
    """Ziffern einer Telefonnummer ohne Landes- und Ortsnull, sonst None. „+49 611 123“,
    „0611/123“ und „0611 123“ ergeben alle „611123“."""
    text = q.strip()
    if not re.fullmatch(r"\+?[\d\s()/.\-]+", text):
        return None
    digits = re.sub(r"\D", "", text.replace("(0)", ""))
    if text.startswith("+49"):
        digits = digits[2:]
    elif digits.startswith("0049"):
        digits = digits[4:]
    digits = digits.lstrip("0")
    return digits if len(digits) >= 4 else None


def exact_first(q: str, *columns):
    """Sortierung: genaue Übereinstimmung mit einer der Spalten zuerst."""
    wanted = q.strip().lower()
    return case(*((func.lower(c) == wanted, 0) for c in columns), else_=1)


async def search_page(session: AsyncSession, stmt: Select, limit: int) -> tuple[list, int]:
    """Die ersten `limit` Objekte einer Abfrage und ihre Gesamtzahl."""
    total = await session.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
    return list(await session.scalars(stmt.limit(limit))), total or 0
