"""Modul Zeiten: Stoppuhr und Zeiten zu Aufträgen und Kunden, Gewinn je Auftrag, Auswertung.

Aufträge (Bezug, Auftragswert) und Bestellungen (Material) sind optional und werden nur über
ihre `public`-Schnittstelle genutzt. Zeiten dienen nur der Kalkulation, nicht der Buchhaltung.
"""

from pathlib import Path

from auvo_erp.modules import AuvoModule, ModuleContext, ModuleManifest

__version__ = "0.103.0"
MODULE_ID = "zeiten"


class ZeitenModul(AuvoModule):
    manifest = ModuleManifest(
        id=MODULE_ID,
        name="Zeiten",
        version=__version__,
        core="==0.103.0",
        author="AuVo ERP",
        description="Zeiterfassung mit Stoppuhr zu Aufträgen und Kunden, Gewinn je Auftrag "
        "und Auswertung",
    )
    migrations = Path(__file__).parent / "migrations"
    frontend = Path(__file__).parent / "frontend"

    def register(self, ctx: ModuleContext) -> None:
        from . import models, orders  # noqa: F401 – Tabellen und Audit-Anmeldung
        from .api import router
        from .models import TimeEntry
        from .privacy import collect, erase
        from .settings import ZeitenSettings

        ctx.add_privacy(
            "zeiten",
            "Arbeitszeiten",
            collect,
            erase=erase,
            order=62,
            activity=(TimeEntry.party_id, TimeEntry.day),
        )
        ctx.add_processing(
            "zeiten",
            "Arbeitszeiten zu Aufträgen und Kunden",
            purpose="Aufwand kennen und Preise kalkulieren",
            persons="Kunden, Interessenten und Benutzer",
            data="Name, Zeitpunkt, Dauer, Tätigkeit und Notiz",
            legal="berechtigtes Interesse (Art. 6 Abs. 1 Buchst. f DSGVO)",
            recipients="keine",
            retention="mit dem Kunden",
            order=62,
        )
        ctx.add_router(router)  # /api/zeiten/…
        ctx.add_settings(ZeitenSettings)
        ctx.add_permission("zeiten.read", "Zeiten ansehen")
        ctx.add_permission(
            "zeiten.write",
            "Zeiten erfassen",
            description="Eigene Zeiten erfassen, ändern und löschen, Stunden planen, "
            "Tätigkeiten bearbeiten",
        )
        ctx.add_menu_item("Zeiten", "/zeiten", icon="clock", order=340, permission="zeiten.read")
        ctx.add_menu_item(
            "Auswertung",
            "/zeiten/auswertung",
            icon="chart",
            order=341,
            permission="zeiten.read",
            parent="/zeiten",
        )
        ctx.add_menu_item(
            "Tätigkeiten",
            "/zeiten/taetigkeiten",
            icon="tag",
            order=342,
            permission="zeiten.write",
            parent="/zeiten",
        )
        if orders.installed():  # Aufträge optional: Kunde nachziehen, Hinweis beim Abschluss
            from auvo_erp_auftraege import public as auftraege

            auftraege.register_order_hook(MODULE_ID, orders.OrderHook())
