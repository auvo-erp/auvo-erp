"""Basisklasse für Module und die Erweiterungspunkte des Kerns."""

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import ClassVar

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from .manifest import ModuleManifest

log = logging.getLogger(__name__)


@dataclass
class Permission:
    key: str  # z. B. "erechnung.senden"
    label: str
    module: str
    group: str = ""  # Überschrift im Rollen-Editor, Standard: Modulname
    description: str = ""
    mfa: bool = False  # wer es hat, braucht Zwei-Faktor


@dataclass
class MenuItem:
    label: str
    path: str  # Frontend-Route, z. B. "/erechnung"
    module: str
    icon: str = ""
    order: int = 100
    # Nur sichtbar mit diesem Recht (leer = für alle Angemeldeten)
    permission: str = ""
    # Bereich der Sidebar (Schlüssel aus MENU_GROUPS, seit 0.31)
    group: str = "weitere"
    # Pfad des Hauptpunkts, unter dem der Eintrag eingerückt steht (seit 0.39)
    parent: str | None = None
    # Zahl neben dem Eintrag, z. B. fällige Aufgaben (seit 0.68)
    count: Callable[[AsyncSession], Awaitable[int]] | None = None


# Hauptbereiche (seit 0.31, seit 0.59 als Symbolleiste links, daneben die Seiten des aktiven
# Bereichs): Schlüssel → (Bezeichnung, Reihenfolge). Module wählen einen davon; unbekannte
# Schlüssel (z. B. aus einem neueren Modul) landen unter „Weitere“. „system“ heißt in der
# Oberfläche „Einstellungen“.
MENU_GROUPS: dict[str, tuple[str, int]] = {
    "stammdaten": ("Stammdaten", 50),
    "einkauf": ("Einkauf", 100),
    "produktion": ("Produktion", 200),
    "warenwirtschaft": ("Warenwirtschaft", 300),
    "verkauf": ("Verkauf", 400),
    "finanzen": ("Finanzen", 500),
    "weitere": ("Weitere", 800),
    "system": ("Einstellungen", 900),
}

# Frühere Schlüssel, die Module weiter angeben dürfen (bis 0.37: „lager“ = Lager & Artikel)
MENU_GROUP_ALIASES: dict[str, str] = {"lager": "warenwirtschaft"}


@dataclass
class ModuleContext:
    """Was ein Modul beim Aktivieren am Kern registrieren darf.

    Bewusst schmal: Module bekommen keinen direkten Zugriff auf die App,
    sondern nur diese Erweiterungspunkte. Weitere (Ereignisse, Felder,
    Dashboard-Widgets, Datenschutz-Angaben) kommen hier dazu.
    """

    app: FastAPI
    permissions: list[Permission] = field(default_factory=list)
    menu: list[MenuItem] = field(default_factory=list)
    # Routen des Kundenportals: (Modul, Router); bindet nur `auvo_erp.portal` ein
    portal_routers: list[tuple[str, APIRouter]] = field(default_factory=list)
    _current: str | None = None

    def _module(self) -> str:
        if self._current is None:
            raise RuntimeError("Registrierung nur während der Modul-Aktivierung erlaubt")
        return self._current

    def add_router(self, router: APIRouter) -> None:
        """Routen des Moduls unter /api/<id>/ – nur für angemeldete Benutzer und nur in
        Mandanten, in denen das Modul aktiv ist (sonst 404)."""
        from ..auth.deps import current_auth

        module = self._module()
        self.app.include_router(
            router,
            prefix=f"/api/{module}",
            dependencies=[Depends(current_auth), Depends(require_module(module))],
        )

    def add_portal_router(self, router: APIRouter) -> None:
        """Routen im Kundenportal (seit 0.85) unter /api/<id>/, **ohne Anmeldung aus dem Internet
        erreichbar**. Es gibt sie nur im eigenen Prozess `auvo_erp.portal`, nie in der API des ERP
        (und umgekehrt). Den Zugang prüft jede Route selbst; Sitzung über
        `core_api.portal_session`."""
        self.portal_routers.append((self._module(), router))

    def add_permission(
        self, key: str, label: str, *, group: str = "", description: str = "", mfa: bool = False
    ) -> None:
        """Recht anmelden. Lesende Rechte enden auf `.read` (dann in „Alle Leserechte“).
        `mfa=True`: Wer das Recht hat, braucht Zwei-Faktor (z. B. Stornieren, Verwaltung)."""
        from ..auth.mfa import MODULE_MFA_PERMISSIONS

        module = self._module()
        if not key.startswith(f"{module}."):
            raise ValueError(f"Rechte eines Moduls müssen mit '{module}.' beginnen: {key}")
        self.permissions.append(
            Permission(
                key=key,
                label=label,
                module=module,
                group=group,
                description=description,
                mfa=mfa,
            )
        )
        if mfa:
            MODULE_MFA_PERMISSIONS.add(key)

    def add_number_range(
        self, name: str, label: str, default_format: str = "{nr}", start: int = 1
    ) -> None:
        """Nummernkreis anmelden, Schlüssel `<modul>.<name>` (z. B. "rechnungen.rechnung").

        Vergabe mit `core_api.issue_number(session, key)`; je Mandant beim ersten Mal angelegt.
        Format und Startwert stellt der Mandant unter System → Nummernkreise ein.
        """
        from ..tenants.numbers import NumberRangeDef, register

        register(NumberRangeDef(f"{self._module()}.{name}", label, default_format, start))

    def add_document_kind(
        self,
        name: str,
        label: str,
        variables: dict[str, str] | None = None,
        rows: dict[str, dict[str, str]] | None = None,
        default_template: Path | Callable[[], bytes] | None = None,
    ) -> None:
        """Belegart anmelden, Schlüssel `<modul>.<name>` (z. B. "rechnungen.rechnung").

        variables: eigene Platzhalter (`object_*`) mit Beschreibung; rows: Zeilenschleifen,
        z. B. {"lines": {"line_qty": "Menge"}}; default_template: mitgelieferte Vorlage als
        Funktion, die die .odt im Code erzeugt (bevorzugt, keine Binärdatei im Repository),
        oder als Pfad.
        Erzeugen mit `core_api.render_document(session, settings, kind=…)`.
        """
        from ..documents.kinds import DocumentKindDef, register

        if default_template is None or callable(default_template):
            loader = default_template
        else:
            loader = lambda p=default_template: p.read_bytes()  # noqa: E731
        register(
            DocumentKindDef(f"{self._module()}.{name}", label, variables or {}, rows or {}, loader)
        )

    def add_field_entity(self, name: str, label: str) -> None:
        """Objekt mit eigenen Feldern anmelden, Schlüssel `<modul>.<name>` (z. B. "artikel.item").

        Felder legt die Verwaltung unter System → Eigene Felder an. Werte prüfen mit
        `core_api.check_custom_fields()`, gespeichert in einer JSONB-Spalte `custom`.
        """
        from ..fields.schemas import register_entity

        register_entity(f"{self._module()}.{name}", label)

    def add_settings(self, model: type[BaseModel], page: str | None = None) -> None:
        """Einstellungen des Moduls je Mandant als Pydantic-Modell (seit Kern 0.20).

        Jedes Feld braucht einen Standardwert; Typen `str`, `int`, `Decimal`, `bool`,
        `Literal[...]` und `SecretStr` (verschlüsselt), auch mit `| None`. Beschriftung aus
        `Field(title=…, description=…)`. Der Kern zeigt ein Formular unter System → Module;
        `page`: zusätzliche eigene Einstellungsseite des Moduls (Frontend-Pfad, z. B.
        "rechnungen/einstellungen"). Lesen mit `core_api.module_settings(session, settings,
        Modell)`.
        """
        from .settings import register_settings

        module = self._module()
        if page is not None and page != module and not page.startswith(f"{module}/"):
            raise ValueError(f"Einstellungsseite muss unter /{module} liegen: {page}")
        register_settings(module, model, page)

    def add_purge(self, name: str, label: str, fn) -> None:
        """Aufräumen nach Aufbewahrungsfrist (seit 0.24): `async fn(session, settings) -> int`
        löscht in einem Mandanten (Sitzung ist gebunden) und liefert die Anzahl. Läuft mit
        `auvo-erp purge` (täglicher Timer) als Tabelleneigentümerin, auch wo das Modul
        abgeschaltet ist. Frist als Einstellung des Moduls; Stichtag mit
        `core_api.retention_cutoff(jahre)`. label: was gelöscht wird, z. B. „Bankbuchungen“."""
        from .purge import PurgeDef, register_purge

        module = self._module()
        register_purge(PurgeDef(f"{module}.{name}", module, label, fn))

    def add_privacy(
        self,
        name: str,
        label: str,
        collect,
        *,
        erase=None,
        detach=None,
        order: int = 50,
        activity: tuple = (),
    ) -> None:
        """Kundendaten des Moduls für Auskunft und Löschung (seit 0.70).

        `async collect(session, party_id) -> list[core_api.PrivacyItem]`: alles, was das Modul zu
        diesem Kunden speichert, je Eintrag mit Aufbewahrungspflicht. `async erase(session,
        party_id, items)` löscht davon die freigegebenen Einträge samt Dateien. `async
        detach(session, party_id)` löst Zuordnungen, die eine Löschung oder Sperre nicht
        überdauern dürfen. `activity`: Spalten (party_id, Datum), nach denen das Aufräumen alte
        Belege und Kontakte findet (seit 0.71). Läuft auch, wo das Modul abgeschaltet ist: die
        Daten liegen dort weiter.
        """
        from ..privacy.sources import PrivacySource, register_source

        key = f"{self._module()}.{name}"
        register_source(PrivacySource(key, label, collect, erase, detach, order, activity))

    def add_privacy_hold(self, name: str, fn) -> None:
        """Fristen von Einträgen anderer Module verlängern (seit 0.71): `async fn(session, items)
        -> {eintrag.id: (date, grund)}`; die Frist zählt dann ab diesem Tag, wenn er später
        liegt (z. B. Rechnung zu einem Anlagegut)."""
        from ..privacy.sources import HOLDS

        HOLDS[f"{self._module()}.{name}"] = fn

    def add_processing(self, name: str, title: str, *, order: int = 50, **texts: str) -> None:
        """Verarbeitungstätigkeit fürs Verzeichnis nach Art. 30 DSGVO (seit 0.71). `texts`:
        purpose, persons, data, legal, recipients, retention. Erscheint, wo das Modul aktiv
        ist."""
        from ..privacy.sources import PROCESSINGS, Processing

        module = self._module()
        key = f"{module}.{name}"
        PROCESSINGS[key] = Processing(key, title, order=order, module=module, **texts)

    def add_command(self, name: str, help: str, fn, *, configure=None, owner: bool = False) -> None:
        """Befehl für die Kommandozeile (seit 0.52): `auvo-erp <modul> <name>`, wirkt in einem
        Mandanten (`--tenant`, Standard „standard“), in dem das Modul aktiv ist.
        `async fn(session, settings, args)`; `configure(parser)` ergänzt Argumente; Fehler als
        `core_api.CommandError`. Der Kern schreibt fest (bei `args.dry_run` nicht).
        `owner=True`: als Tabelleneigentümerin. Siehe `modules/commands.py`."""
        from .commands import CommandDef, register_command

        if not name or not name.replace("-", "").isalnum() or name != name.lower():
            raise ValueError(f"Ungültiger Befehlsname: {name!r}")
        register_command(CommandDef(self._module(), name, help, fn, configure, owner))

    def add_job(
        self,
        name: str,
        label: str,
        fn,
        *,
        every: timedelta,
        timeout: timedelta = timedelta(minutes=5),
    ) -> None:
        """Hintergrundaufgabe (seit 0.29): `async fn(session, settings) -> int | None` läuft im
        Worker (`auvo-erp worker`) etwa alle `every` (mindestens eine Minute) in jedem Mandanten,
        in dem das Modul aktiv ist; die Sitzung ist gebunden, der Kern schreibt danach fest. Die
        Zahl (z. B. abgeholte Mails) erscheint unter System → Module. Fehler und Zeitlimit
        betreffen nur diesen Lauf. label: was die Aufgabe tut, z. B. „Postfach abholen“."""
        from .jobs import JobDef, register_job

        module = self._module()
        register_job(JobDef(f"{module}.{name}", module, label, every, fn, timeout))

    def add_search(
        self,
        name: str,
        label: str,
        fn,
        *,
        permission: str,
        list_path: str | None = None,
        order: int = 100,
    ) -> None:
        """Gruppe der globalen Suche (seit 0.65): `async fn(session, q, limit)` liefert die ersten
        Treffer als `core_api.SearchHit` und ihre Gesamtzahl. Nur mit `permission` und wo das
        Modul aktiv ist. label: Überschrift, z. B. „Rechnungen“; list_path: Liste, die `?q=`
        versteht (für „Alle anzeigen“)."""
        from ..search import SearchDef, register_search

        module = self._module()
        register_search(
            SearchDef(f"{module}.{name}", module, label, permission, fn, list_path, order)
        )

    def add_import(
        self,
        name: str,
        label: str,
        *,
        columns,
        run,
        permission: str,
        options=(),
        description: str = "",
        order: int = 100,
    ) -> None:
        """Importart unter Einstellungen → Import (seit 0.92). `async columns(session)` liefert die
        zuordenbaren Angaben als `core_api.ImportColumn`, `async run(run)` übernimmt die Zeilen
        aus `run.rows` mit `run.save` (ohne Commit). options: `core_api.ImportOption` für die
        ganze Datei; permission: Schreibrecht des Moduls, zusätzlich zu „Daten importieren“."""
        from ..imports.registry import ImportDef, register_import

        module = self._module()
        register_import(
            ImportDef(
                f"{module}.{name}",
                module,
                label,
                permission,
                columns,
                run,
                tuple(options),
                description,
                order,
            )
        )

    def add_flow_kind(
        self,
        name: str,
        load,
        *,
        permission: str,
        group: str,
        order: int = 100,
        step: str | None = None,
        action=None,
        action_permission: str = "",
        expected=None,
        pays: str | None = None,
    ) -> None:
        """Belegart im Belegfluss (seit 0.75), Schlüssel `<modul>.<name>`: `async load(session,
        ids)` liefert Belege als `core_api.FlowDoc`. group: sales, purchase oder production;
        order: Platz in der Kette. step: Name in der Leiste am Beleg; action: `fn(flow) ->
        core_api.FlowAction | None`, wenn der Schritt noch fehlt (nur mit `action_permission`);
        expected: `fn(flow) -> bool`, ob ein fehlender Schritt blass erscheint. pays: Belegart,
        die diese Zahlungen begleichen (`FlowDoc.open`, `due`)."""
        from ..flow import GROUPS, KINDS, FlowKind

        if group not in GROUPS:
            raise ValueError(f"Unbekannter Bereich im Belegfluss: {group}")
        module = self._module()
        key = f"{module}.{name}"
        KINDS[key] = FlowKind(
            key,
            module,
            permission,
            group,
            load,
            order=order,
            step=step,
            action=action,
            action_permission=action_permission,
            expected=expected,
            pays=pays,
        )

    def add_flow_links(self, *, up=None, down=None) -> None:
        """Verknüpfungen im Belegfluss (seit 0.75): `async fn(session, refs)` bekommt IDs je
        Belegart und liefert `(Belegart, ID)` der Belege, aus denen diese entstanden sind (up)
        bzw. die aus ihnen entstanden sind (down)."""
        from ..flow import LINKS, FlowLinks

        module = self._module()
        LINKS[module] = FlowLinks(module, up, down)

    def add_open_end(
        self,
        name: str,
        label: str,
        fn,
        *,
        kind: str,
        permission: str,
        order: int = 100,
        write: str | None = None,
    ) -> None:
        """Regel für „Offene Enden“ und die Hinweise am Beleg (seit 0.75): `async fn(session,
        scope: core_api.OpenEndScope)` liefert die ältesten Belege als `core_api.FlowDoc` und
        ihre Gesamtzahl. kind: Belegart der Regel; label z. B. „Auftrag erledigt, noch keine
        Rechnung“. `scope.filter(stmt, id, tag)` grenzt die Abfrage ein, auch um ausgeblendete
        Belege. write: Recht für „Passt so“ (seit 0.78), sonst `….write` zu `permission`."""
        from ..flow import OPEN_ENDS, OpenEnd

        module = self._module()
        key = f"{module}.{name}"
        OPEN_ENDS[key] = OpenEnd(
            key,
            module,
            label,
            kind,
            permission,
            fn,
            order,
            write or permission.removesuffix(".read") + ".write",
        )

    def add_correspondence(self, name: str, fn, *, permission: str) -> None:
        """Schriftstücke für die Karte „Schriftverkehr“ in der Kundenakte (seit 0.76):
        `async fn(session, auth, party_id, scope: core_api.CorrespondenceScope)` liefert die
        neuesten `scope.limit` als `core_api.CorrespondenceItem` (`kind` = `<modul>.<name>`)."""
        from ..correspondence import CORRESPONDENCE, Source

        module = self._module()
        CORRESPONDENCE[f"{module}.{name}"] = Source(module, permission, fn)

    def add_party_documents(self, name: str, fn, *, permission: str) -> None:
        """Belege eines Kunden (seit 0.76), z. B. als Anhang einer Mail: `async fn(session,
        party_id)` liefert `core_api.PartyDocument`, mit `file_id` nur bei fertigem PDF."""
        from ..correspondence import DOCUMENTS, Source

        module = self._module()
        DOCUMENTS[f"{module}.{name}"] = Source(module, permission, fn)

    def add_menu_item(
        self,
        label: str,
        path: str,
        icon: str = "",
        order: int = 100,
        permission: str = "",
        group: str = "weitere",
        parent: str | None = None,
        count: Callable[[AsyncSession], Awaitable[int]] | None = None,
    ) -> None:
        """Eintrag in der Sidebar. group: Bereich aus `MENU_GROUPS` (stammdaten, einkauf,
        produktion, warenwirtschaft, verkauf, finanzen, system; „lager“ gilt als
        warenwirtschaft); order sortiert innerhalb des Bereichs. parent: Pfad eines anderen
        Eintrags, unter dem dieser als Unterpunkt steht (seit 0.39; fehlt der Hauptpunkt, z. B.
        mangels Recht, steht er als normaler Eintrag im Bereich). count: `async fn(session) ->
        int`, die Zahl steht neben dem Eintrag und am Symbol des Bereichs, 0 zeigt nichts (seit
        0.68)."""
        module = self._module()
        group = MENU_GROUP_ALIASES.get(group, group)
        if group not in MENU_GROUPS:
            log.warning("Modul %s: unbekannter Menübereich %r, nehme „Weitere“", module, group)
            group = "weitere"
        self.menu.append(
            MenuItem(
                label=label,
                path=path,
                module=module,
                icon=icon,
                order=order,
                permission=permission,
                group=group,
                parent=parent,
                count=count,
            )
        )


def require_module(module: str):
    """Abhängigkeit: Modul muss im Mandanten des Benutzers aktiv sein, sonst 404."""
    from fastapi import HTTPException, status

    from ..deps import Session
    from .tenant import active_modules

    async def guard(session: Session) -> None:
        if module not in await active_modules(session):
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, "Modul ist in diesem Mandanten nicht aktiv"
            )

    return guard


class AuvoModule:
    """Jedes Modul erbt hiervon und setzt `manifest`.

    Ein Modul wird im eigenen Paket (z. B. auvo-erp-erechnung) über einen
    Entry Point in der Gruppe "auvo_erp.modules" bekannt gemacht.
    """

    manifest: ClassVar[ModuleManifest]
    # Ordner mit den Alembic-Migrationen des Moduls (eigener Zweig), z. B.
    # `Path(__file__).parent / "migrations"`; None = keine eigenen Tabellen
    migrations: ClassVar[Path | None] = None
    # Ordner mit dem Frontend-Teil (index.tsx mit `routes`), z. B.
    # `Path(__file__).parent / "frontend"`; None = keine eigene Oberfläche
    frontend: ClassVar[Path | None] = None

    def register(self, ctx: ModuleContext) -> None:
        """Routen, Rechte und Menüeinträge anmelden."""
