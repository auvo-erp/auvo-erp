"""Modul Bestellungen: Bestellungen an Lieferanten vom Bedarf bis zum Wareneingang.

Bestellt wird meist im Webshop des Lieferanten (Liste mit Artikelnummern und Mengen zum Kopieren
oder als CSV), sonst per Mail mit PDF. Lager (Bedarf, Wareneingang) und Aufträge (Ware zum
Auftrag) sind optional und werden nur über ihre `public`-Schnittstelle genutzt.
"""

from pathlib import Path

from auvo_erp.modules import AuvoModule, ModuleContext, ModuleManifest

__version__ = "0.101.0"
MODULE_ID = "bestellungen"


class BestellungenModul(AuvoModule):
    manifest = ModuleManifest(
        id=MODULE_ID,
        name="Bestellungen",
        version=__version__,
        core="==0.101.0",
        depends=["artikel"],
        author="AuVo ERP",
        description="Bestellungen an Lieferanten: Bedarf, Webshop-Liste, Mail mit PDF, "
        "Wareneingang und offene Lieferungen",
    )
    migrations = Path(__file__).parent / "migrations"
    frontend = Path(__file__).parent / "frontend"

    def register(self, ctx: ModuleContext) -> None:
        from . import flow, invoices, models, service, stock  # noqa: F401 – Tabellen und Audit-Anmeldung
        from .api import router
        from .models import PurchaseOrder
        from .privacy import collect, erase
        from .search import search
        from .settings import BestellungenSettings
        from .template import (
            ROWS,
            VARIABLES,
            order_template,
            order_template_without_prices,
        )

        ctx.add_privacy(
            "bestellungen",
            "Bestellungen",
            collect,
            erase=erase,
            order=34,
            activity=(PurchaseOrder.party_id, PurchaseOrder.order_date),
        )
        ctx.add_processing(
            "bestellungen",
            "Bei Lieferanten bestellen",
            purpose="Ware und Leistungen einkaufen",
            persons="Lieferanten und ihre Ansprechpartner",
            data="Name, Anschrift, E-Mail-Adresse, bestellte Ware",
            legal="Vertrag und vorvertragliche Schritte (Art. 6 Abs. 1 Buchst. b DSGVO)",
            recipients="keine",
            retention="{letter} Jahre ab Ende des Kalenderjahres",
            order=34,
        )
        ctx.add_router(router)  # /api/bestellungen/…
        ctx.add_settings(BestellungenSettings)
        ctx.add_permission("bestellungen.read", "Bestellungen ansehen")
        ctx.add_permission(
            "bestellungen.write",
            "Bestellungen bearbeiten",
            description="Bestellungen anlegen, abschicken, abschließen und stornieren",
        )
        ctx.add_number_range("bestellung", "Bestellungen", "BE{jahr}{nr:05}")
        ctx.add_document_kind(
            "bestellung",
            "Bestellung",
            variables=VARIABLES,
            rows=ROWS,
            default_template=order_template,
        )
        ctx.add_document_kind(
            "bestellung_ohne_preise",
            "Bestellung ohne Preise",
            variables=VARIABLES,
            rows=ROWS,
            default_template=order_template_without_prices,
        )
        ctx.add_search(
            "purchase_order",
            "Bestellungen",
            search,
            permission="bestellungen.read",
            list_path="/bestellungen",
            order=68,
        )
        ctx.add_flow_kind(
            "order",
            flow.load,
            permission="bestellungen.read",
            group="purchase",
            order=110,
            step="Bestellung",
            expected=lambda _flow: False,  # nicht jede Rechnung hat eine Bestellung
        )
        ctx.add_flow_links(up=flow.up, down=flow.down)
        ctx.add_open_end(
            "draft",
            "Bestellung liegt seit über einer Woche als Entwurf",
            flow.old_drafts,
            kind=flow.KIND,
            permission="bestellungen.read",
            order=35,
        )

        ctx.add_open_end(
            "invoice",
            "Ware ist da, aber die Lieferantenrechnung fehlt",
            flow.without_invoice,
            kind=flow.KIND,
            permission="bestellungen.read",
            order=40,
        )
        ctx.add_menu_item(
            "Bestellungen",
            "/bestellungen",
            icon="shop",
            order=330,
            permission="bestellungen.read",
            group="einkauf",
            count=service.overdue_count,
        )
        ctx.add_menu_item(
            "Bedarf",
            "/bestellungen/bedarf",
            icon="check",
            order=331,
            permission="bestellungen.read",
            group="einkauf",
            parent="/bestellungen",
        )
        if stock.installed():  # Lager optional: Bedarf und Wareneingang
            from auvo_erp_lager import public as lager

            lager.register_purchase_source(MODULE_ID, stock.Source())
        if invoices.installed():  # Eingangsrechnungen optional: Abgleich mit der Bestellung
            from auvo_erp_eingangsrechnungen import public as purchase_invoices

            purchase_invoices.register_invoice_hook(MODULE_ID, invoices.InvoiceHook())
