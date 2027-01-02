"""Modul Rechnungen: Rechnungen, Abschlags- und Schlussrechnungen, Storno; Festschreiben nach
GoBD (lückenlose Nummer, PDF mit Prüfsumme, danach unveränderbar), Zahlungen, Versand per Mail,
Mahnwesen und E-Rechnung (ZUGFeRD 2.5 im PDF/A-3, XRechnung 3.0.2, geprüft mit dem
KoSIT-Validator; seit 0.11, vorher eigenes Modul „erechnung“).

Andere Module (E-Rechnung, Mahnwesen, Dolibarr-Import) nutzen Rechnungen nur über
`auvo_erp_rechnungen.public`.
"""

from pathlib import Path

from auvo_erp.modules import AuvoModule, ModuleContext, ModuleManifest

__version__ = "0.103.0"


class RechnungenModul(AuvoModule):
    manifest = ModuleManifest(
        id="rechnungen",
        name="Rechnungen",
        version=__version__,
        core="==0.103.0",
        depends=["artikel", "auftraege"],
        # E-Rechnung ist seit 0.11 Teil der Rechnungen (Kern 0.36: Umzug beim Migrieren)
        replaces=["erechnung"],
        replace_settings={
            "erechnung.strict": "einvoice_strict",
            "erechnung.contact_name": "einvoice_contact_name",
            "erechnung.contact_phone": "einvoice_contact_phone",
            "erechnung.contact_email": "einvoice_contact_email",
        },
        replace_paths={"/erechnung": "/rechnungen/erechnung"},
        author="AuVo ERP",
        description="Rechnungen, Abschläge, Schlussrechnung, Storno, Zahlungen (GoBD), Mahnwesen, "
        "E-Rechnung (ZUGFeRD, XRechnung)",
    )
    migrations = Path(__file__).parent / "migrations"
    frontend = Path(__file__).parent / "frontend"

    def register(self, ctx: ModuleContext) -> None:
        from . import flow, models, portal  # noqa: F401 – Tabellen und Audit-Anmeldung
        from .api import router
        from .dunning_api import router as dunning_router
        from .einvoice.api import router as einvoice_router
        from .einvoice.service import ERechnungHaken
        from .hooks import register_seal_hook
        from .models import Invoice
        from .party_documents import party_documents
        from .privacy import collect, erase
        from .proofs import router as proofs_router
        from .search import search, search_dunnings
        from .settings import RechnungenEinstellungen
        from .template import (
            DUNNING_ROWS,
            DUNNING_VARIABLES,
            ROWS,
            VARIABLES,
            dunning_template,
            invoice_template,
        )

        ctx.add_privacy(
            "rechnungen",
            "Rechnungen und Mahnungen",
            collect,
            erase=erase,
            order=20,
            activity=(Invoice.party_id, Invoice.invoice_date),
        )
        ctx.add_processing(
            "rechnungen",
            "Rechnungen und Mahnwesen",
            purpose="Leistungen abrechnen, Zahlungen verfolgen",
            persons="Kunden und ihre Ansprechpartner",
            data="Name, Anschrift, Leistungen, Beträge, Zahlungen, Mahnungen",
            legal="gesetzliche Pflicht (Art. 6 Abs. 1 Buchst. c DSGVO, § 147 AO)",
            recipients="Finanzamt, Steuerberatung falls beauftragt",
            retention="{document} Jahre ab Ende des Kalenderjahres",
            order=20,
        )
        ctx.add_router(router)  # /api/rechnungen/…
        ctx.add_router(dunning_router)
        ctx.add_router(proofs_router)
        ctx.add_router(einvoice_router)  # /api/rechnungen/einvoice/…
        register_seal_hook("rechnungen", ERechnungHaken())
        ctx.add_settings(RechnungenEinstellungen)
        ctx.add_permission("rechnungen.read", "Rechnungen ansehen")
        ctx.add_permission(
            "rechnungen.write",
            "Rechnungen bearbeiten",
            description="Entwürfe anlegen, festschreiben und versenden; Textbausteine",
        )
        ctx.add_permission(
            "rechnungen.payments",
            "Zahlungen erfassen",
            description="Zahlungseingänge eintragen und löschen",
        )
        ctx.add_permission(
            "rechnungen.cancel",
            "Rechnungen stornieren",
            description="Storno-Beleg zu einer festgeschriebenen Rechnung",
            mfa=True,
        )
        ctx.add_permission(
            "rechnungen.dunning",
            "Mahnwesen",
            description="Mahnlauf, Mahnungen ausstellen, senden und stornieren, Mahnsperre, "
            "Mahnstufen und Basiszinssatz",
        )
        ctx.add_permission(
            "rechnungen.erechnung.read",
            "E-Rechnung: Stand ansehen",
            description="Prüfdienst und Beispielrechnung (die eigenen Firmendaten prüfen)",
        )
        ctx.add_number_range("rechnung", "Rechnungen", "R{jahr}{nr:05}", start=1)
        ctx.add_number_range("mahnung", "Mahnungen", "M{jahr}{nr:05}", start=1)
        ctx.add_field_entity("invoice", "Rechnung")
        ctx.add_document_kind(
            "rechnung",
            "Rechnung",
            variables=VARIABLES,
            rows=ROWS,
            default_template=invoice_template,
        )
        ctx.add_document_kind(
            "mahnung",
            "Mahnung",
            variables=DUNNING_VARIABLES,
            rows=DUNNING_ROWS,
            default_template=dunning_template,
        )
        ctx.add_search(
            "invoice",
            "Rechnungen",
            search,
            permission="rechnungen.read",
            list_path="/rechnungen",
            order=50,
        )
        ctx.add_search(
            "dunning",
            "Mahnungen",
            search_dunnings,
            permission="rechnungen.read",
            list_path="/rechnungen/mahnungen",
            order=60,
        )
        ctx.add_party_documents("invoices", party_documents, permission="rechnungen.read")
        ctx.add_flow_kind(
            "invoice",
            flow.load,
            permission="rechnungen.read",
            group="sales",
            order=40,
            step="Rechnung",
            action=flow.invoice_action,
            action_permission="rechnungen.write",
        )
        ctx.add_flow_kind(
            "dunning",
            flow.load_dunnings,
            permission="rechnungen.read",
            group="sales",
            order=50,
        )
        ctx.add_flow_kind(
            "payment",
            flow.load_payments,
            permission="rechnungen.read",
            group="sales",
            order=60,
            step="Zahlung",
            pays=flow.KIND,
        )
        ctx.add_flow_links(up=flow.up, down=flow.down)
        if portal.portal_installed():
            from auvo_erp_portal.public import register_kind

            register_kind(portal.KIND, portal.InvoiceHandler())

        ctx.add_open_end(
            "draft",
            "Rechnung liegt seit über einer Woche als Entwurf",
            flow.old_drafts,
            kind=flow.KIND,
            permission="rechnungen.read",
            order=30,
        )
        ctx.add_menu_item(
            "Rechnungen",
            "/rechnungen",
            icon="invoice",
            order=330,
            permission="rechnungen.read",
            group="verkauf",
        )
        # Unterpunkte (Kern 0.39), statt Tabs auf den Listenseiten (seit 0.13)
        for label, path, icon, order, permission in (
            ("Mahnungen", "/rechnungen/mahnungen", "hand", 331, "rechnungen.read"),
            ("Mahnstufen", "/rechnungen/mahnstufen", "sliders", 332, "rechnungen.read"),
            ("Textbausteine", "/rechnungen/textbausteine", "book", 333, "rechnungen.read"),
            ("E-Rechnung", "/rechnungen/erechnung", "check", 334, "rechnungen.erechnung.read"),
        ):
            ctx.add_menu_item(
                label,
                path,
                icon=icon,
                order=order,
                permission=permission,
                group="verkauf",
                parent="/rechnungen",
            )
