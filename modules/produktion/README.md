# AuVo ERP – Modul Produktion

Aus Rohmaterial(ien) plus Arbeitszeit wird ein Endprodukt: Stücklisten, Produktionsaufträge und
Fertigmeldung mit automatischer Lagerbuchung und Preiskalkulation — für [AuVo ERP](../../README.md)
(GPL-3.0). Braucht die Module [Artikel](../artikel/README.md) und [Lager](../lager/README.md).

> **Stand:** in Entwicklung (0.x). Änderungen:
> [`CHANGELOG.md`](../../CHANGELOG.md) des Repositorys (Version 0.47).

- **Stückliste (Rezept) je Endprodukt:** beliebig viele Positionen — Rohmaterialartikel mit Menge
  je Stück und **Verschnitt-Faktor** (Mehrverbrauch in %, Bedarf = Soll × (1 + Faktor)) sowie
  Arbeitszeit-Positionen (Stunden je Stück). Endprodukt und Material werden über die
  Artikel-Eigenschaften `produzierbar` bzw. `verarbeitbar` ausgewählt.
- **Produktionsauftrag:** Endprodukt-Menge aus einer Stückliste, Start-/Fertig-Termin, Status
  geplant → läuft → fertig. Die Anlage zeigt sofort die **Prüfungen**:
  - **Materialmangel:** Bedarf (inkl. Verschnitt) gegen verfügbaren Bestand (Bestand −
    Reservierungen). Fehlt etwas, steht die genaue Fehlmenge am Auftrag („Bitte X nachbestellen“)
    und in der Liste unter Produktion → Materialmangel (mit Nachbestellmenge je Artikel).
  - **Reservierung (seit 0.48):** Geplante und laufende Aufträge reservieren ihr noch offenes
    Material im Lager (anteilig zur Restmenge). Ein zweiter Auftrag sieht so nur den freien
    Bestand; Teil-Fertigmeldung, Abschluss und Storno geben frei. Die Reservierungen stehen auf
    der Artikelseite (Tab „Lager“) mit Link zum Auftrag.
  - **Termin:** Warnung bei zu knappen oder nicht haltbaren Terminen (Arbeitsstunden gegen
    verbleibende Arbeitstage × Tageskapazität aus den Einstellungen; bei Materialmangel als
    „Termin nicht haltbar“).
- **Fertigmeldung:** Fertige Menge und Ist-Mengen je Position (Vorgabe = Bedarf anteilig; Abweichung
  ist Verschnitt/Ausschuss). Das Lager bucht dabei automatisch: Rohmaterialien als Abgang,
  Endprodukt als Zugang — mit Verweis auf den Produktionsauftrag. Teil-Fertigmeldungen sind möglich
  (Restmenge bleibt offen). Storno einer Fertigmeldung kehrt die Buchungen um.
- **Preiskalkulation:** Je Auftrag Materialkosten (Ist-Menge × Einkaufspreis), Arbeitskosten
  (Stunden × Stundensatz aus den Moduleinstellungen) und Gemeinkosten (Aufschlag in %) →
  Selbstkosten gesamt und je Stück, gegenübergestellt zum Verkaufspreis (Deckung). Die Rechnung
  liegt als eigene Funktion (`kalkulation.py`), damit sie später auch für normale Artikel gilt.
- **Materialblockierung:** Ob eine Fertigmeldung bei Materialmangel blockiert oder nur warnt
  (negativer Bestand wie im Lager), ist eine Moduleinstellung (Vorgabe: nur warnen).
- **Rechte:** `produktion.read`, `produktion.write` (Stücklisten/Aufträge), `produktion.complete`
  (Fertigmeldung und Storno).

## Datenschutz

Keine neuen personenbezogenen Daten über die Stammdaten von Artikel und Lager hinaus; alle
Tabellen mit Mandanten-RLS, Änderungen im Audit-Log.

## Installation und Tests

Modul wie alle anderen installieren (Workspace, `uv sync` an der Wurzel), dann je Mandant unter
System → Module aktivieren. Voraussetzungen: Modul Artikel mit den Produktionseigenschaften der
Artikel (Rohmaterial/Endprodukt, bestellbar/produzierbar/verkaufbar/verarbeitbar) und Modul Lager.

```bash
cd backend
uv run pytest ../modules/produktion/tests
```

## Für Entwickler

- Abhängigkeiten nur über `auvo_erp_artikel.public` (Artikel lesen) und
  `auvo_erp_lager.public` (`stock`, `book_movement`) — keine Fremdschlüssel auf fremde Tabellen,
  Artikel-IDs sind Kopien mit Momentaufnahmen (Nummer/Name/Einheit am Auftrag).
- `public.production_for(session, auftrag_id)` (seit 0.73): Material der Produktionsaufträge zu einem
  Kundenauftrag, verbraucht laut Fertigmeldungen, für den Rest laut Stückliste.
- Kalkulation: `kalkulation.calculate(lines, finished_quantity, overhead_percent,
  sell_price_gross, tax_rate_percent, small_business)` — reine Funktion ohne Datenbank; für eine
  globale Kalkulation normaler Artikel später in den Kern heben.
- Lagerbuchung: `book_movement(..., kind="issue", quantity=-actual)` für Rohstoffe,
  `kind="receipt"` mit positiver Menge für das Endprodukt, jeweils `source="produktion.order"`.
- Nummer über `produktion.auftrag` (`P{jahr}{nr:05}`), Rechte mit Präfix `produktion.`.

## Offen

- Chargen-/Rückverfolgbarkeit der Rohstoffe je Fertigmeldung.
- Arbeitszeit als eigener Artikel mit Preis (statt Stundensatz in den Einstellungen) und
  maschinenbezogene Sätze.
- Mehrstufige Stücklisten (Endprodukt als Rohmaterial eines anderen Endprodukts wird schon über
  `verarbeitbar` unterstützt, ohne automatische Tiefenkalkulation).
- Bezug zu Kundenaufträgen in der Oberfläche verdrahten (Feld `external_order_id` ist angelegt).

## Lizenz

GPL-3.0-or-later, siehe [`LICENSE`](../../LICENSE).
