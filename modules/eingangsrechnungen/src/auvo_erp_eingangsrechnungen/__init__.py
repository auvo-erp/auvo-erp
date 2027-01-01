"""Modul Eingangsrechnungen: Rechnungen und Gutschriften von Lieferanten erfassen, mit der
Belegdatei buchen (danach unveränderbar, GoBD) und bezahlen.

Seit 0.9 mit Rechnungsimport (Upload und Postfach, Unterpaket `intake`; vorher eigenes Modul).
Grundlage für die Bank (ordnet Ausgänge zu) und die EÜR.
Andere Module nutzen es nur über `auvo_erp_eingangsrechnungen.public`.
"""

from datetime import timedelta
from pathlib import Path

from auvo_erp.modules import AuvoModule, ModuleContext, ModuleManifest

__version__ = "0.102.0"
MODULE_ID = "eingangsrechnungen"


class EingangsrechnungenModul(AuvoModule):
    manifest = ModuleManifest(
        id=MODULE_ID,
        name="Eingangsrechnungen",
        version=__version__,
        core="==0.102.0",
        # Rechnungsimport ist seit 0.9 Teil der Eingangsrechnungen (Kern 0.36: Umzug beim Migrieren)
        replaces=["rechnungsimport"],
        replace_permissions={"rechnungsimport": "eingangsrechnungen.import"},
        replace_settings={
            "rechnungsimport.fetch_enabled": "import_fetch_enabled",
            "rechnungsimport.imap_host": "import_imap_host",
            "rechnungsimport.imap_port": "import_imap_port",
            "rechnungsimport.imap_user": "import_imap_user",
            "rechnungsimport.imap_password": "import_imap_password",
            "rechnungsimport.folder_inbox": "import_folder_inbox",
            "rechnungsimport.folder_done": "import_folder_done",
            "rechnungsimport.folder_no_invoice": "import_folder_no_invoice",
            "rechnungsimport.retention_months": "import_retention_months",
        },
        replace_paths={"/rechnungsimport": "/eingangsrechnungen/import"},
        author="AuVo ERP",
        description="Lieferantenrechnungen einlesen (Upload, Postfach, E-Rechnung), erfassen, "
        "buchen und bezahlen",
    )
    migrations = Path(__file__).parent / "migrations"
    frontend = Path(__file__).parent / "frontend"

    def register(self, ctx: ModuleContext) -> None:
        from . import flow, models  # noqa: F401 – Tabellen und Audit-Anmeldung
        from .api import router
        from .intake import models as intake_models  # noqa: F401 – Tabelle des Imports
        from .intake.api import router as intake_router
        from .intake.inbox import router as inbox_router
        from .intake.mailbox import postfach
        from .intake.service import purge
        from .models import PurchaseInvoice
        from .privacy import collect, erase
        from .receipts import router as receipts_router
        from .search import search
        from .settings import PurchaseSettings
        from .transfers import router as transfers_router

        ctx.add_privacy(
            "belege",
            "Eingangsrechnungen",
            collect,
            erase=erase,
            order=30,
            activity=(PurchaseInvoice.party_id, PurchaseInvoice.invoice_date),
        )
        ctx.add_processing(
            "eingangsrechnungen",
            "Eingangsrechnungen",
            purpose="Rechnungen von Lieferanten prüfen, bezahlen und buchen",
            persons="Lieferanten und ihre Ansprechpartner",
            data="Name, Anschrift, Bankverbindung, Leistungen, Beträge",
            legal="gesetzliche Pflicht (Art. 6 Abs. 1 Buchst. c DSGVO, § 147 AO)",
            recipients="Bank, Finanzamt, Steuerberatung falls beauftragt",
            retention="{document} Jahre ab Ende des Kalenderjahres",
            order=30,
        )
        ctx.add_router(router)  # /api/eingangsrechnungen/…
        ctx.add_router(inbox_router)  # /api/eingangsrechnungen/import/inbox/… (seit 0.77)
        ctx.add_router(intake_router)  # /api/eingangsrechnungen/import/…
        ctx.add_router(transfers_router)  # /api/eingangsrechnungen/transfers/… (seit 0.56)
        ctx.add_router(receipts_router)  # /api/eingangsrechnungen/receipts/… (seit 0.66)
        ctx.add_settings(PurchaseSettings)
        ctx.add_number_range("beleg", "Eingangsrechnungen (Belegnummer)", "ER{jahr}-{nr:05}")
        ctx.add_permission("eingangsrechnungen.read", "Eingangsrechnungen ansehen")
        ctx.add_permission(
            "eingangsrechnungen.write",
            "Eingangsrechnungen erfassen",
            description="Erfassen, Belegdatei hochladen, buchen, stornieren",
        )
        ctx.add_permission(
            "eingangsrechnungen.pay",
            "Eingangsrechnungen bezahlen",
            description="Zahlungen und Verrechnungen erfassen und entfernen, Überweisungen "
            "vorbereiten (GiroCode)",
            mfa=True,
        )
        ctx.add_search(
            "invoice",
            "Eingangsrechnungen",
            search,
            permission="eingangsrechnungen.read",
            list_path="/eingangsrechnungen",
            order=70,
        )
        ctx.add_flow_kind(
            "invoice",
            flow.load,
            permission="eingangsrechnungen.read",
            group="purchase",
            order=130,
            step="Rechnung",
        )
        ctx.add_flow_kind(
            "payment",
            flow.load_payments,
            permission="eingangsrechnungen.read",
            group="purchase",
            order=140,
            step="Zahlung",
            pays=flow.KIND,
        )
        ctx.add_flow_links(up=flow.up, down=flow.down)
        ctx.add_open_end(
            "draft",
            "Eingangsrechnung liegt seit über einer Woche als Entwurf",
            flow.old_drafts,
            kind=flow.KIND,
            permission="eingangsrechnungen.read",
            order=60,
        )
        ctx.add_open_end(
            "import",
            "Datei im Rechnungsimport noch ungeklärt",
            flow.unclear_imports,
            kind=flow.IMPORT,
            permission="eingangsrechnungen.import.read",
            order=61,
        )
        ctx.add_menu_item(
            "Eingangsrechnungen",
            "/eingangsrechnungen",
            icon="purchase",
            order=335,
            permission="eingangsrechnungen.read",
            group="einkauf",
        )
        # Kassenbons mit Foto (seit 0.66)
        ctx.add_menu_item(
            "Kleinbelege",
            "/eingangsrechnungen/kleinbelege",
            icon="invoice",
            order=337,
            permission="eingangsrechnungen.write",
            group="einkauf",
            parent="/eingangsrechnungen",
        )
        # Unterpunkt (Kern 0.39) statt Tab auf der Liste (seit 0.12)
        ctx.add_menu_item(
            "Import",
            "/eingangsrechnungen/import",
            icon="inbox",
            order=336,
            permission="eingangsrechnungen.import.read",
            group="einkauf",
            parent="/eingangsrechnungen",
        )
        # Überweisungen vorbereiten (seit 0.56) gehören zu den Finanzen
        ctx.add_menu_item(
            "Überweisungen",
            "/eingangsrechnungen/ueberweisungen",
            icon="qr",
            order=334,
            permission="eingangsrechnungen.read",
            group="finanzen",
        )
        ctx.add_permission("eingangsrechnungen.import.read", "Rechnungsimport ansehen")
        ctx.add_permission(
            "eingangsrechnungen.import.write",
            "Rechnungen importieren",
            description="Dateien hochladen, als Entwurf übernehmen, entfernen "
            "(Entwürfe anlegen braucht zusätzlich „Eingangsrechnungen erfassen“)",
        )
        ctx.add_job(
            "postfach",
            "Postfach abholen",
            postfach,
            every=timedelta(minutes=5),
            timeout=timedelta(minutes=10),
        )
        ctx.add_purge("dateien", "Nicht übernommene Dateien", purge)
