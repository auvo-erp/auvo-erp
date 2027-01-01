"""Modul Lager: Bestand je Artikel und Variante aus Lagerbewegungen, Mindestbestand und
Lagerplatz, Wareneingang mit Lieferschein-Scan, Umbuchungen, Inventur, Bestellvorschlag.
Mit dem Modul Aufträge (optional, ab 0.5): Reservierung und Abgang beim Lieferschein bzw.
Abschluss (`orders.py`). Mit Eingangsrechnungen (optional, ab 0.8): Wareneingang mit der
Rechnung verknüpfen und aus ihr anlegen (`invoices.py`).

Ein Lager je Mandant. Der Bestand ist die Summe der Bewegungen (nur anfügbar); negativer
Bestand ist erlaubt und wird gemeldet. Artikel kommen aus dem Modul Artikel
(`auvo_erp_artikel.public`), andere Module lesen den Bestand über `auvo_erp_lager.public`.
"""

from pathlib import Path

from auvo_erp.modules import AuvoModule, ModuleContext, ModuleManifest

__version__ = "0.100.1"
MODULE_ID = "lager"


class LagerModul(AuvoModule):
    manifest = ModuleManifest(
        id=MODULE_ID,
        name="Lager",
        version=__version__,
        core="==0.100.1",
        depends=["artikel"],
        author="AuVo ERP",
        description="Bestand, Wareneingang, Umbuchungen, Inventur und Bestellvorschlag",
    )
    migrations = Path(__file__).parent / "migrations"
    frontend = Path(__file__).parent / "frontend"

    def register(self, ctx: ModuleContext) -> None:
        from . import flow, models  # noqa: F401 – Tabellen und Audit-Anmeldung
        from .api import router
        from .counting import COUNT_ROWS, COUNT_VARIABLES, count_template
        from .models import LagerReceipt
        from .privacy import collect, erase
        from .search import search

        ctx.add_privacy(
            "wareneingaenge",
            "Wareneingänge",
            collect,
            erase=erase,
            order=35,
            activity=(LagerReceipt.party_id, LagerReceipt.receipt_date),
        )
        ctx.add_router(router)  # /api/lager/…
        ctx.add_permission("lager.read", "Lager ansehen", description="Bestand, Bewegungen, Belege")
        ctx.add_permission(
            "lager.write",
            "Lager bearbeiten",
            description="Wareneingang, Korrekturen, Lagerangaben, Inventur zählen",
        )
        ctx.add_permission(
            "lager.inventory",
            "Inventur abschließen",
            description="Inventur abschließen (bucht die Differenzen) oder verwerfen",
        )
        ctx.add_number_range("wareneingang", "Wareneingänge", "WE{jahr}{nr:05}")
        ctx.add_document_kind(
            "zaehlliste",
            "Inventur-Zählliste",
            variables=COUNT_VARIABLES,
            rows=COUNT_ROWS,
            default_template=count_template,
        )
        ctx.add_search(
            "receipt",
            "Wareneingänge",
            search,
            permission="lager.read",
            list_path="/lager/wareneingang",
            order=100,
        )
        ctx.add_flow_kind(
            "receipt",
            flow.load,
            permission="lager.read",
            group="purchase",
            order=120,
            step="Wareneingang",
            expected=flow.expected,
        )
        ctx.add_flow_links(up=flow.up, down=flow.down)

        ctx.add_open_end(
            "invoice",
            "Wareneingang ohne Lieferantenrechnung",
            flow.without_invoice,
            kind=flow.KIND,
            permission="lager.read",
            order=50,
        )
        # Unterpunkte mit `parent` seit Kern 0.39
        menu = [
            ("Lager", "/lager", "grid", None),
            ("Wareneingang", "/lager/wareneingang", "inbox", "/lager"),
            ("Umbuchungen", "/lager/umbuchungen", "swap", "/lager"),
            ("Bestellvorschlag", "/lager/nachbestellen", "shop", "/lager"),
            ("Inventur", "/lager/inventur", "check", "/lager"),
        ]
        for order, (label, path, icon, parent) in enumerate(menu, start=210):
            ctx.add_menu_item(
                label,
                path,
                icon=icon,
                order=order,
                permission="lager.read",
                group="lager",
                parent=parent,
            )
        from . import orders

        if orders.installed():  # Aufträge optional: Reservierung und Abgang (seit 0.2)
            from auvo_erp_auftraege import public as auftraege

            auftraege.register_order_hook(MODULE_ID, orders.OrderHook())
        from . import invoices

        if invoices.installed():  # Eingangsrechnungen optional: Wareneingang (seit 0.3)
            from auvo_erp_eingangsrechnungen import public as eingangsrechnungen

            eingangsrechnungen.register_invoice_hook(MODULE_ID, invoices.InvoiceHook())
