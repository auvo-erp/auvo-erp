# Änderungen – Modul lager

Neueste Version oben. **Bis hier war das Modul ein eigenes Repository mit eigener Version.** Ab 0.41 haben Kern und Module eine gemeinsame Version; Änderungen stehen in [`CHANGELOG.md`](../../CHANGELOG.md) im Wurzelordner.

## 0.7.0 – neuer Seitenaufbau, Aufträge 0.6

Wareneingang und Inventur mit `DetailHeader` (Kennzahlen, Aktionen im Kopf, Entwurf speichern im Kopf, Warnung bei ungespeicherten Änderungen); Lieferant über `PartyPicker` (`only="supplier"`, eigene Suche entfällt). Rückfragen über `useDialog` (buchen, Entwurf löschen, Storno mit Grund per `prompt`, Inventur abschließen und verwerfen). Bestand und Wareneingänge mit `SearchBar`, `FilterChips`, `Pagination`; Status als `Badge`. Lager am Auftrag als Tab (`slotTabs["auftraege.order"]`) statt Karte.

## 0.6.0 – Unterpunkte, Kern 0.39, Artikel 0.9

Menü „Lager“ mit Unterpunkten Wareneingang, Umbuchungen, Bestellvorschlag (vorher „Nachbestellen“, Pfad bleibt `/lager/nachbestellen`), Inventur statt Tabs. Umbuchungen: `reason_kind` (CHECK, Pflicht bei `correction`) und `reverses_id` (Storno, eindeutig) an `lager_movements` (Migration l004, alte Korrekturen → „correction“); `GET/POST /api/lager/corrections`, `POST …/{id}/reverse`; Formular `CorrectionForm.tsx` für Seite und Artikel-Tab („Umbuchen“). Warengruppen für Filter und Inventur nur `kind="product"`. „gebucht von“ über `core_api.user_names`. CI testet gegen gleichnamige Branches.

## 0.5.0 – braucht Eingangsrechnungen 0.10

Lager als Tab „Lager“ an gebuchten Eingangsrechnungen (`slotTabs["eingangsrechnungen.invoice"]`, statt der Karte); ohne Lagerartikel und Wareneingänge zeigt der Tab einen Hinweis. CI nur für Pull Requests.

## 0.4.0 – Artikelseite im neuen Aufbau, braucht Kern 0.35.1 und Artikel 0.6

Lager als Tab „Lager“ auf der Artikelseite (`slotTabs`, statt der Karte), Bestand und Verfügbar (mit Aufträgen) als Kennzahlen im Kopf (`slotCards["artikel.figures"]`, `stockFigures` in `api.ts`; in Warnfarbe bei negativem Bestand bzw. unter Mindestbestand); Leistungen zeigen im Tab einen Hinweis.

## 0.3.0 – mit Eingangsrechnungen 0.8, optional

Wareneingang mit Eingangsrechnung verknüpfen (Feld im Wareneingang, „Positionen übernehmen“, nach dem Buchen zuordnen, ändern, lösen), Hinweise bei Abweichungen, Karte „Lager“ an der Rechnung (berechnet, eingegangen, offen; „Wareneingang anlegen“, „Wareneingang zuordnen“), Spalte „Rechnung“ und Filter „Ohne Rechnung“ in der Liste, Storno der Rechnung löst die Verknüpfung (Migration `l003_eingangsrechnungen`).

## 0.2.0 – mit Aufträgen 0.5, optional

Reservierung durch bestätigte und laufende Aufträge, Abgang beim ersten Lieferschein bzw. beim Abschluss, sofortiger Abgleich nach Änderungen, Rückbuchung beim Storno, alte Lieferscheine ausgenommen (Tabelle `lager_orders`, Migration `l002_auftraege`). Spalten „reserviert“ und „verfügbar“ in Bestand, Artikelkarte (mit Liste der Aufträge) und Nachbestellen, `StockInfo.reserved` und `available` in `public`, Karte „Lager“ am Auftrag, Bewegungen verlinken den Auftrag.

## 0.1.0 – braucht Kern 0.34, Artikel 0.5

Bestand aus Bewegungen, Lagerangaben je Artikel (geführt, Mindestbestand, Lagerplatz, Notiz; Audit-Log am Artikel), Korrekturen mit Grund, Wareneingang mit Lieferant, Lieferscheinnummer und Scan, Storno, Inventur (alle oder Warengruppe, Zählliste PDF/CSV, Abschluss mit Differenzbuchung), Nachbestellen (unter Mindestbestand, nach Lieferant mit letztem Preis aus Artikel), Lagerwert. Seiten `/lager` (Tabs Bestand, Wareneingang, Inventur, Nachbestellen), Karte auf der Artikelseite, Widget „Lager“. Rechte `lager.read`, `lager.write`, `lager.inventory`. Schnittstelle `auvo_erp_lager.public.stock` für Aufträge und Shopware.
