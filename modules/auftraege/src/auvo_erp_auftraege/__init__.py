"""Modul Aufträge: Aufträge aus Angeboten oder neu, Auftragsbestätigung und Lieferschein als
PDF, Versand per Mail, Status bis „Erledigt“.

Andere Module (z. B. Rechnungen) nutzen Aufträge nur über `auvo_erp_auftraege.public`.
"""

from pathlib import Path

from auvo_erp.modules import AuvoModule, ModuleContext, ModuleManifest

__version__ = "0.101.0"


class AuftraegeModul(AuvoModule):
    manifest = ModuleManifest(
        id="auftraege",
        name="Aufträge",
        version=__version__,
        core="==0.101.0",
        depends=["artikel", "angebote"],
        author="AuVo ERP",
        description="Aufträge mit Positionen, Auftragsbestätigung, Lieferschein und Status",
    )
    migrations = Path(__file__).parent / "migrations"
    frontend = Path(__file__).parent / "frontend"

    def register(self, ctx: ModuleContext) -> None:
        from . import approvals, flow, models  # noqa: F401 – Tabellen und Audit-Anmeldung
        from .api import router
        from .models import Order
        from .party_documents import party_documents
        from .privacy import collect, erase
        from .search import search
        from .settings import AuftraegeSettings
        from .template import (
            CONFIRMATION_VARIABLES,
            DELIVERY_VARIABLES,
            ROWS,
            confirmation_template,
            delivery_note_template,
        )

        ctx.add_privacy(
            "auftraege",
            "Aufträge",
            collect,
            erase=erase,
            order=14,
            activity=(Order.party_id, Order.order_date),
        )
        ctx.add_processing(
            "auftraege",
            "Aufträge ausführen und liefern",
            purpose="Bestellte Leistungen erbringen und ausliefern",
            persons="Kunden und ihre Ansprechpartner",
            data="Name, Liefer- und Rechnungsanschrift, bestellte Leistungen, Sendungsnummern",
            legal="Vertrag und vorvertragliche Schritte (Art. 6 Abs. 1 Buchst. b DSGVO)",
            recipients="Versanddienstleister bei Lieferungen; Sendcloud, wenn Labels darüber "
            "gekauft werden",
            retention="{letter} Jahre ab Ende des Kalenderjahres",
            order=14,
        )
        ctx.add_router(router)  # /api/auftraege/…
        ctx.add_settings(AuftraegeSettings)  # Bezeichnung der Freigabe (seit 0.91)
        ctx.add_permission("auftraege.read", "Aufträge ansehen")
        ctx.add_permission(
            "auftraege.write",
            "Aufträge bearbeiten",
            description="Aufträge anlegen, bestätigen, versenden, Status ändern; Textbausteine",
        )
        ctx.add_number_range("auftrag", "Aufträge", "AT{jahr}{nr:05}", start=1)
        ctx.add_field_entity("order", "Auftrag")
        ctx.add_document_kind(
            "bestaetigung",
            "Auftragsbestätigung",
            variables=CONFIRMATION_VARIABLES,
            rows=ROWS,
            default_template=confirmation_template,
        )
        ctx.add_document_kind(
            "lieferschein",
            "Lieferschein",
            variables=DELIVERY_VARIABLES,
            rows=ROWS,
            default_template=delivery_note_template,
        )
        ctx.add_search(
            "order",
            "Aufträge",
            search,
            permission="auftraege.read",
            list_path="/auftraege",
            order=40,
        )
        ctx.add_party_documents("orders", party_documents, permission="auftraege.read")
        ctx.add_flow_kind(
            "order",
            flow.load,
            permission="auftraege.read",
            group="sales",
            order=20,
            step="Auftrag",
            action=flow.order_action,
            action_permission="auftraege.write",
        )
        ctx.add_flow_kind(
            "delivery",
            flow.load_deliveries,
            permission="auftraege.read",
            group="sales",
            order=30,
            step="Lieferschein",
            action=flow.delivery_action,
            action_permission="auftraege.write",
        )
        ctx.add_flow_links(up=flow.up, down=flow.down)
        ctx.add_open_end(
            "draft",
            "Auftrag liegt seit über einer Woche als Entwurf",
            flow.old_drafts,
            kind=flow.KIND,
            permission="auftraege.read",
            order=15,
        )

        ctx.add_open_end(
            "quote",
            "Angebot angenommen, aber kein Auftrag",
            flow.quotes_without_order,
            kind=flow.QUOTE,
            permission="angebote.read",
            order=10,
        )
        ctx.add_open_end(
            "rest",
            "Teilweise geliefert, Rest offen",
            flow.rest_open,
            kind=flow.KIND,
            permission="auftraege.read",
            order=18,
        )
        ctx.add_open_end(
            "approval_changes",
            "Freigabe: Kunde wünscht eine Änderung",
            approvals.changes_wanted,
            kind=flow.KIND,
            permission="auftraege.read",
            order=16,
        )
        ctx.add_open_end(
            "approval_waiting",
            "Freigabe seit über 3 Tagen ohne Antwort",
            approvals.unanswered,
            kind=flow.KIND,
            permission="auftraege.read",
            order=17,
        )
        if approvals.portal_installed():
            from auvo_erp_portal import public as portal

            from .portal import OrderHandler

            portal.register_kind(approvals.KIND, approvals.ApprovalHandler())
            portal.register_kind(flow.KIND, OrderHandler())
        ctx.add_open_end(
            "uninvoiced",
            "Auftrag erledigt, aber noch keine Rechnung",
            flow.uninvoiced,
            kind=flow.KIND,
            permission="auftraege.read",
            order=20,
        )
        ctx.add_menu_item(
            "Aufträge",
            "/auftraege",
            icon="activity",
            order=310,
            permission="auftraege.read",
            group="verkauf",
        )
        ctx.add_menu_item(
            "Versand",
            "/auftraege/versand",
            icon="truck",
            order=330,
            permission="auftraege.read",
            group="verkauf",
        )
        ctx.add_menu_item(
            "Versandarten",
            "/auftraege/versandarten",
            icon="book",
            order=331,
            permission="auftraege.write",
            group="verkauf",
            parent="/auftraege/versand",
        )
        ctx.add_menu_item(
            "Sendcloud",
            "/auftraege/sendcloud",
            icon="truck",
            order=332,
            permission="auftraege.write",
            group="verkauf",
            parent="/auftraege/versand",
        )
        ctx.add_menu_item(
            "Textbausteine",
            "/auftraege/textbausteine",
            icon="book",
            order=320,
            permission="auftraege.read",
            group="verkauf",
            parent="/auftraege",
        )
