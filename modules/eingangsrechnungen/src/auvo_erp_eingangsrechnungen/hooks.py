"""Haken für andere Module beim Buchen und Stornieren (seit 0.8), z. B. für das Lager.

Ein Modul meldet sich in `register()` mit `public.register_invoice_hook("<id>", hook)` an. Der
Haken greift nur in Mandanten, in denen das Modul aktiv ist, und wird nach dem Buchen
(`event="booked"`) und nach dem Stornieren (`"cancelled"`) eines Belegs aufgerufen.

Alles läuft in der Transaktion des Belegs; Haken speichern nicht selbst (kein commit). Sie
liefern Hinweise auf Deutsch für die Oberfläche. Ein Fehler im Haken bricht das Buchen bzw.
Stornieren ab, damit Beleg und anderes Modul nicht auseinanderlaufen.
"""

from collections.abc import Sequence
from typing import TYPE_CHECKING, Literal, Protocol

from auvo_erp import core_api
from sqlalchemy.ext.asyncio import AsyncSession

from .models import PurchaseInvoice

if TYPE_CHECKING:
    from .public import InvoiceInfo

Event = Literal["booked", "cancelled"]


class InvoiceHook(Protocol):
    async def invoice_changed(
        self, session: AsyncSession, invoice: "InvoiceInfo", *, event: Event
    ) -> Sequence[str]: ...


_HOOKS: dict[str, InvoiceHook] = {}


def register_invoice_hook(module_id: str, hook: InvoiceHook) -> None:
    """Haken anmelden (erneut mit derselben ID: ersetzt den bisherigen)."""
    _HOOKS[module_id] = hook


def unregister_invoice_hook(module_id: str) -> None:
    _HOOKS.pop(module_id, None)


async def active_hooks(session: AsyncSession) -> list[tuple[str, InvoiceHook]]:
    """Angemeldete Haken der Module, die im Mandanten der Sitzung aktiv sind."""
    return [
        (mid, hook)
        for mid, hook in sorted(_HOOKS.items())
        if await core_api.module_active(session, mid)
    ]


async def notify(session: AsyncSession, inv: PurchaseInvoice, event: Event) -> list[str]:
    """Haken aufrufen; Rückgabe: Hinweise aller Haken."""
    hooks = await active_hooks(session)
    if not hooks:
        return []
    from .public import _info

    await session.flush()
    info = _info(inv, with_lines=True)
    warnings: list[str] = []
    for _mid, hook in hooks:
        warnings.extend(await hook.invoice_changed(session, info, event=event))
    return warnings
