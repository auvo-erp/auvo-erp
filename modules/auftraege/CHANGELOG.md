# Änderungen – Modul auftraege

Neueste Version oben. **Bis hier war das Modul ein eigenes Repository mit eigener Version.** Ab 0.41 haben Kern und Module eine gemeinsame Version; Änderungen stehen in [`CHANGELOG.md`](../../CHANGELOG.md) im Wurzelordner.

## 0.6.0 – braucht Kern 0.39

Neuer Seitenaufbau. „Textbausteine“ ist ein Unterpunkt von „Aufträge“ in der Sidebar (statt Tabs; `tabs.ts` entfällt). Liste mit `SearchBar`, `FilterChips`, `Pagination`, Status als `Badge`. Auftragsseite mit `DetailHeader` (Nummer, Status, Bestellnummer, Herkunft aus Angebot, Brutto und Liefertermin, Aktionen, Speichern im Kopf; bei erledigten und stornierten nur die Notizen), Tabs Angaben, Positionen, Belege, Verlauf, Warnung bei ungespeicherten Änderungen, Kundenauswahl mit `PartyPicker`, Rückfragen über `useDialog` (Stornieren, Löschen). Platz `auftraege.order`: Karten anderer Module (`slotCards`) jetzt im Tab „Positionen“, dazu Tabs anderer Module (`slotTabs`, nicht bei Entwürfen) vor „Verlauf“.

## 0.5.0 – braucht Kern 0.34

Haken für andere Module (`hooks.py`, `public.register_order_hook`, erster Nutzer Lager 0.2): aufgerufen nach dem Speichern (`updated`), nach Bestätigung und Statuswechsel (`status`, auch beim Bestätigen per Versand) und nach dem Aufbewahren eines Lieferscheins (`delivery_note`, mit `new_delivery_note`), nur wo das Modul aktiv ist, in der Transaktion des Auftrags; Fehler brechen die Änderung ab. Warnungen kommen als `warnings` in der Antwort und erscheinen über dem Auftrag. `OrderInfo.delivery_notes`, `public.open_order_items` (Artikelmengen bestätigter und laufender Aufträge). Platz `auftraege.order` auf der Auftragsseite für Karten anderer Module (`ModuleSlot`, nicht bei Entwürfen).

## 0.4.0 – braucht Kern 0.32

Widget „Aufträge“ für das Dashboard (`dashboardWidgets` in der `index.tsx`, `DashboardWidgets.tsx`): in Arbeit (mit Zahl der verspäteten) und nicht abgerechnet, dazu wählbar die Liste „Nicht abgerechnet“ (früher erledigt zuerst) oder „Nächste Liefertermine“ (verspätete zuerst, ohne Termin zuletzt). Route `GET /dashboard` (Recht `auftraege.read`), Summen aus derselben Funktion wie die Kundenakte (`_summary`).

## 0.3.2 – braucht Kern 0.31

Menüeintrag im Bereich „Verkauf“ der Sidebar.

## 0.3.1

Modellklasse `TextBlock` heißt `OrderTextBlock`: Angebote, Aufträge und Rechnungen hatten denselben Klassennamen in der gemeinsamen Registry; Kern 0.28 meldet das als Fehler.

## 0.3.0 – braucht Kern 0.26

Kennzahlen in der Übersicht der Kundenakte (`partyStats`, `PartyOrderStats.tsx`): Aufträge in Arbeit (mit überschrittenen Lieferterminen) und nicht abgerechnet, mit Links auf die gefilterte Liste; die Karte unter „Belege“ zeigt nur noch die Liste.

## 0.2.0

Karte „Aufträge“ in der Kundenakte (`partyCards` in `frontend/index.tsx`, braucht Kern 0.22, Reihenfolge 15 zwischen Rechnungen und Angeboten): in Arbeit (bestätigt oder in Arbeit; Anzahl, netto), Hinweis auf überschrittene Liefertermine, erledigt und nicht abgerechnet (`invoiced_at` leer; Anzahl, netto, Link zum Abrechnen), die letzten 10 Aufträge, Link auf die gefilterte Liste und „Neuer Auftrag“ mit vorbelegtem Kunden. `GET /api/auftraege/parties/{id}/summary`; Listenfilter `status=uninvoiced` („Nicht abgerechnet“). Entwürfe und stornierte zählen nicht.

## 0.1.2

Freitextfelder (Betreff, Texte, Notizen, Positionen, Lieferanschrift, Zeichen des Kunden) nehmen ausdrücklich `null` an; vorher Serverfehler, weil `max_length` an `str | None` hing.

## 0.1.1

Knopf „Rechnung anlegen …“ im Auftrag (mit Recht `rechnungen.write`, führt zu `/rechnungen/neu?auftrag=<id>` im Modul Rechnungen); übrige Knöpfe nur mit `auftraege.write`.

## 0.1.0

Aufträge mit Positionen wie Angebote, Liefertermin, Bestellnummer des Kunden, Lieferanschrift; aus Angeboten (Preise des Angebots, Angebot angenommen); Bestätigung mit Nummer `AT{jahr}{nr:05}`; Auftragsbestätigung und Lieferschein als aufbewahrte Fassungen („Geänderte Auftragsbestätigung“), Vorschau; Versand per Mail; Status bis Erledigt/Storniert; Textbausteine; eigene Felder; Liste mit Filtern; Schnittstelle `public` für Rechnungen.
