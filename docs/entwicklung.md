# Entwicklung

Diese Seite beschreibt, wie der Kern aufgebaut ist, wie man ihn lokal betreibt und welche
Regeln für Kern und Module gelten. Module entwickeln: [`module.md`](module.md). Design:
[`design/README.md`](design/README.md). Mitwirken: [`../CONTRIBUTING.md`](../CONTRIBUTING.md).

## Sprache

- Oberflächentexte, Fehlermeldungen der API, Docstrings und Kommentare auf Deutsch.
  Bezeichner im Code (Variablen, Funktionen, Tabellen) auf Englisch.
- Commit-Nachrichten auf Deutsch, kurz, im Imperativ („Kundenliste: Filter nach Rolle“).

## Voraussetzungen

- Linux (entwickelt unter Debian 13), Python ab 3.12 mit [uv](https://docs.astral.sh/uv/),
  Node.js 26 (z. B. über fnm), PostgreSQL 17.
- Der PostgreSQL-Cluster muss UTF-8 sein (z. B.
  `pg_createcluster 17 main --locale de_DE.UTF-8 --encoding UTF8`).
- Für PDF-Belege LibreOffice Writer ohne Oberfläche (`libreoffice-writer-nogui`) und
  `fonts-liberation`.
- Die Entwicklungsdienste (automatisches Neuladen, kein HTTPS, kein Reverse-Proxy) sind nicht für das
  Internet gedacht. Betrieb: [`betrieb.md`](betrieb.md).

## Einrichten

### Datenbank

Der Kern arbeitet mit drei Datenbankrollen:

| Rolle | Zweck | Datei |
| --- | --- | --- |
| `auvo` | Eigentümerin der Tabellen: Migrationen und Aufräumen | `~/.auvo-db.env` (`MIGRATION_DATABASE_URL`) |
| `auvo_app` | Laufzeit von API und Worker, nur Datenrechte, Row-Level Security gilt immer | `~/.auvo-db.env` (`DATABASE_URL`) |
| `auvo_test` | nur die Testdatenbank, kommt nicht an die Entwicklungsdatenbank | `~/.auvo-test-db.env` |

```bash
sudo -u postgres createuser auvo
sudo -u postgres createdb -O auvo auvo_erp
sudo -u postgres createdb -O auvo auvo_erp_test
# Ausgangspunkt für das Skript (Host und Port werden daraus gelesen)
echo "DATABASE_URL=postgresql+psycopg://auvo@localhost:5432/auvo_erp" > ~/.auvo-db.env
chmod 600 ~/.auvo-db.env
deploy/setup-db-roles.sh   # legt die Rollen an, vergibt neue Passwörter, schreibt beide Dateien
```

Ist auf dem Rechner auch der Betrieb eingerichtet (`deploy/production/install.sh`), nutzt die
Entwicklung stattdessen die Datenbank `auvo_erp_dev` mit der Rolle `auvo_dev`.

Das Skript ist wiederholbar und gibt keine Passwörter aus. Die Zugangsdateien gehören nie ins
Repository.

### Geheimer Schlüssel

`AUVO_SECRET_KEY` in `~/.auvo-secret.env` (Rechte 600) verschlüsselt Zwei-Faktor-Geheimnisse,
Mailpasswörter und geheime Moduleinstellungen (je Zweck ein eigener Schlüssel per HKDF):

```bash
umask 077
echo "AUVO_SECRET_KEY=$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')" > ~/.auvo-secret.env
```

Geht der Schlüssel verloren oder wird er getauscht, müssen alle Benutzer Zwei-Faktor neu
einrichten (`auvo-erp user reset-mfa`) und Mailpasswörter neu eingeben.

### Erster Start

```bash
uv sync                                              # im Wurzelordner: Kern und alle Module
cd backend
uv run auvo-erp migrate                              # Migrationen von Kern und Modulen
uv run auvo-erp user create-admin <email> "<Name>"   # erster Zugang (fragt das Passwort)
cd ../frontend
npm install
```

Links in Mails bauen auf `AUVO_PUBLIC_URL` auf (Standard `http://localhost:5173`).

## Befehle

```bash
# Wurzelordner
uv sync                                   # Abhängigkeiten von Kern und Modulen (Workspace)
python3 scripts/version.py                # Versionen prüfen; mit Argument (0.42.0) überall setzen

# Backend (Kern)
cd backend
uv run auvo-erp migrate                   # Migrationen von Kern und installierten Modulen
uv run uvicorn auvo_erp.main:create_app --factory --reload --port 8000   # nur ohne Dienst
uv run pytest                             # Tests des Kerns (Testdatenbank aus ~/.auvo-test-db.env)
uv run pytest ../modules/lager/tests      # Tests eines Moduls, je Modul ein eigener Lauf
uv run ruff check src tests alembic && uv run ruff format src tests alembic
(cd ../modules/lager && uv run ruff check src tests && uv run ruff format src tests)   # je Modul
uv run auvo-erp --help                    # Verwaltung: Mandanten (tenant …), Benutzer (user …)
uv run auvo-erp purge                     # Audit-Log, Mails, Briefe, Module nach Fristen aufräumen
uv run auvo-erp purge --dry-run           # nur zählen, was die Module löschen würden
uv run auvo-erp worker                    # Postausgang, Aufgaben der Module
uv run auvo-erp modules frontend          # Frontend-Teile der Module nach frontend/src/modules kopieren
uv pip install --no-deps -e ../examples/auvo-erp-hallo   # Beispielmodul (danach API neu starten)
uv run pytest ../examples/auvo-erp-hallo/tests # Tests eines Moduls mit dem Plugin auvo_erp.testing

# Frontend
cd frontend
npm run dev                               # Vite auf :5173, leitet /api an :8000 weiter
npm run build                             # Typprüfung + Build
npm run lint                              # oxlint (React-Hooks, Barrierefreiheit, TypeScript)
npm test                                  # Vitest (jsdom, fetch nachgebildet)
```

Die Datenbanktests nutzen die eigene Testdatenbank `auvo_erp_test` und **leeren sie bei jedem
Lauf**. Tests laufen gegen echtes PostgreSQL, nie gegen SQLite und nie gegen die
Entwicklungsdatenbank.

Vor jedem Pull Request müssen grün sein: Backend-Tests, Ruff, `npm run lint`, `npm test` und
`npm run build`. Dieselben Prüfungen laufen in der CI (`.github/workflows/ci.yml`) für jeden
Pull Request (geprüft wird der Stand nach dem Merge) und von Hand über „Run workflow“.
Bei Pull Requests testet sie im Backend nur, was die Änderung betreffen kann
(`scripts/ci_umfang.py`): geänderte Module und alle, die sie im Code oder in Tests verwenden; bei
Kern, Bibliotheken, CI und allem Unbekannten alles, bei reinen Frontend- und Doku-Änderungen nichts.
Von Hand gestartet läuft immer alles.
Ruff je Paket im eigenen Ordner aufrufen (`backend`, `modules/<name>`): Jedes Paket hat seine
eigenen Einstellungen.

### Dienste

API, Frontend und Worker laufen als systemd-Benutzerdienste (Vorlagen in `deploy/systemd/`).
Nicht zusätzlich von Hand starten, sonst sind die Ports belegt. Die API lädt bei Codeänderungen
automatisch neu. Das Frontend läuft als Build: `auvo-erp-web` baut beim Start mit `vite build`
nach `frontend/dist/` und liefert das mit `vite preview` aus, ohne automatisches Neuladen.

```bash
cp deploy/systemd/auvo-erp-*.service deploy/systemd/auvo-erp-*.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now auvo-erp-api auvo-erp-web auvo-erp-worker auvo-erp-audit-purge.timer
sudo loginctl enable-linger "$USER"              # Start beim Hochfahren ohne Anmeldung

systemctl --user status auvo-erp-api auvo-erp-web auvo-erp-worker
systemctl --user restart auvo-erp-api            # z. B. nach `uv sync` oder Änderungen an config.py
systemctl --user restart auvo-erp-worker         # nach Änderungen am Mailversand oder an Modulen
systemctl --user restart auvo-erp-web            # nach Änderungen am Frontend (baut neu, rund 1 s)
journalctl --user -u auvo-erp-api -f             # Logs (Vite: -u auvo-erp-web)
```

Das Kundenportal ist ein eigener Dienst auf Port 8001: `auvo-erp-portal.service` ebenso kopieren und
aktivieren. Seine Adresse kennt die API aus `AUVO_PORTAL_URL` in `auvo-erp-api.service`. Er baut die Seite beim Start; mit Neuladen: `npm run dev:portal` (Port 5174).

Zum Arbeiten an der Oberfläche mit Neuladen: `systemctl --user stop auvo-erp-web`, dann
`npm run dev` (gleicher Port, gleiche Weiterleitung), danach den Dienst wieder starten. Der Dienst
baut ohne Typprüfung, damit ein Typfehler die Oberfläche nicht abschaltet; `npm run build` mit
`tsc` bleibt vor jedem Pull Request Pflicht.

Ports: API 8000, Frontend 5173, beide nur auf 127.0.0.1. Der API-Dienst startet mit
`uv run --no-sync`; nach neuen Abhängigkeiten `uv sync` im Wurzelordner ausführen und die
Dienste neu starten. Der Aufräumlauf (`auvo-erp-audit-purge.timer`) läuft täglich um 03:15.

## Aufbau

```
pyproject.toml      Workspace-Wurzel = Metapaket „auvo-erp“ (hängt von Kern und allen Modulen ab)
uv.lock             eine Sperrdatei für alles
scripts/version.py  gemeinsame Version setzen und prüfen
modules/<name>/     Module: pyproject.toml, src/auvo_erp_<name>/ (Code, migrations/,
                    frontend/), tests/, README.md
backend/src/auvo_erp/
  main.py           App-Fabrik create_app(): lädt Module, bindet Router ein
  config.py         Einstellungen (Präfix AUVO_, liest ~/.auvo-db.env und ~/.auvo-secret.env)
  db.py, deps.py    SQLAlchemy 2 async (psycopg 3), Session-Abhängigkeit (bindet den Mandanten)
  cli.py            Kommandozeile `auvo-erp`
  tenants/          Mandanten, Mandant je Transaktion (RLS); numbers.py (Nummernkreise)
  auth/             Anmeldung, Sitzungen, Einmal-Links, Benutzer, Zwei-Faktor (mfa.py)
  dashboards/       Dashboards je Benutzer und Bereich, Vorlagen je Rolle
  preferences/      persönliche Einstellungen je Benutzer und Mandant
  access/           Rollen, Gruppen, Rechte: Katalog, Systemrollen, require()
  models.py         load_all_models(): jede neue Kern-Tabelle hier registrieren (für Alembic)
  modules/          Modulsystem: Manifest, AuvoModule, ModuleContext, Registry, Frontend-Teile,
                    Hintergrundaufgaben, Aufräumen, Einstellungen, Modul ersetzt Modul
  core_api.py       Schnittstelle für Module (Parteien, Nummern, Dateien, Mail, Audit, Belege)
  migrations.py     Migrationen von Kern und Modulen (`auvo-erp migrate`, Zweig je Modul)
  testing.py        pytest-Plugin für Kern und Module (Fixtures db_url, api, anon …)
  imports/          Import aus CSV und Excel: Datei lesen, Zuordnung, Probelauf, Bericht
  parties/          Kundenstamm: Parteien, Ansprechpartner, Adressen, Bankverbindungen, Import
  letters/          Briefe an Kunden und Briefvorlagen
  iban.py           IBAN/BIC prüfen und formatieren
  fields/           Eigene Felder: Definitionen und Prüfung der Werte in `custom`
  audit/            Audit-Log: record(), automatische Änderungsprotokolle (audited()), purge
  mail/             Mailversand: Konten je Zweck, Vorlagen, Postausgang, Worker, Kundenmail
  files/            Dateiablage: save_file()/read_file() (verschlüsselt in der Tabelle `files`)
  documents/        Belege: Firmendaten, Belegarten, Dokumentvorlagen, ODT-Renderer, GiroCode,
                    PDF per LibreOffice, Belegpositionen (lines.py)
  migration_utils.py  tenant_column(), enable_rls(), adopt_table() für Migrationen
  crypto.py         Verschlüsselung mit AUVO_SECRET_KEY
  portal.py         Kundenportal als eigener Prozess: nur Routen aus ctx.add_portal_router
  api/system.py     /api/health, /api/modules, /api/menu
backend/alembic/    Migrationen des Kerns (branch_label "core")
backend/tests/      pytest
frontend/portal/    Seite des Kundenportals, eigener Build ohne Code des ERP (dist-portal/)
frontend/src/
  App.tsx           Routen; Seiten per lazyPage() nachgeladen
  module-api.ts     Schnittstelle für Frontend-Teile der Module (Alias `@auvo/core`)
  dashboard/        Dashboard: Widget-Typen, Katalog, Raster, Kern-Widgets
  lines/            Belegpositionen: Vorschau der Summen, Positionseditor
  modules.ts        Routen der Module aus src/modules/<id>/index.tsx
  modules/          kopierte Frontend-Teile der Module (nicht versioniert)
  test/             Testhilfen: mockApi(), renderPage()
  api/              http.ts (Fehler mit Feldzuordnung), Abfragen mit TanStack Query
  components/       Layout, UI- und Formularbausteine, Detailseiten, Listen, Dialoge
  pages/            Seiten des Kerns
  index.css         Design-Tokens (@theme)
examples/auvo-erp-hallo/   Beispielmodul = Vorlage für Module von Dritten
```

## Neues Modul im Repository

1. Ordner `modules/<name>/` nach dem Vorbild eines bestehenden Moduls anlegen: `pyproject.toml`
   (Paket `auvo-erp-<name>`, Entry Point `auvo_erp.modules`, Abhängigkeiten auf
   `auvo-erp-core` und andere Module mit `==<version>`), `src/auvo_erp_<name>/` mit
   `__init__.py` (`__version__`, Manifest mit `core="==<version>"`), `tests/`, `README.md`.
2. In der Wurzel-`pyproject.toml` unter `dependencies` und `[tool.uv.sources]` eintragen, dann
   `uv lock` und `uv sync`.
3. Regeln und Schnittstellen wie in [`module.md`](module.md); `tests/test_modulgrenzen.py` prüft
   die Importe.

## Architekturregeln

- **Kern klein halten.** Kern = Parteien, Benutzer und Rechte, eigene Felder, Audit-Log,
  Datenschutz, Modulverwaltung, gemeinsame Bausteine (Belege, Mail, Dateien). Alles Fachliche
  (Rechnungen, Bank, Lager …) ist ein Modul in `modules/<name>` (Paket `auvo-erp-<name>`).
- **Module** sind Python-Pakete mit Entry Point `auvo_erp.modules`, erben von `AuvoModule` und
  registrieren sich nur über `ModuleContext` (Routen unter `/api/<id>/`, Rechte mit Präfix
  `<id>.`, Menüeinträge, Nummernkreise `<id>.<name>`). Sie nutzen den Kern nur über
  `auvo_erp.core_api` bzw. im Frontend `@auvo/core`; was dort steht, bleibt in einer
  Hauptversion stabil. Fremdschlüssel aus Modultabellen auf Kerntabellen sind erlaubt, Lesen
  und Schreiben nicht (nur über `core_api`); Tabellen anderer Module gar nicht. Eigene
  Migrationen als Alembic-Zweig. Jedes Modul ist abschaltbar; ein Fehler darf den Kern nicht
  stoppen. Anleitung: [`module.md`](module.md).
- **Die API ist die einzige Stelle**, an der Rechte, Prüfregeln und Datenschutz durchgesetzt
  werden. Validierung in Pydantic-Schemas, Fehlertexte auf Deutsch.
- **Datenbankrollen:** App und Worker verbinden sich als `auvo_app` (keine Eigentümerin: RLS
  gilt immer, keine DDL, Audit-Log nur SELECT/INSERT). Migrationen und `auvo-erp purge` laufen
  über `settings.owner_database_url`. Tabellen, die nur angefügt werden dürfen, in ihrer
  Migration per `REVOKE` einschränken (wie `audit_log`).
- **Migrationen** werden von Hand geschrieben und müssen exakt zum Modell passen
  (`test_migration_entspricht_dem_modell`). Arten und Status als `String` + `CHECK`, keine
  PostgreSQL-ENUMs.
- **Mandanten:** Jede Tabelle mit Mandantenbezug erbt von `TenantScoped` (Spalte `tenant_id`,
  Standardwert `auvo_current_tenant()`) und bekommt Row-Level Security mit `ENABLE` + `FORCE`
  und der Policy `tenant_isolation` (`enable_rls()`, `tenant_column()`; `test_rls_waechter`
  prüft alle Tabellen). Eindeutigkeit immer je Mandant (`UNIQUE (tenant_id, …)`). Nummern nur
  über `issue(session, "<kreis>")`, nie über Sequenzen.
- **Anmeldung:** Jede Route außer `PUBLIC_ROUTES` verlangt eine Anmeldung
  (`test_alle_routen_geschuetzt`). Ändernde Anfragen brauchen den Header
  `X-Requested-With: AuvoERP` (CSRF-Schutz). Tabellen ohne RLS (`users`, `memberships`,
  `sessions`, `user_tokens`) nur über `GlobalSession` und immer ausdrücklich auf
  `auth.tenant_id` einschränken.
- **Zwei-Faktor:** Pflicht für Administratoren und jedes Verwaltungsrecht (`MFA_PERMISSIONS`
  in `auth/mfa.py`, Modulrechte mit `mfa=True`).
- **Konten über Mandanten (`auth/guards.py`):** Ein Konto ist global. Globale Eigenschaften
  (Passwort, E-Mail, Name, Zwei-Faktor) darf die Verwaltung nur ändern, wenn sie in jedem
  Mandanten des Kontos Administrator ist; Zugänge nur bei Benutzern ohne Rechte, die man selbst
  nicht hat. Bestehende Konten werden eingeladen, nie still aufgenommen.
- **Rechte:** Jede Route verlangt ein Recht über `dependencies=[require("<bereich>.<aktion>")]`
  (`test_ohne_rolle_nur_eigene_routen`). Lesende Rechte enden auf `.read`. Vergeben werden
  darf nur, was man selbst hat; es muss immer ein aktiver Administrator bleiben. Die Oberfläche
  blendet mit `useCan()` nur aus, sie entscheidet nie selbst.
- **Audit-Log:** Tabelle `audit_log` ist nur anfügbar. Fachdaten-Modelle mit
  `audited(Model, AuditSpec(...))` anmelden, dann werden Anlegen, Ändern (Alt/Neu je Feld) und
  Löschen in derselben Transaktion protokolliert. Anmeldung, Benutzer und Rechte ausdrücklich
  mit `record(...)`. Lesen braucht `audit.view`.
- **Mail:** Kern und Module senden nie direkt, sondern reihen ein (`send_template()` bzw.
  `enqueue()`); der Worker sendet. Links in Mails immer mit `settings.public_url`. TLS immer
  mit Zertifikatsprüfung.
- **Dateien:** Nur über `files/service.py` speichern und lesen. Jede Datei hat einen `purpose`,
  über den sie aufgeräumt wird. Downloads immer als `application/octet-stream` mit
  `Content-Disposition: attachment` und `nosniff`.
- **Datenschutz:** Neue personenbezogene Felder brauchen Zweck, Rechtsgrundlage und
  Löschregel. Archivieren statt Löschen. Keine Anfragen an Dritte aus dem Frontend (Schriften,
  Skripte, Tracking).
- **Belege** nur über `render_document()` (für Module `core_api.render_document`), PDF nur
  über `odt_to_pdf()`. Mitgelieferte Vorlagen werden im Code erzeugt; keine echten Belege oder
  Kundendaten ins Repository, Testdaten immer erfinden.
- **Belege sind unveränderbar (GoBD):** Nach dem Festschreiben nur Storno oder Korrekturbeleg.
  Rechnungsnummern lückenlos.
- **Aufbewahrungsfristen** sind Konfiguration, keine Konstanten.
- **Rechtliche Angaben** (Fristen, E-Rechnungspflicht, Standards) ändern sich: vor Änderungen
  den aktuellen Stand prüfen und die Quelle im Code oder README nennen.
- **Frontend:** nur Design-Tokens aus `index.css`, keine festen Farbwerte (sonst
  bricht die helle Ansicht); Aktives (Menü, Tabs, Umschalter) mit Fläche
  hervorheben, nie mit Akzentlinie oder Unterstrich; barrierearm (Labels, `aria-label` an
  Icon-Buttons, Tastaturbedienung); keine erfundenen Beispieldaten in der Oberfläche. Eingaben
  aus `form.tsx` in `<Field>`. Neue Seiten in `App.tsx` mit `lazyPage()`, Systemseiten in
  `SYSTEM_SECTIONS`. Knöpfe neben Feldern in `<FieldAction>`, Zeile mit `items-start`. Seiten
  aus den Bausteinen bauen (`DetailHeader`/`DetailTabs`, `SearchBar`, `FilterChips`,
  `Pagination`, `Badge`, `PartyPicker`); lange Seiten in Tabs aufteilen. Rückfragen nur über
  `useDialog()`, nie `window.confirm`/`alert`/`prompt`. Bearbeitungsformulare nie per
  `useEffect` mit geladenen Daten füllen: äußere Komponente lädt, innere
  (`<XEditor key={id} existing={data} />`) startet mit `useState(aus den Daten)`.

## Bekannte Stolpersteine

- PostgreSQL-Cluster mit `SQL_ASCII`: psycopg liefert Bytes statt Text („cannot use a string
  pattern on a bytes-like object“). Cluster mit UTF-8 neu anlegen.
- `uv sync` entfernt Pakete, die nicht zum Workspace gehören (z. B. das per `uv pip install`
  eingespielte Beispielmodul): danach neu installieren.
- Der API-Dienst beobachtet nur `backend/`: nach Änderungen an einem Modul den Dienst neu
  starten, nach Frontend-Änderungen eines Moduls `auvo-erp modules frontend`.
- Testsuiten verschiedener Module nie in einem pytest-Lauf: Jedes Modul hat eine eigene
  `conftest.py` mit gleichnamigen Fixtures.
- `alembic upgrade head` kennt nur den Kern; sobald ein Modulzweig migriert ist, immer
  `auvo-erp migrate`.
- Tests leeren vor jedem Test alle Mandanten (`TRUNCATE tenants CASCADE`) und legen den
  Mandanten `standard` neu an. Tabellen ohne Mandantenbezug in `reset_tenants` ergänzen.
- `SET LOCAL`/`set_config(…, true)` gilt nur bis zum Ende der Transaktion. Der Mandant wird
  über den Hook `after_begin` bei jeder Transaktion neu gesetzt. Eigene Verbindungen (Skripte,
  Tests) müssen `app.tenant_id` selbst setzen, sonst sind die Tabellen leer.
- FastAPI bindet Router verzögert ein: Routen über `app.openapi()["paths"]` aufzählen, nicht
  über `app.routes`.
- `email-validator` lehnt reservierte Endungen wie `.test` ab: in Tests `example.com` nehmen.
- Tests: `Settings(cookie_secure=False)`, sonst schickt der TestClient das Cookie nicht zurück.
  Fixtures: `api` = angemeldeter Admin, `anon` = nicht angemeldet, `add_user()`,
  `assign_role()`, `add_tenant()` (legt Systemrollen an). `login()` markiert einen verlangten
  zweiten Faktor direkt als erledigt; bekommt ein angemeldeter Test-Client später eine
  Verwaltungsrolle, vorher `enable_mfa()` aufrufen.
- `audit_log` mit RLS: INSERT … RETURNING verlangt die SELECT-Policy. Deshalb ID und
  Zeitpunkt in Python (`eager_defaults=False`).
- Zeit: `auvo_erp` legt beim Import die deutsche Zeit für Programm und Datenbankverbindungen fest.
  `date.today()` und `func.current_date()` stimmen damit. Das Datum eines Zeitstempels immer über
  `wert.astimezone().date()` bilden, nie über `wert.date()`: neu erzeugte Werte stehen in UTC.
- Nach `session.rollback()` sind geladene Objekte abgelaufen; ein Attributzugriff scheitert in
  async mit `MissingGreenlet`. Benötigte Werte vorher in Variablen merken.
- `memberships.accepted_at` hat absichtlich keinen Standardwert: SQLAlchemy lässt ein
  ausdrücklich gesetztes `None` bei Spalten mit `server_default` weg.
- Uploads brauchen `python-multipart`. Formulardaten kommen als JSON-Text im Feld `data`;
  Fehler mit `raise_errors()` an `body.<feld>` melden. Im Frontend `http.upload(path, formData)`.
- pytest zeigt bei Fehlern die Argumente der Testfunktionen, darunter `db_url` mit Passwort.
  Deshalb `--tb=short` und `MaskedUrl`; Tests nie mit `assert db_url == …` prüfen.
- PostgreSQL meldet Fehler in der Sprache des Clusters: in Tests die Fehlerklasse prüfen,
  nicht den Text.
- `ALTER DEFAULT PRIVILEGES` ohne `IN SCHEMA` verwenden: Die Tests löschen das Schema `public`
  bei jedem Lauf.
- Eigene Felder im Frontend beim Bearbeiten nur geänderte Schlüssel senden (`customPayload`).
- TypeScript 7 (nativer Compiler) hat keine JS-API: deshalb oxlint statt ESLint.
- Es gibt keine Prettier-Konfiguration; Dateien nicht mit Prettier umformatieren, Stil von Hand
  halten (etwa 120 Zeichen).
- Vitest: Testdaten mit dem API-Typ deklarieren (`const ROLE: Role = …`), sonst fehlen Felder
  unbemerkt. `mockApi({"POST /api/…": () => [status, body]})` ersetzt `fetch`.
- Frontend-Teile der Module liegen nach `auvo-erp modules frontend` unter
  `frontend/src/modules/<id>/` und laufen durch oxlint, TypeScript und Vitest des Kerns.
- Tailwind 4 überspringt Dateien aus `.gitignore`, also auch `frontend/src/modules/*/`. Sie
  kommen über `@source "./modules/*/"` in `index.css` dazu; nur diese Schreibweise wirkt.
- Vite übernimmt Änderungen an `vite.config.ts` nicht immer von selbst: Dienst neu starten.
- Rechenregeln für Belege gibt es zweimal: `documents/lines.py` (verbindlich) und
  `frontend/src/lines/calc.ts` (Vorschau). Immer gemeinsam ändern.
- Nummernkreise, Belegarten und Feldobjekte liegen in globalen Tabellen; `activate()` entfernt
  beim Start alle Schlüssel mit Punkt (= aus Modulen). Kern-Schlüssel nie mit Punkt anlegen.
- Sperren über `pg_advisory_lock` nie über eine ORM-Sitzung halten, sondern über eine eigene
  Verbindung (`engine.connect()`).
- Alle Module teilen eine SQLAlchemy-Registry (`core_api.Base`). Gleiche Klassennamen in zwei
  Modulen machen Beziehungen mehrdeutig (500 „Multiple classes found for path“). Modellklassen
  deshalb mit fachlichem Präfix benennen (`Purchase…`, `QuoteTextBlock`);
  `test_installierte_module_mit_eindeutigen_modellklassen` prüft das.
- Neue Listen mit Schlüsseln aus Modulen mit `visible(key, await active_modules(session))`
  filtern.
- Ab `md` scrollt nur `<main>`, nicht das Fenster: `window.scrollTo` wirkt dort nicht;
  `sticky top-0` bezieht sich auf den Inhaltsbereich.
