"""Modul Posteingang: persönliches Postfach je Benutzer (JMAP, z. B. Stalwart, oder IMAP).

Jeder Benutzer hinterlegt in „Mein Konto“ seine eigenen Zugangsdaten (App-Passwort des
Mailservers); der Abgleich läuft im Worker je Konto. Server ist führend für Ordner und
Flags, das ERP hält einen Spiegel für Anzeige, Suche und die Zuordnung zu Kunden und
Lieferanten (Kundenakte). Gesehen wird immer nur das eigene Postfach.
"""

from datetime import timedelta
from pathlib import Path

from auvo_erp.modules import AuvoModule, ModuleContext, ModuleManifest

__version__ = "0.102.1"


class PosteingangModul(AuvoModule):
    manifest = ModuleManifest(
        id="posteingang",
        name="Posteingang",
        version=__version__,
        core="==0.102.1",
        author="AuVo ERP",
        description="Persönliches Postfach je Benutzer über JMAP oder IMAP; Mails Kunden und "
        "Lieferanten in der Kundenakte anzeigen",
    )
    migrations = Path(__file__).parent / "migrations"
    frontend = Path(__file__).parent / "frontend"

    def register(self, ctx: ModuleContext) -> None:
        from . import models  # noqa: F401 – Tabellen und Audit-Anmeldung
        from .api import router
        from .privacy import collect, detach, erase
        from .service import correspondence, purge, sync_job
        from .settings import PosteingangSettings

        ctx.add_privacy(
            "mails",
            "Empfangene E-Mails",
            collect,
            erase=erase,
            detach=detach,
            order=70,
            activity=(models.IncomingMessage.party_id, models.IncomingMessage.received_at),
        )
        ctx.add_processing(
            "posteingang",
            "E-Mails empfangen",
            purpose="Anfragen beantworten, Schriftwechsel beim Kunden ablegen",
            persons="Absender von E-Mails",
            data="Name, E-Mail-Adresse, Inhalt und Anhänge",
            legal="Vertrag und vorvertragliche Schritte (Art. 6 Abs. 1 Buchst. b DSGVO)",
            recipients="Mailanbieter",
            retention="zugeordnete Mails {letter} Jahre ab Ende des Kalenderjahres, andere nach "
            "der Einstellung im Modul Posteingang",
            order=70,
        )
        ctx.add_correspondence("mails", correspondence, permission="posteingang.read")
        ctx.add_router(router)  # /api/posteingang/…
        ctx.add_settings(PosteingangSettings)
        ctx.add_job(
            "postfach",
            "Postfächer abholen",
            sync_job,
            every=timedelta(minutes=5),
            timeout=timedelta(minutes=30),
        )
        ctx.add_purge("mails", "Empfangene Mails", purge)
        ctx.add_permission("posteingang.read", "Eigenes Postfach lesen")
        ctx.add_permission(
            "posteingang.write",
            "Eigenes Postfach verwalten",
            description="Zugangsdaten, Flags, Verschieben, Antworten und Weiterleiten "
            "im eigenen Postfach",
        )
        ctx.add_menu_item(
            "Posteingang", "/posteingang", icon="inbox", order=340, permission="posteingang.read"
        )
