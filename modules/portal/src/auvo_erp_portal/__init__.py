"""Modul Kundenportal: Kunden öffnen einen einzelnen Vorgang über einen Link und antworten.

Die Vorgänge selbst (z. B. Freigaben) gehören anderen Modulen; sie melden sich über
`auvo_erp_portal.public` an. Hier liegen nur die Links und die öffentlichen Routen, die im
eigenen Prozess `auvo_erp.portal` laufen.
"""

from pathlib import Path

from auvo_erp.modules import AuvoModule, ModuleContext, ModuleManifest

__version__ = "0.103.0"
MODULE_ID = "portal"


class PortalModul(AuvoModule):
    manifest = ModuleManifest(
        id=MODULE_ID,
        name="Kundenportal",
        version=__version__,
        core="==0.103.0",
        author="AuVo ERP",
        description="Kunden antworten online über einen Link aus der Mail, z. B. Freigaben",
    )
    migrations = Path(__file__).parent / "migrations"
    frontend = Path(__file__).parent / "frontend"

    def register(self, ctx: ModuleContext) -> None:
        from . import accounts, links, withdrawals
        from .account_api import router as account_router
        from .admin import router as admin_router
        from .api import router
        from .privacy import collect, erase
        from .settings import PortalSettings

        ctx.add_portal_router(router)  # nur im Prozess auvo_erp.portal
        ctx.add_portal_router(account_router)
        ctx.add_router(admin_router)
        ctx.add_settings(PortalSettings)
        ctx.add_permission(
            "portal.read", "Kundenportal: Rechtstexte, Widerrufe und Zugänge ansehen"
        )
        ctx.add_permission(
            "portal.write",
            "Kundenportal: Rechtstexte hinterlegen, Widerrufe bearbeiten, Kunden freischalten",
        )
        ctx.add_menu_item(
            "Kundenportal",
            "/portal",
            icon="document",
            order=390,
            permission="portal.read",
            group="verkauf",
            count=withdrawals.count_open,
        )
        ctx.add_open_end(
            "withdrawal",
            "Widerruf noch nicht bearbeitet",
            withdrawals.unhandled,
            kind=withdrawals.KIND,
            permission="portal.read",
            order=1,
        )
        ctx.add_purge("withdrawals", "Widerrufe von Kunden", withdrawals.purge)
        ctx.add_purge("logins", "Abgelaufene Anmeldungen im Kundenportal", accounts.purge)
        ctx.add_purge("links", "Abgelaufene Portal-Links", links.purge)
        ctx.add_privacy("links", "Links ins Kundenportal", collect, erase=erase, order=62)
        ctx.add_privacy(
            "withdrawals", "Widerrufe", withdrawals.collect, erase=withdrawals.erase, order=63
        )
        ctx.add_privacy(
            "access", "Zugang zum Kundenportal", accounts.collect, erase=accounts.erase, order=61
        )
        ctx.add_processing(
            "portal",
            "Kundenportal",
            purpose="Freigaben und Antworten entgegennehmen, Kunden ihre Belege zeigen",
            persons="Kunden und ihre Ansprechpartner",
            data="E-Mail-Adresse, Zeitpunkt des Aufrufs, Name und Antwort, IP-Adresse, Widerrufe, "
            "Anmeldungen",
            legal="Vertrag und vorvertragliche Schritte (Art. 6 Abs. 1 Buchst. b DSGVO)",
            recipients="keine",
            retention="Links 90 Tage nach Ablauf, Antworten mit Vorgang, Widerrufe {letter} Jahre",
            order=62,
        )
