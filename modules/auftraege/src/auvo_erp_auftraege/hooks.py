"""Haken für andere Module bei Änderungen an Aufträgen (seit 0.5), z. B. für das Lager.

Ein Modul meldet sich in `register()` mit `public.register_order_hook("<id>", hook)` an. Der
Haken greift nur in Mandanten, in denen das Modul aktiv ist, und wird aufgerufen nach dem
Speichern eines Auftrags (`event="updated"`), nach jedem Statuswechsel und der Bestätigung
(`"status"`), nach dem Aufbewahren eines Lieferscheins (`"delivery_note"`;
`new_delivery_note=True`, wenn dabei ein neuer entstanden ist), nach dem Storno eines
Lieferscheins (`"delivery_cancelled"`, seit 0.84) und bevor ein Auftrag
endgültig entfernt wird (`"deleted"`, seit 0.52, nur über `public.remove_order`, z. B. für
Testbestellungen): Der Haken entfernt dann seine eigenen Daten zum Auftrag (das Lager seine
Bewegungen) oder bricht mit `ValueError` ab.

Alles läuft in der Transaktion des Auftrags; Haken speichern nicht selbst (kein commit). Sie
liefern Warnungen auf Deutsch für die Oberfläche (z. B. „Bestand jetzt −2“). Ein Fehler im
Haken bricht die Änderung ab, damit Auftrag und anderes Modul nicht auseinanderlaufen.
"""

from collections.abc import Sequence
from typing import TYPE_CHECKING, Literal, Protocol

from auvo_erp import core_api
from sqlalchemy.ext.asyncio import AsyncSession

from .models import Order

if TYPE_CHECKING:
    from .public import OrderInfo

Event = Literal["updated", "status", "delivery_note", "delivery_cancelled", "deleted"]


class OrderHook(Protocol):
    async def order_changed(
        self, session: AsyncSession, order: "OrderInfo", *, event: Event, new_delivery_note: bool
    ) -> Sequence[str]: ...


_HOOKS: dict[str, OrderHook] = {}


def register_order_hook(module_id: str, hook: OrderHook) -> None:
    """Haken anmelden (erneut mit derselben ID: ersetzt den bisherigen)."""
    _HOOKS[module_id] = hook


def unregister_order_hook(module_id: str) -> None:
    _HOOKS.pop(module_id, None)


async def active_hooks(session: AsyncSession) -> list[tuple[str, OrderHook]]:
    """Angemeldete Haken der Module, die im Mandanten der Sitzung aktiv sind."""
    return [
        (mid, hook)
        for mid, hook in sorted(_HOOKS.items())
        if await core_api.module_active(session, mid)
    ]


async def notify(
    session: AsyncSession, order: Order, event: Event, *, new_delivery_note: bool = False
) -> list[str]:
    """Haken aufrufen; Rückgabe: Warnungen aller Haken."""
    hooks = await active_hooks(session)
    if not hooks:
        return []
    from .deliveries import load_state
    from .public import _info

    await session.flush()
    info = _info(order, with_lines=True, deliveries=await load_state(session, order.id))
    warnings: list[str] = []
    for _mid, hook in hooks:
        warnings.extend(
            await hook.order_changed(
                session, info, event=event, new_delivery_note=new_delivery_note
            )
        )
    return warnings
