"""Optionale Module: Rechnungen, Eingangsrechnungen, Bank und Märkte.

Die EÜR braucht nur die Konten (im selben Modul). Ist eines der anderen Module installiert und
im Mandanten aktiv, liefert die jeweilige Funktion seine Schnittstelle, sonst None; seine
Zahlungen fehlen dann in der Auswertung (Prüfung „Module“).
"""

from types import ModuleType

from auvo_erp import core_api
from sqlalchemy.ext.asyncio import AsyncSession

try:
    from auvo_erp_rechnungen import public as _sales
except ImportError:  # Modul Rechnungen nicht installiert
    _sales = None

try:
    from auvo_erp_eingangsrechnungen import public as _purchases
except ImportError:  # Modul Eingangsrechnungen nicht installiert
    _purchases = None

try:
    from auvo_erp_bank import public as _bank
except ImportError:  # Modul Bank nicht installiert
    _bank = None

try:
    from auvo_erp_auftraege import public as _orders
except ImportError:  # Modul Aufträge nicht installiert
    _orders = None

try:
    from auvo_erp_maerkte import public as _markets
except ImportError:  # Modul Märkte nicht installiert
    _markets = None

LABELS = {"rechnungen": "Rechnungen", "eingangsrechnungen": "Eingangsrechnungen", "bank": "Bank"}


async def _active(session: AsyncSession, module_id: str, api: ModuleType | None):
    if api is None or not hasattr(
        api, "cash_payments" if module_id != "bank" else "account_bookings"
    ):
        return None
    return api if await core_api.module_active(session, module_id) else None


async def sales(session: AsyncSession) -> ModuleType | None:
    """Rechnungen (ab 0.9 mit `cash_payments`), wenn installiert und aktiv."""
    return await _active(session, "rechnungen", _sales)


async def purchases(session: AsyncSession) -> ModuleType | None:
    """Eingangsrechnungen (ab 0.6 mit `cash_payments`), wenn installiert und aktiv."""
    return await _active(session, "eingangsrechnungen", _purchases)


async def bank(session: AsyncSession) -> ModuleType | None:
    """Bank (ab 0.4 mit `account_bookings`), wenn installiert und aktiv."""
    return await _active(session, "bank", _bank)


async def orders(session: AsyncSession) -> ModuleType | None:
    """Aufträge (seit 0.69 mit `uninvoiced_count`), wenn installiert und aktiv."""
    if _orders is None or not await core_api.module_active(session, "auftraege"):
        return None
    return _orders


async def markets(session: AsyncSession) -> ModuleType | None:
    """Märkte (ab 0.81 mit `cash_payments`), wenn installiert und aktiv. Ist das Modul nicht
    aktiv, fehlt nichts: Es ist nur für den Verkauf am Stand da."""
    return await _active(session, "maerkte", _markets)
