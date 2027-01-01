# Änderungen – Modul angebote

Neueste Version oben. **Bis hier war das Modul ein eigenes Repository mit eigener Version.** Ab 0.41 haben Kern und Module eine gemeinsame Version; Änderungen stehen in [`CHANGELOG.md`](../../CHANGELOG.md) im Wurzelordner.

## 0.6.0 – braucht Kern 0.39

Neuer Seitenaufbau. „Textbausteine“ ist ein Unterpunkt von „Angebote“ in der Sidebar (statt Tabs; `tabs.ts` entfällt). Liste mit `SearchBar`, `FilterChips`, `Pagination` und Status als `Badge`. Angebotsseite mit `DetailHeader` (Nummer, Status, Version, Brutto und „Gültig bis“, Aktionen, Speichern im Kopf; bei freigegebenen nur die Notizen), Tabs Angaben, Positionen, Verlauf, Warnung bei ungespeicherten Änderungen, Kundenauswahl mit `PartyPicker`, Rückfragen über `useDialog` (Freigeben, Löschen). Die Gültigkeit ist eine Moduleinstellung (`settings.py`, `ctx.add_settings`, Einstellungen → Module → Angebote); Migration `g002_einstellungen` übernimmt den alten Wert aus `angebote_settings` und löscht die Tabelle. `GET /settings` bleibt (Gültigkeit und Kleinunternehmer für das Formular), `PUT /settings` entfällt.

## 0.5.0 – braucht Kern 0.32

Widget „Offene Angebote“ für das Dashboard (`dashboardWidgets` in der `index.tsx`, `DashboardWidgets.tsx`): offen und abgelaufen, Annahmequote 12 Monate (ab 6 Spalten Breite), die zuerst ablaufenden Angebote; Einstellungen Anzahl und „Abgelaufene auflisten“. Route `GET /dashboard` (Recht `angebote.read`), Summen aus derselben Funktion wie die Kundenakte (`_summary` in `api.py`).

## 0.4.2 – braucht Kern 0.31

Menüeintrag im Bereich „Verkauf“ der Sidebar.

## 0.4.1

Modellklasse `TextBlock` heißt `QuoteTextBlock`: Angebote, Aufträge und Rechnungen hatten denselben Klassennamen in der gemeinsamen Registry; Kern 0.28 meldet das als Fehler.

## 0.4.0 – braucht Kern 0.26

Kennzahlen in der Übersicht der Kundenakte (`partyStats`, `PartyQuoteStats.tsx`): offene Angebote (mit abgelaufenen) und Annahmequote der letzten 12 Monate; die Karte unter „Belege“ zeigt nur noch die Liste.

## 0.3.0

Karte „Angebote“ in der Kundenakte (`partyCards` in `frontend/index.tsx`, braucht Kern 0.22): offene Angebote (Anzahl, netto), Hinweis auf abgelaufene ohne Entscheidung, angenommen in den letzten 12 Monaten (Anzahl, netto) und Annahmequote (angenommen ÷ angenommen + abgelehnt, nach `decided_at`, sonst Angebotsdatum), die letzten 10 Angebote, Link auf die gefilterte Liste und „Neues Angebot“ mit vorbelegtem Kunden. `GET /api/angebote/parties/{id}/summary`; Entwürfe und ersetzte Versionen zählen nicht.

## 0.2.1

Freitextfelder (Betreff, Texte, Notizen, Positionen) nehmen ausdrücklich `null` an; vorher Serverfehler, weil `max_length` an `str | None` hing.

## 0.2.0

Rechnen, Belegzeilen, Vorlage und Positionseditor aus dem Kern 0.14; `public.accept_quote` (Angebot → Auftrag); Knopf „Auftrag anlegen“, wenn das Modul Aufträge installiert ist.

## 0.1.0

Angebote mit Artikel-, freien, Text-, Überschrift- und Zwischensummenpositionen, Rabatt je Position und gesamt, Steuer je Satz, Kleinunternehmer; Freigabe mit Nummer und gespeichertem PDF, Status, Versionen, Kopie; Versand per Mail; Textbausteine, Gültigkeit je Mandant; mitgelieferte Vorlage; eigene Felder; Schnittstelle `public`.
