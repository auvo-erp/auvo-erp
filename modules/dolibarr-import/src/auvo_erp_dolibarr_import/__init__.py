"""Modul Dolibarr-Import: übernimmt Kunden, Lieferanten, Ansprechpartner, Zusatzfelder, Artikel
und Kundenrechnungen aus einer Dolibarr-Datenbank (MariaDB, nur lesend).

Jeder Schritt hat einen Probelauf (derselbe Lauf, am Ende zurückgerollt) mit Bericht. Wiederholbar:
übernommene Datensätze tragen ihre Dolibarr-ID. Nach der Umstellung lässt sich das Modul
abschalten (`AUVO_DISABLED_MODULES=dolibarr`).

Geschrieben wird nur über `auvo_erp.core_api` und die `public`-Schnittstellen der Module.
"""

from pathlib import Path

from auvo_erp.modules import AuvoModule, ModuleContext, ModuleManifest

__version__ = "0.102.1"


class DolibarrImportModul(AuvoModule):
    manifest = ModuleManifest(
        id="dolibarr",
        name="Dolibarr-Import",
        version=__version__,
        core="==0.102.1",
        depends=["artikel", "rechnungen"],
        author="AuVo ERP",
        description="Kunden, Artikel und Rechnungen aus Dolibarr übernehmen",
    )
    frontend = Path(__file__).parent / "frontend"

    def register(self, ctx: ModuleContext) -> None:
        from .api import router

        ctx.add_router(router)  # /api/dolibarr/…
        ctx.add_permission(
            "dolibarr.import",
            "Dolibarr-Import",
            description="Verbindung prüfen, Probeläufe und Übernahme aus Dolibarr",
            mfa=True,
        )
        ctx.add_menu_item(
            "Dolibarr-Import",
            "/dolibarr",
            icon="grid",
            order=900,
            permission="dolibarr.import",
            group="system",
        )
