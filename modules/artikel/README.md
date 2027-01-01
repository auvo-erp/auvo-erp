# AuVo ERP – Modul Artikel

Produkte und Leistungen für [AuVo ERP](../../README.md) (GPL-3.0).

> **Stand:** in Entwicklung (0.x). Änderungen ab 0.41:
> [`CHANGELOG.md`](../../CHANGELOG.md) des Repositorys, frühere Versionen des Moduls:
> [`CHANGELOG.md`](CHANGELOG.md).

- **Artikel:** Produkt oder Leistung, Nummer aus dem Nummernkreis „Artikel“ (Standard ab 10001,
  einstellbar unter Einstellungen → Nummernkreise) oder frei, Bezeichnung, Text für Belege, Einheit nach
  UN/ECE Rec 20 (Stück, Stunde, Quadratmeter …), Umsatzsteuer 0/7/19 %, Bruttopreis mit vier
  Nachkommastellen, Einkaufspreis netto, Warengruppe, EAN mit Prüfziffer, Notizen, Dolibarr-ID,
  eigene Felder (Objekt „Artikel“ unter Einstellungen → Eigene Felder), Archivieren statt Löschen.
  Unter Warenwirtschaft getrennte Listen: „Artikel“ (Produkte) und „Dienstleistungen“
  (Leistungen, seit 0.8).
- **Gruppen und Merkmale je Art** (seit 0.9): Warengruppen und Merkmale für Artikel als
  Unterpunkte von „Artikel“, Dienstleistungsgruppen und Merkmale für Leistungen als Unterpunkte
  von „Dienstleistungen“ (Kern ab 0.39). Ein Artikel nimmt nur Gruppen und Merkmale seiner Art.
- **Hersteller und Material** (seit 0.55, nur Produkte): Hersteller aus einer eigenen Liste
  (Unterpunkt „Hersteller“ unter „Artikel“, umbenennen und archivieren wie die Warengruppen),
  UVP brutto (Preisempfehlung des Herstellers), Materialeigenschaften und Druckdetails als
  Freitext. Die Artikelliste lässt sich über die API nach Hersteller filtern
  (`manufacturer_id`).
- **Staffelpreise:** am Grundartikel, ab einer Menge gilt ein anderer Bruttopreis. Die Menge
  zählt über alle Varianten desselben Grundartikels.
- **Varianten:** Merkmale (z. B. Größe, Farbe) mit Ausprägungen und Kürzel. Je Artikel
  Ausprägungen wählen, Aufpreis in Euro oder Prozent vom Grundpreis. Der Generator legt alle
  fehlenden Kombinationen an (Nummer `10001-XL-RT`), erneutes Erzeugen ergänzt nur. Varianten
  übernehmen Bezeichnung, Text, Einheit, Steuersatz, Warengruppe, Hersteller, UVP,
  Materialeigenschaften und Druckdetails vom Grundartikel; Preis
  (folgt dem Grundpreis, solange nicht von Hand gesetzt), Nummer, EAN und Bilder haben sie
  selbst. Einzelne Varianten lassen sich abschalten.
- **Bilder:** PNG oder JPEG, bis 10 MB, bis 12 je Artikel, verschlüsselt in der Dateiablage
  des Kerns; das erste ist das Hauptbild.
- **Import** (seit 0.92): Artikel und Leistungen aus CSV oder Excel unter Einstellungen → Import, mit
  Preisen netto oder brutto, Gruppe, Hersteller und Lieferant; Varianten (seit 0.93) mit einer Spalte
  für die Nummer des Grundartikels und je Merkmal einer Spalte.
- **Rechte:** `artikel.read`, `artikel.write`.

## Für andere Module

Auf der Artikelseite (seit 0.6) zeigen andere Module eigene Tabs (`slotTabs["artikel.item"]`)
und Kennzahlen im Kopf (`slotCards["artikel.figures"]`, Komponente mit `{ id }` liefert
`<FigureItem>`s aus `@auvo/core`); `id` ist der angezeigte Artikel (auch eine Variante).

Angebote, Aufträge und Rechnungen nutzen nur `auvo_erp_artikel.public`:

```python
from auvo_erp_artikel import public

items = await public.search_items(session, "shirt")          # verkaufbare Artikel und Varianten
info = await public.get_item(session, item_id)               # ItemInfo (display_name, unit_label …)
prices = await public.line_prices(session, [(id1, qty1), (id2, qty2)])  # Staffel je Grundartikel

# Importmodule (seit 0.2): anlegen oder aktualisieren, erkannt an der Dolibarr-ID
res = await public.import_item(
    session, dolibarr_id=20, data={"number": "TS-100", "name": "T-Shirt", "price_gross": "12.50"},
    category="Textil",
    variants=[public.ImportVariant(21, "TS-100-XL-RT",
              [public.VariantValue("Größe", "XL"), public.VariantValue("Farbe", "Rot", "RT")],
              Decimal("14.00"))],
)
ids = await public.dolibarr_item_ids(session)                # {dolibarr_id: item_id}
# seit 0.49: ohne Dolibarr-ID legt import_item immer neu an (z. B. Übernahme aus einem Shop)
details = await public.variants_of(session, base_id)         # VariantDetail(info, options)
info = await public.item_by_number(session, "TS-100-XL-RT")  # genau diese Nummer oder None

# Lager (seit 0.5): lagerfähige Artikel (Produkte ohne Varianten, einzelne Varianten)
items, total = await public.list_products(session, q="shirt", category_id=gid, limit=50)
groups = await public.categories(session, "product")         # Warengruppen (ohne Art: alle)
by_item = await public.suppliers_for(session, [id1, id2])    # Lieferantenartikel je Artikel
hits = await public.search_orderable(session, "shirt")       # (ItemInfo, Zahl der Varianten), seit 0.72
```

Auf der Artikelseite zeigen andere Module Karten am Platz `artikel.item` (seit 0.5, Kern 0.34,
`slotCards` in ihrer `index.tsx`); `id` ist der angezeigte Artikel, bei Artikeln mit Varianten
der Grundartikel.

Beim Import werden Merkmale, Ausprägungen und Warengruppen über ihren Namen gefunden oder
angelegt; Varianten bekommen ihren Preis fest aus dem Altsystem (Aufpreise werden nicht
zurückgerechnet). Abgelehnte Datensätze werfen `core_api.ImportRejected`.

Belegzeilen speichern die Angaben als Kopie; spätere Änderungen am Artikel ändern keine Belege.
Das Manifest des nutzenden Moduls trägt `depends=["artikel"]`.

## Installation und Tests

Das Modul gehört zu [AuVo ERP](../../README.md) und wird mit dem Workspace installiert
(`uv sync` im Wurzelordner, siehe [`docs/entwicklung.md`](../../docs/entwicklung.md)). Danach
unter Einstellungen → Module je Mandant einschalten und den Rollen die Rechte geben.

```bash
cd backend
uv run pytest ../modules/artikel/tests     # eigener Lauf je Modul, Testdatenbank wie im Kern
```

## Für Entwickler

Es gelten die Regeln aus [`docs/entwicklung.md`](../../docs/entwicklung.md) und [`docs/module.md`](../../docs/module.md) des Repositorys.

- Nur `auvo_erp.core_api`, `auvo_erp.modules` und im Frontend `@auvo/core` verwenden.
- Tabellen mit Präfix `artikel_`, Migrationen in `src/auvo_erp_artikel/migrations`
  (Revisionen `aNNN_…`, Zweig `artikel`). `tests/test_artikel.py` prüft Migration gegen Modell
  und RLS.
- Andere Module greifen nur über `public.py` zu; deren Signaturen stabil halten.
- Import aus CSV und Excel in `table_import.py` (Einstellungen → Import); er nutzt `api.new_item` und
  `api.apply_patch`, damit dieselben Regeln wie in der Oberfläche gelten.
- Preisregeln in `pricing.py` (ohne Datenbank, `tests/test_pricing.py`).

- Freitext-Schemas (`_text`): Länge am inneren `str` prüfen, nicht an `str | None` (sonst
  scheitert `null` mit einem Serverfehler).

## Offen

- Import aus CSV und Excel: Staffelpreise, Aufpreise je Ausprägung.
- Preise je Kundengruppe, Stücklisten/Sets.
- Hersteller und UVP im Shop-Abgleich (Shopware: Hersteller und Listenpreis), Filter nach
  Hersteller in der Artikelliste.
- Reihenfolge der Bilder per Ziehen; Varianten mit eigenen Staffeln.

## Lizenz

GPL-3.0-or-later, siehe [`LICENSE`](../../LICENSE).
