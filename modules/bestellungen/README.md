# AuVo ERP – Modul Bestellungen

Bestellungen an Lieferanten für [AuVo ERP](../../README.md) (GPL-3.0), seit 0.72. Braucht das Modul
[Artikel](../artikel/README.md); [Lager](../lager/README.md),
[Aufträge](../auftraege/README.md), [Eingangsrechnungen](../eingangsrechnungen/README.md) und
[Produktion](../produktion/README.md) werden genutzt, wenn sie aktiv sind. Änderungen:
[`CHANGELOG.md`](../../CHANGELOG.md).

- **Ablauf:** Entwurf → bestellt → teilweise geliefert → geliefert, dazu storniert. Die Nummer
  (`BE…`) entsteht beim Bestellen.
- **Bedarf:** Artikel unter Mindestbestand oder mit mehr Reservierungen als Bestand, mit Grund
  (Auftrag, Produktion). Schon Bestelltes ist abgezogen. Angekreuztes landet je Lieferant in einem
  Entwurf.
- **Am Auftrag:** Tab „Einkauf“ mit fehlender Ware; die Position merkt sich den Auftrag.
- **Positionen:** Artikel mit Nummer des Lieferanten und letztem Einkaufspreis, Varianten im Raster
  (z. B. Farbe × Größe), freie Positionen. Nummern merkt sich das ERP beim Bestellen, Preise nicht:
  Die kommen aus Eingangsrechnungen.
- **Im Webshop:** Nummer und Menge kopieren oder als CSV laden, dort bestellen, hier mit
  Bestellnummer und Liefertermin vermerken.
- **Per Mail:** mit PDF, Preise auf der Bestellung abschaltbar. Welcher Weg vorne steht, richtet sich
  nach der letzten Bestellung beim Lieferanten.
- **Lieferung:** „Ware ist da“ legt einen Wareneingang mit den offenen Mengen an; gebuchte
  Wareneingänge zählen als geliefert. Ohne Lager und bei nicht geführten Artikeln wird von Hand
  abgehakt. „Rest kommt nicht mehr“ schließt die Bestellung.
- **Rechnung (seit 0.73):** Tab „Bestellung“ an der Eingangsrechnung. Vorschlag nach Nummer auf dem
  Beleg oder gleichen Artikeln, Vergleich von Menge und Preis je Position, Hinweise ohne Sperre.
- **Material am Auftrag (seit 0.73):** laut gebuchter Rechnung mit anteiligem Versand, sonst laut
  Bestellung; Lagerware und Verbrauch der Produktion zum letzten Einkaufspreis. Kleinunternehmer
  brutto, sonst netto. Ohne Arbeitszeit und Skonto.
- **Dashboard und Menü:** Widget „Bestellungen“; im Menü steht die Zahl der überfälligen.
- **Rechte:** `bestellungen.read`, `bestellungen.write`; für den Wareneingang zusätzlich
  `lager.write`, für den Abgleich `eingangsrechnungen.read`.

## Installation und Tests

Modul wie alle anderen installieren (Workspace, `uv sync` an der Wurzel), dann je Mandant unter
Einstellungen → Module aktivieren.

```bash
cd backend
uv run pytest ../modules/bestellungen/tests
```

## Für Entwickler

- `stock.py`: Brücke zum Lager. Meldet offene Mengen über `register_purchase_source` und verteilt
  gebuchte Wareneingänge auf die Positionen (`allocate`).
- `sales.py`: Brücke zu den Aufträgen.
- `invoices.py`: Brücke zu den Eingangsrechnungen; `matching.py` verteilt Rechnungspositionen auf
  Bestellpositionen (reine Rechnung), `costs.py` rechnet das Material eines Auftrags.
- `public.material_of(session, auftrag_id)`: Material eines Auftrags für andere Module (seit 0.74). Im
  Tab „Einkauf“ zeigen sie Karten am Platz `bestellungen.costs` (`id` = Auftrag), z. B. Zeiten.
- `service.py`: Ablauf und Belegwerte; `template.py`: Vorlagen mit und ohne Preise.

## Offen

- Arbeitszeit am Auftrag.
- Direktlieferung an Kunden, elektronische Übertragung (EDI).
