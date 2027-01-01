"""Modul Buchhaltung: Kontenrahmen SKR03 mit EÜR-Codes und eigenen Konten, Einnahmenüberschuss-
rechnung (Anlage EÜR) nach dem Zuflussprinzip.

Ersetzt seit 0.1 die Module Konten (`konten/`) und EÜR (`eur/`): `auvo-erp migrate` übernimmt
Tabellen, Freischaltung, Einstellungen, Rechte, Belegart, Widget und Favoriten. Andere Module
(Eingangsrechnungen, Artikel, Bank) nutzen die Konten nur über `auvo_erp_buchhaltung.public`
und bleiben ohne dieses Modul lauffähig. Die EÜR rechnet aus den Zahlungen der Module
Rechnungen, Eingangsrechnungen und Bank (alle optional).

Die EÜR ist aus dem Dolibarr-Modul AuVo EÜR übertragen; das Formular beruht auf der Arbeit von
Michael Plas (Michi91), GPL-3.0-or-later.
"""

from pathlib import Path

from auvo_erp.modules import AuvoModule, ModuleContext, ModuleManifest

__version__ = "0.101.0"
MODULE_ID = "buchhaltung"


class BuchhaltungModul(AuvoModule):
    manifest = ModuleManifest(
        id=MODULE_ID,
        name="Buchhaltung",
        version=__version__,
        core="==0.101.0",
        author="AuVo ERP",
        description="Kontenrahmen SKR03, Einnahmenüberschussrechnung und Umsatzsteuer-Voranmeldung",
        # Konten und EÜR zusammengelegt; Rechte werden zu buchhaltung.konten.* und
        # buchhaltung.eur.*, Belegart und Widget zu buchhaltung.bericht und buchhaltung.gewinn
        replaces=["konten", "eur"],
        replace_paths={"/konten": "/buchhaltung/konten", "/eur": "/buchhaltung"},
    )
    migrations = Path(__file__).parent / "migrations"
    frontend = Path(__file__).parent / "frontend"

    def register(self, ctx: ModuleContext) -> None:
        from .anlagen import models as _asset_models  # noqa: F401
        from .anlagen.api import router as anlagen_router
        from .anlagen.privacy import hold
        from .eur import models as _eur_models  # noqa: F401 – Tabellen und Audit-Anmeldung
        from .eur.api import router as eur_router
        from .eur.service import ROWS, VARIABLES, template
        from .fahrten import models as _trip_models  # noqa: F401
        from .fahrten import service as fahrten
        from .fahrten.api import router as fahrten_router
        from .fahrten.models import Trip
        from .fahrten.privacy import collect, erase
        from .jahr import models as _year_models  # noqa: F401
        from .jahr.api import router as jahr_router
        from .konten import models as _konten_models  # noqa: F401
        from .konten.api import router as konten_router
        from .settings import BuchhaltungSettings
        from .ustva import models as _vat_models  # noqa: F401
        from .ustva import service as ustva
        from .ustva.api import router as ustva_router

        ctx.add_privacy(
            "fahrten",
            "Fahrten",
            collect,
            erase=erase,
            order=45,
            activity=(Trip.party_id, Trip.day),
        )
        ctx.add_privacy_hold("anlagen", hold)
        ctx.add_processing(
            "buchhaltung",
            "Buchführung und Gewinnermittlung",
            purpose="Gewinn ermitteln, Steuererklärungen vorbereiten",
            persons="Kunden, Lieferanten, Ziele von Fahrten",
            data="Belege, Beträge, Fahrtziele und Zwecke",
            legal="gesetzliche Pflicht (Art. 6 Abs. 1 Buchst. c DSGVO, § 147 AO)",
            recipients="Finanzamt, Steuerberatung falls beauftragt",
            retention="{document} Jahre ab Ende des Kalenderjahres",
            order=45,
        )
        ctx.add_router(konten_router)  # /api/buchhaltung/konten/…
        ctx.add_router(eur_router)  # /api/buchhaltung/eur/…
        ctx.add_router(anlagen_router)  # /api/buchhaltung/anlagen/…
        ctx.add_router(fahrten_router)  # /api/buchhaltung/fahrten/… (seit 0.67)
        ctx.add_router(jahr_router)  # /api/buchhaltung/jahr/… (seit 0.69)
        ctx.add_router(ustva_router)  # /api/buchhaltung/ustva/… (seit 0.94)
        ctx.add_settings(BuchhaltungSettings)
        ctx.add_document_kind(
            "bericht", "EÜR-Bericht", variables=VARIABLES, rows=ROWS, default_template=template
        )
        ctx.add_document_kind(
            fahrten.KIND.split(".")[1],
            "Fahrtenliste",
            variables=fahrten.VARIABLES,
            rows=fahrten.ROWS,
            default_template=fahrten.template,
        )
        ctx.add_document_kind(
            ustva.KIND.split(".")[1],
            "Umsatzsteuer-Voranmeldung",
            variables=ustva.VARIABLES,
            rows=ustva.ROWS,
            default_template=ustva.template,
        )
        ctx.add_permission("buchhaltung.konten.read", "Konten ansehen")
        ctx.add_permission(
            "buchhaltung.konten.manage",
            "Konten verwalten",
            description="Eigene Konten anlegen, Konten ausblenden, Bezeichnung und EÜR-Code ändern",
            mfa=True,
        )
        ctx.add_permission(
            "buchhaltung.eur.read",
            "EÜR ansehen",
            description="Auswertung, Anlagenverzeichnis, Fahrtenliste, Ausfüllhilfe, PDF und CSV",
        )
        ctx.add_permission(
            "buchhaltung.eur.manage",
            "EÜR bearbeiten",
            description="Anlagenverzeichnis und Fahrtenliste führen, Jahreswerte erfassen, Jahre "
            "abschließen",
            mfa=True,
        )
        ctx.add_permission(
            "buchhaltung.ustva.read",
            "Voranmeldung ansehen",
            description="Werte für die Umsatzsteuer-Voranmeldung, Einzelposten und Abgaben",
        )
        ctx.add_permission(
            "buchhaltung.ustva.manage",
            "Voranmeldung bearbeiten",
            description="Versteuerung und Zeitraum festlegen, Werte von Hand eintragen, Abgaben "
            "festhalten",
            mfa=True,
        )
        # „EÜR“ als Hauptpunkt, „Konten“ als Unterpunkt (Kern 0.39) statt Tabs (seit 0.2)
        ctx.add_menu_item(
            "EÜR",
            "/buchhaltung",
            icon="chart",
            order=380,
            permission="buchhaltung.eur.read",
            group="finanzen",
        )
        ctx.add_menu_item(
            "Anlagenverzeichnis",
            "/buchhaltung/anlagen",
            icon="box",
            order=381,
            permission="buchhaltung.eur.read",
            group="finanzen",
            parent="/buchhaltung",
        )
        ctx.add_menu_item(
            "Fahrten",
            "/buchhaltung/fahrten",
            icon="truck",
            order=382,
            permission="buchhaltung.eur.read",
            group="finanzen",
            parent="/buchhaltung",
        )
        ctx.add_menu_item(
            "Jahresabschluss",
            "/buchhaltung/jahresabschluss",
            icon="check",
            order=383,
            permission="buchhaltung.eur.read",
            group="finanzen",
            parent="/buchhaltung",
        )
        ctx.add_menu_item(
            "Ausfüllhilfe ELSTER",
            "/buchhaltung/ausfuellhilfe",
            icon="file",
            order=384,
            permission="buchhaltung.eur.read",
            group="finanzen",
            parent="/buchhaltung",
        )
        ctx.add_menu_item(
            "Voranmeldung",
            "/buchhaltung/voranmeldung",
            icon="invoice",
            order=380,
            permission="buchhaltung.ustva.read",
            group="finanzen",
            parent="/buchhaltung",
        )
        ctx.add_menu_item(
            "Konten",
            "/buchhaltung/konten",
            icon="book",
            order=385,
            permission="buchhaltung.konten.read",
            group="finanzen",
            parent="/buchhaltung",
        )
