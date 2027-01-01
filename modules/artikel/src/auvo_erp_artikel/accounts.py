"""Einkaufskonto am Artikel (seit 0.4), nur mit dem Modul Buchhaltung.

Das Modul Buchhaltung ist optional: Ist es nicht installiert oder im Mandanten nicht aktiv, gibt es
kein Einkaufskonto (vorhandene Werte bleiben gespeichert). Die Eingangsrechnungen belegen damit
das Konto einer Position vor.
"""

from types import ModuleType

from auvo_erp import core_api
from sqlalchemy.ext.asyncio import AsyncSession

try:
    from auvo_erp_buchhaltung import public as _konten
except ImportError:  # Modul Buchhaltung nicht installiert
    _konten = None


async def konten(session: AsyncSession) -> ModuleType | None:
    """Schnittstelle des Moduls Buchhaltung, wenn es installiert und aktiv ist."""
    if _konten is None or not await core_api.module_active(session, "buchhaltung"):
        return None
    return _konten


async def check(session: AsyncSession, number: str | None) -> str | None:
    """Fehlertext für ein Einkaufskonto, sonst None."""
    if number is None:
        return None
    kt = await konten(session)
    if kt is None:
        return "Modul Buchhaltung ist nicht aktiv"
    return await kt.validate_account(session, number)
