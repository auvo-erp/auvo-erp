"""Haken für andere Module, wenn sich ein Angebot ändert (seit 0.68), z. B. für Aufgaben.

Ein Modul meldet sich in `register()` mit `public.register_quote_hook("<id>", hook)` an. Der
Haken greift nur in Mandanten, in denen das Modul aktiv ist. Ereignisse:

- `sent`: per Mail verschickt (auch erneut)
- `accepted`, `declined`: Entscheidung des Kunden; `reopened`: Entscheidung zurückgenommen
- `replaced`: durch eine neue Version ersetzt

`app_settings` ist nur bei `sent` sicher gesetzt (für die eigenen Einstellungen des Moduls).
Alles läuft in der Transaktion des Angebots; Haken speichern nicht selbst (kein commit).
"""

from typing import TYPE_CHECKING, Literal, Protocol

from auvo_erp import core_api
from sqlalchemy.ext.asyncio import AsyncSession

from .models import Quote

if TYPE_CHECKING:
    from .public import QuoteInfo

Event = Literal["sent", "accepted", "declined", "reopened", "replaced"]


class QuoteHook(Protocol):
    async def quote_changed(
        self,
        session: AsyncSession,
        app_settings: core_api.Settings | None,
        quote: "QuoteInfo",
        *,
        event: Event,
    ) -> None: ...


_HOOKS: dict[str, QuoteHook] = {}


def register_quote_hook(module_id: str, hook: QuoteHook) -> None:
    """Haken anmelden (erneut mit derselben ID: ersetzt den bisherigen)."""
    _HOOKS[module_id] = hook


def unregister_quote_hook(module_id: str) -> None:
    _HOOKS.pop(module_id, None)


async def notify(
    session: AsyncSession, app_settings: core_api.Settings | None, quote: Quote, event: Event
) -> None:
    from .public import _info

    for module_id, hook in sorted(_HOOKS.items()):
        if await core_api.module_active(session, module_id):
            await session.flush()
            info = _info(quote, with_lines=False)
            await hook.quote_changed(session, app_settings, info, event=event)
