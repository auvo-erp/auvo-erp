"""Modul Angebote: Angebote mit Artikel- und freien Positionen, Rabatten, Textbausteinen,
PDF aus der Dokumentvorlage, Versand per Mail und Versionen.

Andere Module (z. B. Aufträge) nutzen Angebote nur über `auvo_erp_angebote.public`.
"""

from pathlib import Path

from auvo_erp.modules import AuvoModule, ModuleContext, ModuleManifest

__version__ = "0.102.1"


class AngeboteModul(AuvoModule):
    manifest = ModuleManifest(
        id="angebote",
        name="Angebote",
        version=__version__,
        core="==0.102.1",
        depends=["artikel"],
        author="AuVo ERP",
        description="Angebote mit Positionen, Rabatten, Textbausteinen, PDF und Versand",
    )
    migrations = Path(__file__).parent / "migrations"
    frontend = Path(__file__).parent / "frontend"

    def register(self, ctx: ModuleContext) -> None:
        from . import flow, models, online  # noqa: F401 – Tabellen und Audit-Anmeldung
        from .api import router
        from .models import Quote
        from .party_documents import party_documents
        from .privacy import collect, erase
        from .search import search
        from .settings import AngeboteEinstellungen
        from .template import ROWS, VARIABLES, quote_template

        ctx.add_privacy(
            "angebote",
            "Angebote",
            collect,
            erase=erase,
            order=12,
            activity=(Quote.party_id, Quote.quote_date),
        )
        ctx.add_processing(
            "angebote",
            "Angebote erstellen",
            purpose="Preise und Leistungen anbieten",
            persons="Kunden, Interessenten und ihre Ansprechpartner",
            data="Name, Anschrift, angefragte Leistungen, Preise",
            legal="Vertrag und vorvertragliche Schritte (Art. 6 Abs. 1 Buchst. b DSGVO)",
            recipients="Mailanbieter beim Versand",
            retention="{letter} Jahre ab Ende des Kalenderjahres",
            order=12,
        )
        ctx.add_router(router)  # /api/angebote/…
        if online.portal_installed():
            from auvo_erp_portal import public as portal

            portal.register_kind(online.KIND, online.QuoteHandler())
        ctx.add_settings(AngeboteEinstellungen)  # Gültigkeit (seit 0.6)
        ctx.add_permission("angebote.read", "Angebote ansehen")
        ctx.add_permission(
            "angebote.write",
            "Angebote bearbeiten",
            description="Angebote anlegen, freigeben, versenden; Textbausteine",
        )
        ctx.add_number_range("angebot", "Angebote", "A{jahr}{nr:05}", start=1)
        ctx.add_field_entity("quote", "Angebot")
        ctx.add_document_kind(
            "angebot",
            "Angebot",
            variables=VARIABLES,
            rows=ROWS,
            default_template=quote_template,
        )
        ctx.add_search(
            "quote", "Angebote", search, permission="angebote.read", list_path="/angebote", order=30
        )
        ctx.add_party_documents("quotes", party_documents, permission="angebote.read")
        ctx.add_flow_kind(
            "quote", flow.load, permission="angebote.read", group="sales", order=10, step="Angebot"
        )
        ctx.add_flow_links(up=flow.up, down=flow.down)
        ctx.add_open_end(
            "undecided",
            "Angebot abgelaufen, aber nicht entschieden",
            flow.undecided,
            kind=flow.KIND,
            permission="angebote.read",
            order=5,
        )
        ctx.add_open_end(
            "draft",
            "Angebot liegt seit über einer Woche als Entwurf",
            flow.old_drafts,
            kind=flow.KIND,
            permission="angebote.read",
            order=6,
        )
        ctx.add_menu_item(
            "Angebote",
            "/angebote",
            icon="document",
            order=300,
            permission="angebote.read",
            group="verkauf",
        )
        ctx.add_menu_item(
            "Textbausteine",
            "/angebote/textbausteine",
            icon="book",
            order=305,
            permission="angebote.read",
            group="verkauf",
            parent="/angebote",
        )
