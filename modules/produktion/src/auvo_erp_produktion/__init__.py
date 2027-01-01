"""Modul Produktion: Stücklisten und Produktionsaufträge.

Rohmaterial(ien) plus Arbeitszeit ergeben ein Endprodukt: Die Stückliste (Rezept) je Artikel
hält Mengen je Stück inklusive Verschnitt-Faktor, der Produktionsauftrag meldet die Fertigstellung
mit Ist-Mengen — Lagerbuchung (Rohstoffe ab, Endprodukt zu) und Preiskalkulation (Material-EK +
Arbeitszeit × Stundensatz) laufen dabei automatisch mit.

Abhängigkeiten: Artikel (Stammdaten und Eigenschaften) und Lager (Bestand und Bewegungen),
jeweils nur über deren `public`-Schnittstelle.
"""

from pathlib import Path

from auvo_erp.modules import AuvoModule, ModuleContext, ModuleManifest

__version__ = "0.100.1"


class ProduktionModul(AuvoModule):
    manifest = ModuleManifest(
        id="produktion",
        name="Produktion",
        version=__version__,
        core="==0.100.1",
        depends=["artikel", "lager"],
        author="AuVo ERP",
        description="Stücklisten, Produktionsaufträge und Fertigmeldung: Rohmaterial und "
        "Arbeitszeit werden zum Endprodukt, Bestand und Kalkulation inklusive",
    )
    migrations = Path(__file__).parent / "migrations"
    frontend = Path(__file__).parent / "frontend"

    def register(self, ctx: ModuleContext) -> None:
        from . import flow, models  # noqa: F401 – Tabellen und Audit-Anmeldung
        from .api import router
        from .search import search
        from .settings import ProduktionSettings

        ctx.add_router(router)  # /api/produktion/…
        # Material offener Aufträge im Lager reservieren (seit 0.48)
        from auvo_erp_lager.public import register_reservation_source

        from .service import reservations

        register_reservation_source("produktion", reservations)
        ctx.add_settings(ProduktionSettings)
        ctx.add_number_range("auftrag", "Produktionsaufträge", "P{jahr}{nr:05}")
        ctx.add_permission("produktion.read", "Produktion ansehen")
        ctx.add_permission(
            "produktion.write",
            "Produktion bearbeiten",
            description="Stücklisten und Produktionsaufträge anlegen und ändern",
        )
        ctx.add_permission(
            "produktion.complete",
            "Fertigmeldung buchen",
            description="Fertigmeldung mit Lagerbuchung und Storno von Fertigmeldungen",
        )
        ctx.add_search(
            "order",
            "Produktionsaufträge",
            search,
            permission="produktion.read",
            list_path="/produktion",
            order=110,
        )
        ctx.add_flow_kind(
            "order", flow.load, permission="produktion.read", group="production", order=210
        )
        ctx.add_flow_links(up=flow.up, down=flow.down)
        ctx.add_menu_item(
            "Produktion",
            "/produktion",
            icon="factory",
            order=210,
            permission="produktion.read",
            group="produktion",
        )
        for label, path, icon, order in (
            ("Stücklisten", "/produktion/stuecklisten", "grid", 211),
            ("Materialmangel", "/produktion/mangel", "check", 212),
        ):
            ctx.add_menu_item(
                label,
                path,
                icon=icon,
                order=order,
                permission="produktion.read",
                group="produktion",
                parent="/produktion",
            )
