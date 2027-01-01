"""Modul Märkte: Verkäufe am Marktstand aus PayPal POS (früher Zettle/iZettle) übernehmen.

Kassiert wird nur in der App von PayPal, bar und mit Karte; sie ist die Kasse und bringt die TSE
mit. Das ERP nimmt am Stand kein Geld ein, sondern holt die fertigen Verkäufe über die API.
"""

from pathlib import Path

from auvo_erp.modules import AuvoModule, ModuleContext, ModuleManifest

__version__ = "0.101.0"
MODULE_ID = "maerkte"


class MaerkteModul(AuvoModule):
    manifest = ModuleManifest(
        id=MODULE_ID,
        name="Märkte",
        version=__version__,
        core="==0.101.0",
        depends=["artikel"],
        author="AuVo ERP",
        description="Marktstand: Sortiment und Preise in PayPal POS (Zettle) übertragen, "
        "Verkäufe übernehmen, Kasse abgleichen, Lager und EÜR",
    )
    migrations = Path(__file__).parent / "migrations"
    frontend = Path(__file__).parent / "frontend"

    def register(self, ctx: ModuleContext) -> None:
        from . import models, printing  # noqa: F401 – Tabellen und Audit-Anmeldung
        from .api import router
        from .settings import MaerkteSettings

        ctx.add_processing(
            MODULE_ID,
            "Verkäufe am Marktstand",
            purpose="Verkäufe abrechnen und Bestand führen",
            persons="Käufer (ohne Namen)",
            data="Zeitpunkt, Artikel, Betrag, Zahlungsart, Beschreibung am Verkauf",
            legal="Vertrag und gesetzliche Aufbewahrung (Art. 6 Abs. 1 Buchst. b und c DSGVO)",
            recipients="PayPal als Anbieter der Kasse und der Kartenzahlung",
            retention="{document} Jahre ab Ende des Kalenderjahres",
            order=64,
        )
        printing.register(ctx)
        ctx.add_router(router)  # /api/maerkte/…
        ctx.add_settings(MaerkteSettings)  # Felder des Bestellzettels (seit 0.91)
        ctx.add_permission("maerkte.read", "Märkte ansehen")
        ctx.add_permission(
            "maerkte.write",
            "Märkte bearbeiten",
            description="Märkte anlegen, Artikel in die App übertragen, Verkäufe holen und "
            "zuordnen, Kasse abgleichen, vom Lager abbuchen, PayPal POS verbinden",
        )
        ctx.add_menu_item(
            "Märkte",
            "/maerkte",
            icon="shop",
            order=390,
            permission="maerkte.read",
            group="verkauf",
        )
        ctx.add_menu_item(
            "PayPal POS",
            "/maerkte/verbindung",
            icon="swap",
            order=391,
            permission="maerkte.write",
            group="verkauf",
            parent="/maerkte",
        )
