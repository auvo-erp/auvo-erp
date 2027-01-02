# AuVo ERP

Modulares Open-Source-ERP/CRM für kleine Unternehmen in Deutschland: Kundenstamm, Angebote,
Aufträge, Rechnungen mit E-Rechnung, Einkauf, Bank, Lager und Buchhaltung (EÜR,
Umsatzsteuer-Voranmeldung), mandantenfähig und auf Deutsch.

> **Stand:** in Entwicklung, im ersten Betrieb produktiv im Einsatz. Schnittstellen können sich
> innerhalb von 0.x ändern. Die Entwicklungsdienste sind nicht für das Internet
> gehärtet, für den Betrieb siehe [`docs/betrieb.md`](docs/betrieb.md).
>
> AuVo ERP ersetzt keine Steuer- oder Rechtsberatung und kommt ohne Gewährleistung (siehe
> [Lizenz](#lizenz)). Zahlen für das Finanzamt bitte selbst prüfen.

Backend: Python mit FastAPI, SQLAlchemy 2 und PostgreSQL · Frontend: React, Vite, TypeScript,
Tailwind CSS · Lizenz: GPL-3.0-or-later.

## Aufbau

Ein Repository, eine Version: der Kern in [`backend/`](backend) und [`frontend/`](frontend), die
fachlichen Module in [`modules/`](modules). Der Kern bleibt klein; alles Fachliche ist ein Modul,
das sich je Mandant ein- und ausschalten lässt und den Kern nur über seine Schnittstelle nutzt.
Module von Dritten bindet derselbe Mechanismus ein (Entry Points, siehe
[`docs/module.md`](docs/module.md)).

## Was der Kern kann

- **Kunden und Lieferanten:** Firmen, Einzelunternehmer, Privatpersonen; Ansprechpartner,
  Adressen, Bankverbindungen; eigene Felder; Briefe (PDF) und Mails aus der Kundenakte;
  Kennzahlen und Belege der Module in der Akte.
- **Import:** Kunden, Lieferanten und Artikel aus CSV und Excel, mit Spaltenzuordnung und
  Probelauf.
- **Benutzer und Sicherheit:** Anmeldung mit Argon2id, Zwei-Faktor (TOTP) Pflicht für
  Verwaltungsrechte, Rollen, Gruppen und Rechte je Mandant, Schutz vor Rechteausweitung.
- **Mandanten:** Row-Level Security in PostgreSQL, getrennte Datenbankrollen für Laufzeit und
  Migrationen.
- **Audit-Log:** unveränderbar, Änderungen an Fachdaten mit Alt/Neu je Feld, Aufbewahrung nach
  Fristen.
- **Datenschutz:** Auskunft als PDF und Datei, Löschung mit Vorschau, Sperre bis zum Ende der
  Aufbewahrungsfrist, Anfragen mit Frist, Aufräumen nach Freigabe, Verarbeitungsverzeichnis.
- **Mail:** eigener SMTP-Server je Zweck, Vorlagen, Postausgang mit Worker.
- **Belege:** Firmendaten, Dokumentvorlagen im ODT-Format (Platzhalter wie in Dolibarr),
  PDF/A-3 per LibreOffice, GiroCode, gemeinsame Rechenregeln für Belegpositionen.
- **Oberfläche:** Navigation nach Bereichen mit Favoriten, globale Suche, Dashboards mit Widgets
  je Bereich, Belegfluss vom Angebot bis zur Zahlung, helle und dunkle Ansicht,
  gemeinsame Bausteine für Listen und Detailseiten.
- **Modulplattform:** Migrationen je Modul, Einstellungen, Hintergrundaufgaben, Aufräumen nach
  Fristen, Karten und Tabs auf Seiten anderer Module, Module zusammenlegen.

Alle Änderungen je Version: [`CHANGELOG.md`](CHANGELOG.md) und
[Releases](https://github.com/auvo-erp/auvo-erp/releases).

## Module

| Modul | Inhalt |
| --- | --- |
| [artikel](modules/artikel/README.md) | Artikel mit Varianten, Dienstleistungen, Warengruppen, Merkmale, Lieferantenartikel |
| [angebote](modules/angebote/README.md) | Angebote mit Positionen und Textbausteinen, PDF und Mail, Annahme online über das Kundenportal |
| [auftraege](modules/auftraege/README.md) | Aufträge aus Angeboten, Teillieferungen mit Lieferscheinen, Dateien, Versand (Labels über Sendcloud), Freigabe durch den Kunden, Übergabe an die Rechnung |
| [rechnungen](modules/rechnungen/README.md) | Rechnungen nach GoBD mit Abschlägen und Teilrechnungen, E-Rechnung (ZUGFeRD, XRechnung), EU, Drittland und § 13b, Mahnwesen, Zahlungen |
| [eingangsrechnungen](modules/eingangsrechnungen/README.md) | Lieferantenrechnungen und Kleinbelege erfassen, importieren (Upload, Postfach) und kontieren, auch aus dem Ausland; Überweisungen vorbereiten |
| [bank](modules/bank/README.md) | Kontoauszüge (CAMT, CSV, Excel, FinTS) und PayPal einlesen, Zahlungen zuordnen, überweisen über FinTS (braucht eine eigene, kostenlose Registrierung) |
| [lager](modules/lager/README.md) | Bestand, Wareneingang, Inventur, Reservierung für Aufträge |
| [bestellungen](modules/bestellungen/README.md) | Bestellungen an Lieferanten: Bedarf, Webshop-Liste oder Mail mit PDF, offene Lieferungen |
| [buchhaltung](modules/buchhaltung/README.md) | Kontenrahmen SKR03, Einnahmenüberschussrechnung (EÜR), Anlagenverzeichnis, Fahrten, Jahresabschluss-Check, Umsatzsteuer-Voranmeldung, Zusammenfassende Meldung |
| [dolibarr-import](modules/dolibarr-import/README.md) | Daten aus Dolibarr übernehmen |
| [posteingang](modules/posteingang/README.md) | Persönliches Postfach je Benutzer (JMAP/IMAP, z. B. Stalwart), Mails in der Kundenakte |
| [produktion](modules/produktion/README.md) | Stücklisten und Produktionsaufträge: Rohmaterial + Arbeitszeit = Endprodukt, mit Lagerbuchung und Kalkulation |
| [aufgaben](modules/aufgaben/README.md) | Aufgaben und Wiedervorlagen zu Kunden, Belegen und Mails, Angebote nachfassen |
| [portal](modules/portal/README.md) | Kundenportal: Kunden geben über einen Link Dateien frei, nehmen Angebote an oder widerrufen; Übersicht mit Anmeldung per Einmalcode |
| [maerkte](modules/maerkte/README.md) | Marktstand: Sortiment und Preise in PayPal POS (Zettle) übertragen, Verkäufe übernehmen, Kasse abgleichen, Lager und EÜR |
| [zeiten](modules/zeiten/README.md) | Stoppuhr und Zeiten zu Aufträgen und Kunden, Gewinn je Auftrag, Auswertung |
| [shop](modules/shop/README.md) | Shop-Anbindung für Shopware 6, vorläufig auch PrestaShop und Shopify: Artikel mit Varianten und Bestand aus dem ERP, Bestellungen als Aufträge |

## Ausprobieren und betreiben

Mit Docker und Beispieldaten, ohne etwas einzurichten:

```bash
curl -fsSLO https://github.com/auvo-erp/auvo-erp/releases/latest/download/compose.demo.yaml
docker compose -f compose.demo.yaml up -d
```

Der erste Start dauert einige Minuten. Danach <http://localhost:8085> öffnen, der Zugang steht auf der Anmeldeseite.

Mit eigenen, leeren Daten:

```bash
mkdir auvo-erp && cd auvo-erp
curl -fsSLO https://github.com/auvo-erp/auvo-erp/releases/latest/download/compose.yaml
curl -fsSL -o .env https://github.com/auvo-erp/auvo-erp/releases/latest/download/beispiel.env
docker compose up -d
docker compose exec api auvo-erp user create-admin ich@example.com "Mein Name"
```

Danach <http://localhost:8080> öffnen. Für den echten Betrieb gehört ein Proxy mit HTTPS davor:
[`docs/docker.md`](docs/docker.md). Ohne Docker: [`docs/betrieb.md`](docs/betrieb.md).

## Schnellstart für die Entwicklung

Voraussetzungen: Linux, Python ab 3.12 mit [uv](https://docs.astral.sh/uv/), Node.js 26,
PostgreSQL 17 (UTF-8), für PDF-Belege LibreOffice Writer. Datenbank und geheimen Schlüssel
einrichten wie in [`docs/entwicklung.md`](docs/entwicklung.md#einrichten) beschrieben, dann:

```bash
uv sync                      # Kern und alle Module (Workspace)
cd backend
uv run auvo-erp migrate
uv run auvo-erp user create-admin admin@example.com "Admin"
uv run uvicorn auvo_erp.main:create_app --factory --reload --port 8000

# zweites Terminal
cd frontend
npm install
npm run dev        # http://localhost:5173
```

Die Module sind damit installiert, aber noch in keinem Mandanten aktiv:

```bash
cd backend
uv run auvo-erp modules frontend                              # Frontend-Teile der Module
uv run auvo-erp modules activate artikel --tenant standard    # oder Einstellungen → Module
```

Danach API und Frontend neu starten. Ein Modul von Dritten installiert
`uv run auvo-erp modules install <paket oder pfad>`.

## Dokumentation

- [`docs/docker.md`](docs/docker.md): Betrieb mit Docker, HTTPS, Updates, Sicherung
- [`docs/betrieb.md`](docs/betrieb.md): Betrieb auf einem Server ohne Docker
- [`docs/entwicklung.md`](docs/entwicklung.md): Einrichtung, Befehle, Aufbau, Architekturregeln,
  Stolpersteine
- [`docs/module.md`](docs/module.md): eigene Module entwickeln (Vorlage:
  [`examples/auvo-erp-hallo`](examples/auvo-erp-hallo))
- [`docs/design/`](docs/design/README.md): Design „Leitstand“ und Regeln für die Oberfläche
- [`CONTRIBUTING.md`](CONTRIBUTING.md): mitwirken
- [`SECURITY.md`](SECURITY.md): Sicherheitslücken melden

## Lizenz

GPL-3.0-or-later, siehe [`LICENSE`](LICENSE).
