"""Modul Bank: Kontoauszüge (CAMT.052/053) einlesen, Eingänge den Rechnungen und (seit 0.4)
Ausgänge den Eingangsrechnungen zuordnen, Buchungen ohne Beleg kontieren, Umbuchungen zwischen
eigenen Konten, auch von einem gemischt genutzten Konto: Private Buchungen werden nicht
gespeichert.

Übertragen aus dem Dolibarr-Modul AuVo Bankimport. Rechnungen nutzt es nur über
`auvo_erp_rechnungen.public`, Eingangsrechnungen und Konten (beide optional) über deren
`public`. Für andere Module: `auvo_erp_bank.public`.
"""

from datetime import timedelta
from pathlib import Path

from auvo_erp.modules import AuvoModule, ModuleContext, ModuleManifest

__version__ = "0.100.1"


class BankModul(AuvoModule):
    manifest = ModuleManifest(
        id="bank",
        name="Bank",
        version=__version__,
        core="==0.100.1",
        depends=["rechnungen"],
        author="AuVo ERP",
        description="Kontoauszüge und PayPal einlesen oder abrufen, Zahlungen den Belegen "
        "zuordnen, ohne Beleg kontieren",
    )
    migrations = Path(__file__).parent / "migrations"
    frontend = Path(__file__).parent / "frontend"

    def register(self, ctx: ModuleContext) -> None:
        from . import (
            models,  # noqa: F401 – Tabellen und Audit-Anmeldung
            service,
        )
        from .api import router
        from .privacy import collect, erase
        from .settings import BankEinstellungen

        ctx.add_privacy("buchungen", "Kontobuchungen", collect, erase=erase, order=40)
        ctx.add_processing(
            "bank",
            "Kontoauszüge und Zahlungen",
            purpose="Zahlungen Rechnungen zuordnen, Rechnungen überweisen, Buchführung",
            persons="Kunden, Lieferanten und andere Zahlungspartner",
            data="Name, IBAN, Betrag, Verwendungszweck",
            legal="gesetzliche Pflicht (Art. 6 Abs. 1 Buchst. c DSGVO, § 147 AO)",
            recipients="Bank, Finanzamt",
            retention="{document} Jahre ab Ende des Kalenderjahres",
            order=40,
        )
        ctx.add_router(router)  # /api/bank/…
        ctx.add_settings(BankEinstellungen)
        ctx.add_purge("lines", "Bankbuchungen", service.purge)  # Frist in den Einstellungen
        # PayPal über die API (seit 0.45), nur wenn in den Einstellungen eingerichtet
        ctx.add_job("paypal", "PayPal abrufen", service.paypal_job, every=timedelta(hours=1))
        ctx.add_permission("bank.read", "Bankbuchungen ansehen")
        ctx.add_permission(
            "bank.import",
            "Kontoauszüge einlesen",
            description="Auszüge hochladen, Buchungen zuordnen, kontieren, als privat markieren",
        )
        ctx.add_permission(
            "bank.manage",
            "Bankkonten und Regeln",
            description="Konten anlegen und archivieren, Regeln für die Einordnung",
            mfa=True,
        )
        ctx.add_permission(
            "bank.pay",
            "Überweisen über FinTS",
            description="Vorbereitete Überweisungen aus den Eingangsrechnungen an die Bank senden; "
            "braucht zusätzlich „Zahlungen“ bei den Eingangsrechnungen",
            mfa=True,
        )
        ctx.add_menu_item(
            "Bank", "/bank", icon="bank", order=330, permission="bank.read", group="finanzen"
        )
        # Unterpunkte (Kern 0.39) statt Tabs; „Bank“ selbst zeigt die offenen Buchungen (seit 0.8)
        for label, path, icon, order in (
            ("Erledigt", "/bank/erledigt", "check", 331),
            ("Konten", "/bank/konten", "bank", 332),
            ("Regeln", "/bank/regeln", "sliders", 333),
        ):
            ctx.add_menu_item(
                label,
                path,
                icon=icon,
                order=order,
                permission="bank.read",
                group="finanzen",
                parent="/bank",
            )
