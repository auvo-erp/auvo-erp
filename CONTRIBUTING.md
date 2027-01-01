# Mitwirken

Danke für dein Interesse an AuVo ERP! Das Projekt ist noch jung; Fehlerberichte, Fragen und
Pull Requests sind willkommen.

## Fehler und Vorschläge

- Fehler und Wünsche als Issue melden, mit dem betroffenen Modul im Titel.
- **Sicherheitslücken nie als öffentliches Issue**, sondern wie in [`SECURITY.md`](SECURITY.md)
  beschrieben.
- Keine echten Kunden- oder Geschäftsdaten in Issues, Logs oder Testdaten.

## Grundregeln

- **Kern klein halten.** Neue Fachfunktionen gehören in ein Modul (`auvo-erp-<name>`), nicht in
  den Kern.
- **Module sprechen nur über die Kern-Schnittstelle** (`auvo_erp.core_api`, `@auvo/core`) und
  öffentliche Schnittstellen anderer Module miteinander, nie direkt über fremde Tabellen.
- **Datenschutz:** Neue personenbezogene Felder brauchen Zweck, Rechtsgrundlage und Löschregel.

## Pull Requests

- Ein Thema pro Branch (`feature/<thema>`), Pull Request gegen `main`.
- Kern und Module liegen in einem Repository: Eine Änderung über mehrere Module ist ein Pull
  Request.
- Größere Änderungen vorher in einem Issue besprechen.
- Sprache: Oberfläche, Fehlermeldungen und Kommentare auf Deutsch, Bezeichner im Code auf
  Englisch. Commit-Nachrichten auf Deutsch oder Englisch, kurz und im Imperativ
  („Modulregistry: Zyklen erkennen“).
- Neue Funktionen mit Tests: Backend mit pytest gegen PostgreSQL, Frontend mit Vitest.
- Vor dem Pull Request grün: `uv run pytest`, `uv run ruff check` und `uv run ruff format`,
  `npm run lint`, `npm test`, `npm run build`.
- Neue Version und Eintrag in `CHANGELOG.md` gehören zum Pull Request (0.x: neue Funktion =
  Minor, Fehlerbehebung = Patch). Kern und Module haben eine gemeinsame Version; überall setzen:
  `python3 scripts/version.py <version>`, danach `uv lock`. Nach dem Merge entsteht daraus von selbst
  ein Release; der Text ist der oberste Abschnitt im Changelog.

Einrichtung, Architekturregeln und bekannte Stolpersteine: [`docs/entwicklung.md`](docs/entwicklung.md).
Module entwickeln: [`docs/module.md`](docs/module.md).

## Lizenz

Beiträge stehen unter derselben Lizenz wie das Projekt (GPL-3.0-or-later).
