# Änderungen – Modul artikel

Neueste Version oben. **Bis hier war das Modul ein eigenes Repository mit eigener Version.** Ab 0.41 haben Kern und Module eine gemeinsame Version; Änderungen stehen in [`CHANGELOG.md`](../../CHANGELOG.md) im Wurzelordner.

## 0.9.1

Bild löschen fragt über `useDialog` nach statt `window.confirm`.

## 0.9.0 – Unterpunkte, Kern 0.39

Warengruppen und Merkmale sind Unterpunkte von „Artikel“, Dienstleistungsgruppen (`/artikel/leistungen/gruppen`) und Merkmale für Leistungen (`/artikel/leistungen/merkmale`) Unterpunkte von „Dienstleistungen“; keine Tabs mehr. `kind` an `artikel_categories` und `artikel_attributes` (Name je Mandant und Art eindeutig, Migration a004 ordnet bestehende Gruppen und Merkmale nach Nutzung zu: nur von Leistungen genutzt → `service`). Die API lehnt Gruppen und Merkmale der anderen Art ab; ein Artwechsel mit Varianten anderer Art scheitert an `kind`. `public.categories(session, kind=None)`, `CategoryInfo.kind`. Frontend: `useCategories(kind)`, `useAttributes(kind)`, `GROUP_LABEL`.

## 0.8.0 – Hauptnavigation, Kern 0.38

Zweiter Menüeintrag „Dienstleistungen“ (`/artikel/leistungen`, `ServiceList`): „Artikel“ zeigt nur Produkte, „Dienstleistungen“ nur Leistungen, statt der Filter „Alle/Produkte/Leistungen“; „Neue Leistung“ öffnet das Formular mit `?art=service`, der Zurück-Link führt je nach Art zur passenden Liste. Menübereich bleibt `lager` (gilt im Kern 0.38 als Warenwirtschaft). CI testet gegen gleichnamige Branches von Kern und Buchhaltung.

## 0.7.0 – Buchhaltung 0.1 statt Konten

Einkaufskonto über `auvo_erp_buchhaltung.public` und nur, wo das Modul `buchhaltung` aktiv ist (vorher Modul Konten, jetzt Teil der Buchhaltung). CI holt `auvo-erp-buchhaltung` statt `auvo-erp-konten`.

## 0.6.0 – neuer Seitenaufbau, braucht Kern 0.35.1

Artikelseite mit stehendem Kopf (Nummer, Titel, Art, Archiviert, Kennzahl VK brutto, Speichern für das ganze Formular, Warnung bei ungespeicherten Änderungen) und Tabs Übersicht (Stammdaten, Notizen, eigene Felder), Preise & Einkauf (Preise, EAN, Einkaufskonto, Staffeln), Varianten, Lieferanten, Bilder (je mit Anzahl), Tabs anderer Module und Verlauf (mit `audit.view`). Neue Artikel nur Übersicht und Preise. Ein Fehler beim Speichern öffnet den Tab mit dem Feld. Plätze für andere Module: Tabs `slotTabs["artikel.item"]` (statt Karten), Kennzahlen im Kopf `slotCards["artikel.figures"]` (Komponente liefert `FigureItem`s, `id` = Artikel). Staffeln, Varianten, Lieferanten und Bilder speichern weiter selbst.

## 0.5.0 – für das Lager, braucht Kern 0.34

`public.list_products` (lagerfähige Artikel: Produkte ohne Varianten und einzelne Varianten; Suche, Warengruppe, Grundartikel, IDs; Gesamtzahl), `categories`, `suppliers_for` (Lieferantenartikel, bei Varianten ohne eigene die des Grundartikels). `ItemInfo` mit `category_id` und `purchase_price_net` (Varianten erben beides vom Grundartikel). Platz `artikel.item` auf der Artikelseite für Karten anderer Module (`<ModuleSlot>`, `id` = angezeigter Artikel).

## 0.4.1 – braucht Kern 0.31

Menüeintrag im Bereich „Lager & Artikel“ der Sidebar.

## 0.4.0 – Einkaufskonto

`purchase_account` am Artikel (Kontonummer ohne Fremdschlüssel, Varianten übernehmen es vom Grundartikel, Audit-Log), nur mit dem Modul Konten (optional: `accounts.py`, `try: import`, `core_api.module_active`; ohne Konten wird ein Wert mit „Modul Konten ist nicht aktiv“ abgelehnt). Auswahl im Formular über `GET /api/artikel/accounts` (leer ohne Konten), `ItemInfo.purchase_account` für die Eingangsrechnungen. Migration `a003_einkaufskonto`. CI installiert `auvo-erp-konten` (`KONTEN_REF`).

## 0.3.0 – Lieferantenartikel

Tabelle `artikel_supplier_items` (Artikel, Lieferant, dessen Artikelnummer, je Lieferant eindeutig; zuletzt gezahlter Netto-Einzelpreis mit Datum; Audit-Log), Karte „Lieferanten“ an der Artikelseite. Einkaufspreis mit Datum (`purchase_price_date`, von Hand = heute). Für Eingangsrechnungen in `public`: `match_supplier_item`, `match_ean` (nur eindeutig, keine archivierten), `learn_supplier_item` (Nummer wandert zum neuen Artikel), `record_purchase_price` (nur, wenn der Beleg nicht älter ist als der bisherige Preis). Nur Stück, keine Umrechnung von Packungseinheiten. Migration `a002_lieferantenartikel`.

## 0.2.1

Freitextfelder (Nummer, Beschreibung, Notizen) nehmen ausdrücklich `null` an; vorher Serverfehler, weil `max_length` an `str | None` hing (Länge jetzt am inneren `str`).

## 0.2.0

Import aus Altsystemen (`importer.py`, `public.import_item`, `dolibarr_item_ids`): wiederholbar über `dolibarr_id`, Varianten mit festem Preis, Merkmale/Ausprägungen/Warengruppen nach Namen; braucht Kern 0.17.

## 0.1.0

Artikel und Leistungen, Warengruppen, Staffelpreise, Merkmale und Variantengenerator mit Aufpreisen (€/%), Bilder, eigene Felder, Schnittstelle `public`.
