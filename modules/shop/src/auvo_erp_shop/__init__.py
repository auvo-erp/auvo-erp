"""Modul Shop: Abgleich mit Shopware 6 (PrestaShop und Shopify vorläufig).

Das ERP führt die Artikel: freigegebene Artikel mit Varianten legt der Abgleich im Shop an und
pflegt sie, dazu den verfügbaren Bestand. Bestellungen werden zu Aufträgen (mit Kunden),
vollständige werden bestätigt; erledigte Aufträge meldet das ERP an den Shop. Der Abgleich
läuft im Worker alle 15 Minuten und jederzeit per Knopf.
"""

from datetime import timedelta
from pathlib import Path

from auvo_erp.modules import AuvoModule, ModuleContext, ModuleManifest

__version__ = "0.102.1"


class ShopModul(AuvoModule):
    manifest = ModuleManifest(
        id="shop",
        name="Shop",
        version=__version__,
        core="==0.102.1",
        depends=["artikel", "auftraege", "lager"],
        author="AuVo ERP",
        description="Shop anbinden (Shopware 6): Artikel mit Varianten und Bestand aus dem "
        "ERP, Bestellungen als Aufträge, Status zurück an den Shop",
    )
    migrations = Path(__file__).parent / "migrations"
    frontend = Path(__file__).parent / "frontend"

    def register(self, ctx: ModuleContext) -> None:
        from . import cleanup, models  # noqa: F401 – Tabellen und Audit-Anmeldung
        from .api import router
        from .privacy import collect, erase
        from .service import sync_job
        from .settings import ShopSettings

        ctx.add_privacy("bestellungen", "Shop", collect, erase=erase, order=10)
        ctx.add_processing(
            "shop",
            "Bestellungen aus dem Online-Shop",
            purpose="Bestellungen übernehmen und ausführen",
            persons="Kunden des Shops",
            data="Name, Anschrift, E-Mail-Adresse, bestellte Artikel",
            legal="Vertrag und vorvertragliche Schritte (Art. 6 Abs. 1 Buchst. b DSGVO)",
            recipients="Anbieter des Shops und der Zahlungsdienste",
            retention="{letter} Jahre ab Ende des Kalenderjahres",
            order=10,
        )
        ctx.add_router(router)  # /api/shop/…
        ctx.add_settings(ShopSettings)
        ctx.add_job(
            "abgleich",
            "Shop abgleichen",
            sync_job,
            every=timedelta(minutes=15),
            timeout=timedelta(minutes=30),
        )
        ctx.add_command(
            "remove-test-order",
            "Testbestellung mit Auftrag, Lagerbewegungen und neuem Kunden wieder entfernen",
            cleanup.command,
            configure=cleanup.configure,
            owner=True,  # Lagerbewegungen sind für die App gesperrt
        )
        ctx.add_permission("shop.read", "Shop-Verbindungen ansehen")
        ctx.add_permission(
            "shop.write",
            "Shop-Verbindungen verwalten",
            description="Verbindungen anlegen, testen, Abgleich auslösen",
        )
        ctx.add_menu_item(
            "Shop", "/shop", icon="shop", order=380, permission="shop.read", group="verkauf"
        )
        for label, path, icon, order in (
            ("Bestellungen", "/shop/bestellungen", "invoice", 381),
            ("Artikel im Shop", "/shop/artikel", "tag", 382),
            ("Kategorien", "/shop/kategorien", "grid", 383),
        ):
            ctx.add_menu_item(
                label,
                path,
                icon=icon,
                order=order,
                permission="shop.read",
                group="verkauf",
                parent="/shop",
            )
