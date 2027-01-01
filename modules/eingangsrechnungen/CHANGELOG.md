# Änderungen – Modul eingangsrechnungen

Neueste Version oben. **Bis hier war das Modul ein eigenes Repository mit eigener Version.** Ab 0.41 haben Kern und Module eine gemeinsame Version; Änderungen stehen in [`CHANGELOG.md`](../../CHANGELOG.md) im Wurzelordner.

## 0.12.0 – braucht Kern 0.39

„Import“ ist ein Unterpunkt von „Eingangsrechnungen“ in der Sidebar (Recht `eingangsrechnungen.import.read`) statt Tab (`tabs.ts` entfällt). CI testet gegen gleichnamige Branches.

## 0.11.0 – Buchhaltung 0.1 statt Konten

Kontierung über `auvo_erp_buchhaltung.public` und nur, wo das Modul `buchhaltung` aktiv ist (vorher Modul Konten, jetzt Teil der Buchhaltung). CI holt `auvo-erp-buchhaltung` statt `auvo-erp-konten`.

## 0.10.0 – Belegseite im neuen Aufbau, braucht Kern 0.37; Lager ab 0.5 für den Tab

Belegseite mit stehendem Kopf aus dem Kern (Belegnummer, „Rechnung von …“, Status, Nummer des Lieferanten, Herkunft; Kennzahlen Brutto, Offen, Fällig, Skonto bis; Buchen, Löschen, Stornieren mit Grund über `dialog.prompt`; Speichern im Kopf, gebucht nur die Notiz). Beleg mit Vorschau links, rechts Tabs Angaben (erkannter Lieferant, Daten, Notiz, Prüfungen), Positionen (Konto gebuchter Belege änderbar), Zahlungen, Tabs anderer Module (`slotTabs["eingangsrechnungen.invoice"]`, z. B. Lager) und Verlauf. Fehler öffnen den Tab mit dem Feld (`tabOfField`), Warnung bei ungespeicherten Änderungen. `PartyPicker` statt eigener Lieferantenauswahl, Hinweise über `Notices` des Kerns (Bereich `NOTICES`), Rückfragen über `useDialog`. Teile in `InvoiceParts.tsx`. Liste mit `SearchBar`, `FilterChips`, `Pagination` und `useListParams`.

## 0.9.0 – braucht Kern 0.37

Rechnungsimport übernommen (vorher Modul `auvo-erp-rechnungsimport` 0.2.1). Manifest `replaces=["rechnungsimport"]`: `auvo-erp migrate` zieht Tabelle, Freischaltung, Einstellungen (`import_*`, Passwort bleibt verschlüsselt), Rechte (`eingangsrechnungen.import.*`), Aufgabe und Favoriten (`/eingangsrechnungen/import`) um. Seite „Import“ als Tab neben den Belegen, mit Suchleiste, Filter-Chips und Seitenblättern aus dem Kern und Rückfrage über `useDialog`. Abhängigkeiten `factur-x`, `lxml`, `pdfplumber`. CI nur für Pull Requests.

## 0.8.0 – braucht Kern 0.34

Haken für andere Module (`hooks.py`, `public.register_invoice_hook`): nach Buchen (`"booked"`) und Storno (`"cancelled"`), nur wo das Modul aktiv ist, in der Transaktion des Belegs (ein Fehler bricht ab); Hinweise kommen einmalig in `InvoiceOut.notices` und stehen über dem Beleg, bis „OK“ oder die Seite verlassen wird. Kartenplatz `eingangsrechnungen.invoice` auf gebuchten Belegen. `public.booked_invoices(party_id)` (gebuchte, nicht stornierte Rechnungen ohne Gutschriften). Erster Nutzer: Lager 0.3 (Wareneingang verknüpfen).

## 0.7.0 – braucht Kern 0.32

Widget „Fällige Eingangsrechnungen“ für das Dashboard (`GET /api/eingangsrechnungen/dashboard?limit&days`, `DashboardWidgets.tsx`): zu zahlen, überfällig, Skonto möglich (Ersparnis), offene Gutschriften als eigene Zeile (zählen nicht zum Offenen, wie in der Lieferantenakte; entschieden 11.12.2026) und die Rechnungen mit der nächsten Frist (Skonto, solange möglich, sonst Fälligkeit) bis `days` Tage, überfällige vorne. Offen und überfällig rechnet `_totals()` für Akte und Dashboard gemeinsam. Gebuchte Rechnungen haben immer eine Fälligkeit (beim Buchen sonst das Rechnungsdatum). Behoben: `test_zahlungen_anteilig_nach_konten_fuer_die_euer` hing von der Reihenfolge der UUIDs ab (Zahlungen vom selben Tag) und schlug zufällig fehl.

## 0.6.1 – braucht Kern 0.31

Menüeintrag im Bereich „Einkauf“ der Sidebar.

## 0.6.0 – für die EÜR

`public.cash_payments(session, von, bis)`: Zahlungen mit Geldfluss im Zeitraum (ohne Skonto und Verrechnungen), Ausgabe positiv, Erstattung einer Gutschrift negativ, aufgeteilt nach Konto und Steuersatz der Positionen (`CashPart`; Netto und Steuer je Satz laut `ei_taxes`, innerhalb eines Satzes nach dem Netto der Positionen, Rundungsrest am größten Teil). `InvoiceInfo.prices_gross` für die GWG-Prüfung der EÜR.

## 0.5.0 – Kontierung

Konto je Position (`account`, `account_source`), nur wenn das Modul Konten installiert und aktiv ist (`accounts.py`, optionaler Import von `auvo_erp_konten.public`). Vorbelegung bei jedem Speichern des Entwurfs (von Hand gesetzte bleiben): Einkaufskonto des Artikels (Artikel 0.4), gelernte Bezeichnung je Lieferant, häufigstes Konto des zuletzt gebuchten Belegs des Lieferanten (Schlüssel leer), Standardkonto Einkauf (Tabelle `ei_account_rules`, gelernt beim Buchen und bei Änderungen). Beim Buchen Pflicht („Konto fehlt in Position …“). Danach änderbar über `PUT /invoices/{id}/accounts` (nicht storniert, Audit-Log „Kontierung geändert: Position 2: 3400 → 4910“); der Trigger `ei_guard_child` lässt an Positionen gebuchter Belege nur `account`/`account_source` zu (Migration `e004_kontierung`, ersetzt die Funktion). Filter `status=unassigned` („Nicht kontiert“), Suche `GET /accounts`, `InvoiceLineInfo.account` für Bank und EÜR. Oberfläche: Konto je Position mit Herkunft (`AccountPicker.tsx`), auch im gebuchten Beleg änderbar. Behoben: Vorbelegte Artikel erschienen erst nach dem Neuladen im Formular.

## 0.4.0 – Artikelzuordnung

Positionen tragen Artikel (`item_id`, ohne Fremdschlüssel), „kein Artikel“ (`no_item`), Herkunft (`item_source`: manual, number, ean, learned) und EAN (`gtin`). Nur wenn das Modul Artikel installiert und aktiv ist (`items.py`, optionaler Import von `auvo_erp_artikel.public`); sonst wie bisher. Offene Positionen eines Entwurfs werden beim Anlegen und Speichern zugeordnet: Artikelnummer des Lieferanten, EAN, gelernte Bezeichnung je Lieferant (Tabelle `ei_item_rules`, Bezeichnung ohne Datum und Satzzeichen, auch „kein Artikel“). Beim Buchen: Regeln lernen, Lieferantenartikel und Einkaufspreis im Modul Artikel (nur Rechnungen, positive Preise, Einheit wie am Artikel; brutto → netto). Oberfläche: Artikelfeld je Position (Suche `GET /items`, „Kein Artikel“, Herkunft), im gebuchten Beleg unter der Bezeichnung. Behoben: Speichern im Formular verwarf Artikelnummer und Einheit der Positionen. `DraftLine.gtin`. CI installiert Artikel mit (Token braucht Lesezugriff auf `auvo-erp-artikel`). Migration `e003_artikelzuordnung`.

## 0.3.1

Belegseite zweispaltig ab 1024 px: links die Vorschau (bleibt beim Scrollen stehen, füllt die Fensterhöhe), rechts die Felder; gilt für Entwurf, neuen und gebuchten Beleg. Vorschau zeigt zuerst PDF oder Bild (bei XRechnung mit PDF das PDF), XML eingerückt (`frontend/preview.ts`). Felder und Positionen richten sich nach der Breite der Karte (Container-Queries `@container`, `@md:`, `@xl:`), schmal steht die Bezeichnung über Menge und Preis. Braucht Kern 0.30.1 (Tailwind liest sonst die Klassen der Module nicht).

## 0.3.0

Schnittstelle für die Dublettenprüfung des Rechnungsimports: `public.invoice_by_file(sha256)` und `public.find_invoices(supplier_number=…, total_gross=…, party_id=…)` (nicht stornierte Belege, Nummer ohne Leerzeichen und Groß-/Kleinschreibung).

## 0.2.0 – braucht Kern 0.30

Herkunft am Beleg (`source`, `source_ref`) und erkannte Lieferantendaten (`supplier_data`, JSONB; Migration e002, nach dem Buchen durch den GoBD-Trigger geschützt). `public.create_draft(..., supplier=SupplierData(...))` ordnet einen eindeutigen Partner über `core_api.find_parties` zu. Ohne Zuordnung zeigt der Entwurf die Karte „Lieferant laut Beleg“ mit Vorschlägen (`supplier_matches`) und „Als Lieferant anlegen“ (`POST /invoices/{id}/create-supplier`, `force` bei vorhandenen Treffern; braucht `eingangsrechnungen.write` und `parties.write`; `core_api.create_party`). Testdaten für Vitest in `frontend/testdata.ts`.

## 0.1.0 – braucht Kern 0.27

Rechnungen und Gutschriften von Lieferanten erfassen: Lieferant aus dem Kundenstamm oder bei Kleinbeträgen nur der Name laut Beleg, Rechnungsnummer des Lieferanten, Rechnungs-, Leistungs- und Fälligkeitsdatum, Skonto, IBAN, Positionen netto oder brutto, Steuer je Satz laut Beleg mit Abgleich; Belegdatei (PDF, XML, PNG, JPEG, 20 MB) ist Pflicht zum Buchen, Vorschau im Browser; Warnung bei doppelter Rechnungsnummer (Buchen gesperrt, wenn die andere schon gebucht ist) und doppelter Datei abgelehnt; Buchen mit Belegnummer `ER{jahr}-{nr:05}`, danach unveränderbar (Notiz änderbar), Storno mit Grund; Zahlungen (Überweisung, bar, Karte, PayPal, sonstige, Skonto-Abzug), Gutschrift mit Rechnung verrechnen; Liste mit Filtern (zu zahlen, überfällig, Skonto möglich …) und Summe; Karte und Kennzahlen in der Kundenakte. Rechte `eingangsrechnungen.read|write|pay` (pay mit Zwei-Faktor). Schnittstelle `public.py` für Bank und Rechnungsimport (`create_draft`, `open_invoices`, `record_payment`, `find_payments`, `set_payment_source` …).
