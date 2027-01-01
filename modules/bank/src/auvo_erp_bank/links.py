"""Optionale Module (seit 0.4): Eingangsrechnungen und Konten.

Bank braucht beide nicht. Ist ein Modul installiert und im Mandanten aktiv, liefert die
jeweilige Funktion seine Schnittstelle, sonst None:
- Eingangsrechnungen: Ausgänge bezahlen Lieferantenrechnungen, Eingänge erstatten
  Lieferanten-Gutschriften (`auvo_erp_eingangsrechnungen.public`).
- Konten: Buchungen ohne Beleg bekommen ein Konto (`auvo_erp_buchhaltung.public`); ohne das Modul
  bleibt es bei einer Notiz.
"""

from types import ModuleType

from auvo_erp import core_api
from sqlalchemy.ext.asyncio import AsyncSession

try:
    from auvo_erp_eingangsrechnungen import public as _purchases
except ImportError:  # Modul Eingangsrechnungen nicht installiert
    _purchases = None

try:
    from auvo_erp_buchhaltung import public as _konten
except ImportError:  # Modul Buchhaltung nicht installiert
    _konten = None


async def purchases(session: AsyncSession) -> ModuleType | None:
    """Schnittstelle der Eingangsrechnungen, wenn installiert und aktiv."""
    if _purchases is None or not await core_api.module_active(session, "eingangsrechnungen"):
        return None
    return _purchases


async def konten(session: AsyncSession) -> ModuleType | None:
    """Schnittstelle des Moduls Buchhaltung, wenn installiert und aktiv."""
    if _konten is None or not await core_api.module_active(session, "buchhaltung"):
        return None
    return _konten


async def check_account(session: AsyncSession, number: str) -> str | None:
    """Fehlertext, wenn es das Konto nicht gibt oder das Modul Buchhaltung nicht aktiv ist."""
    kt = await konten(session)
    if kt is None:
        return "Modul Buchhaltung ist nicht aktiv"
    return await kt.validate_account(session, number)


async def account_labels(session: AsyncSession, numbers: set[str]) -> dict[str, str]:
    """Bezeichnungen der Konten (auch ausgeblendete); leer ohne Modul Buchhaltung."""
    kt = await konten(session) if numbers else None
    if kt is None:
        return {}
    out = {}
    for number in numbers:
        if info := await kt.get_account(session, number):
            out[number] = info.label
    return out
