"""Angebote nachfassen: Aufgabe nach dem Versand, erledigt sich mit der Entscheidung.

Angebote ist optional. Nur von selbst angelegte Aufgaben (`followup`) werden geändert, von Hand
angelegte bleiben, wie sie sind.
"""

from datetime import timedelta

from auvo_erp import core_api
from sqlalchemy import select

from . import service
from .models import Task
from .settings import AufgabenSettings

try:
    from auvo_erp_angebote import public as _quotes
except ImportError:  # Modul Angebote nicht installiert
    _quotes = None

REF = "angebote.quote"
REASONS = {
    "accepted": "Angebot angenommen",
    "declined": "Angebot abgelehnt",
    "replaced": "Neue Version des Angebots",
}


def installed() -> bool:
    return _quotes is not None and hasattr(_quotes, "register_quote_hook")


class QuoteHook:
    async def quote_changed(self, session, app_settings, quote, *, event) -> None:
        mine = select(Task).where(Task.ref_type == REF, Task.ref_id == quote.id, Task.followup)
        if event == "sent":
            await self._sent(session, app_settings, quote, mine)
        elif event == "reopened":
            # nur, was sich durch die Entscheidung erledigt hatte
            task = await session.scalar(
                mine.where(Task.done_reason.is_not(None)).order_by(Task.done_at.desc()).limit(1)
            )
            if task is not None:
                await service.reopen(session, task)
        else:
            for task in await session.scalars(mine.where(Task.done_at.is_(None))):
                await service.finish(session, task, REASONS[event])

    async def _sent(self, session, app_settings, quote, mine) -> None:
        if quote.status != "open" or app_settings is None:
            return
        settings = await core_api.module_settings(session, app_settings, AufgabenSettings)
        if not settings.quote_followup_days:
            return
        due = service.today() + timedelta(days=settings.quote_followup_days)
        task = await session.scalar(mine.where(Task.done_at.is_(None)).limit(1))
        if task is not None:  # erneut verschickt: Frist läuft neu
            task.due = max(task.due, due) if task.due else due
            return
        session.add(
            Task(
                title="Angebot nachfassen",
                note=quote.subject,
                due=due,
                party_id=quote.party_id,
                ref_type=REF,
                ref_id=quote.id,
                ref_label=f"Angebot {quote.number}",
                followup=True,
            )
        )
