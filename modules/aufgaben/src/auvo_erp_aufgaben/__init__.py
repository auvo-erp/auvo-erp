"""Modul Aufgaben: Aufgaben und Wiedervorlagen mit Fälligkeit, Wiederholung und Bezug.

Eine Aufgabe kann an einem Kunden oder Lieferanten und an einem Beleg (Angebot, Auftrag,
Rechnung) oder einer Mail hängen. Diese Module sind optional und werden nur über ihre
`public`-Schnittstelle genutzt. Verschickte Angebote bekommen auf Wunsch von selbst eine
Aufgabe zum Nachfassen.
"""

from pathlib import Path

from auvo_erp.modules import AuvoModule, ModuleContext, ModuleManifest

__version__ = "0.102.0"
MODULE_ID = "aufgaben"


class AufgabenModul(AuvoModule):
    manifest = ModuleManifest(
        id=MODULE_ID,
        name="Aufgaben",
        version=__version__,
        core="==0.102.0",
        author="AuVo ERP",
        description="Aufgaben und Wiedervorlagen, auch wiederkehrend, mit Bezug zu Kunde und "
        "Beleg; Angebote nachfassen",
    )
    migrations = Path(__file__).parent / "migrations"
    frontend = Path(__file__).parent / "frontend"

    def register(self, ctx: ModuleContext) -> None:
        from . import models, quotes, service  # noqa: F401 – Tabellen und Audit-Anmeldung
        from .api import router
        from .models import Task
        from .privacy import collect, erase
        from .search import search
        from .settings import AufgabenSettings

        ctx.add_privacy(
            "aufgaben",
            "Aufgaben",
            collect,
            erase=erase,
            order=60,
            activity=(Task.party_id, Task.created_at),
        )
        ctx.add_processing(
            "aufgaben",
            "Aufgaben und Wiedervorlagen",
            purpose="Arbeit und Nachfassen organisieren",
            persons="Kunden, Interessenten und Benutzer",
            data="Name, Inhalt der Aufgabe",
            legal="berechtigtes Interesse (Art. 6 Abs. 1 Buchst. f DSGVO)",
            recipients="keine",
            retention="mit dem Kunden",
            order=60,
        )
        ctx.add_router(router)  # /api/aufgaben/…
        ctx.add_settings(AufgabenSettings)
        ctx.add_permission("aufgaben.read", "Aufgaben ansehen")
        ctx.add_permission(
            "aufgaben.write",
            "Aufgaben bearbeiten",
            description="Aufgaben anlegen, ändern, erledigen und löschen",
        )
        ctx.add_search(
            "task",
            "Aufgaben",
            search,
            permission="aufgaben.read",
            list_path="/aufgaben",
            order=120,
        )
        ctx.add_menu_item(
            "Aufgaben",
            "/aufgaben",
            icon="check",
            order=330,
            permission="aufgaben.read",
            count=service.due_count,
        )
        if quotes.installed():  # Angebote optional: nach dem Versand nachfassen
            from auvo_erp_angebote import public as angebote

            angebote.register_quote_hook(MODULE_ID, quotes.QuoteHook())
