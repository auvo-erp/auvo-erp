"""Modul Artikel: Produkte und Leistungen mit Bruttopreisen, Staffelpreisen, Varianten
(Merkmale mit Aufpreisen, Generator), Warengruppen, Bildern und eigenen Feldern.

Andere Module nutzen Artikel nur über `auvo_erp_artikel.public`.
"""

from pathlib import Path

from auvo_erp.modules import AuvoModule, ModuleContext, ModuleManifest

__version__ = "0.101.0"


class ArtikelModul(AuvoModule):
    manifest = ModuleManifest(
        id="artikel",
        name="Artikel",
        version=__version__,
        core="==0.101.0",
        author="AuVo ERP",
        description="Produkte und Leistungen, Staffelpreise, Varianten, Bilder, Lieferantenartikel",
    )
    migrations = Path(__file__).parent / "migrations"
    frontend = Path(__file__).parent / "frontend"

    def register(self, ctx: ModuleContext) -> None:
        from . import models  # noqa: F401 – Tabellen und Audit-Anmeldung
        from .api import router
        from .privacy import collect, erase
        from .search import search_products, search_services
        from .table_import import OPTIONS, item_columns, run_items

        ctx.add_privacy("lieferant", "Artikel des Lieferanten", collect, erase=erase, order=36)
        ctx.add_router(router)  # /api/artikel/…
        ctx.add_permission("artikel.read", "Artikel ansehen")
        ctx.add_permission(
            "artikel.write",
            "Artikel bearbeiten",
            description=(
                "Artikel, Preise, Varianten, Bilder, Warengruppen, Hersteller, Merkmale und"
                " Lieferantenartikel"
            ),
        )
        ctx.add_number_range("artikel", "Artikel", "{nr:05}", start=10001)
        ctx.add_field_entity("item", "Artikel")
        ctx.add_import(
            "item",
            "Artikel und Leistungen",
            columns=item_columns,
            run=run_items,
            permission="artikel.write",
            options=OPTIONS,
            description="Mit Preisen, Gruppe, Hersteller und Lieferant. Varianten nennen in einer "
            "Spalte die Nummer des Grundartikels und haben je Merkmal eine Spalte.",
            order=20,
        )
        ctx.add_search(
            "product",
            "Artikel",
            search_products,
            permission="artikel.read",
            list_path="/artikel",
            order=80,
        )
        ctx.add_search(
            "service",
            "Dienstleistungen",
            search_services,
            permission="artikel.read",
            list_path="/artikel/leistungen",
            order=90,
        )
        # „lager“ = Warenwirtschaft (Kern ab 0.38); Unterpunkte mit `parent` seit Kern 0.39
        items, services = "/artikel", "/artikel/leistungen"
        menu = [
            ("Artikel", items, "stock", None),
            ("Warengruppen", f"{items}/warengruppen", "tag", items),
            ("Hersteller", f"{items}/hersteller", "factory", items),
            ("Merkmale", f"{items}/merkmale", "sliders", items),
            ("Dienstleistungen", services, "hand", None),
            ("Dienstleistungsgruppen", f"{services}/gruppen", "tag", services),
            ("Merkmale", f"{services}/merkmale", "sliders", services),
        ]
        for order, (label, path, icon, parent) in enumerate(menu, start=200):
            ctx.add_menu_item(
                label,
                path,
                icon=icon,
                order=order,
                permission="artikel.read",
                group="lager",
                parent=parent,
            )
