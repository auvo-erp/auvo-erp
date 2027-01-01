# Änderungen – Modul rechnungen

Neueste Version oben. **Bis hier war das Modul ein eigenes Repository mit eigener Version.** Ab 0.41 haben Kern und Module eine gemeinsame Version; Änderungen stehen in [`CHANGELOG.md`](../../CHANGELOG.md) im Wurzelordner.

## 0.13.0 – braucht Kern 0.39

Unterpunkte Mahnungen, Mahnstufen, Textbausteine und E-Rechnung (Recht `rechnungen.erechnung.read`) unter „Rechnungen“ statt Tabs (`tabs.ts` entfällt). Mahnungsliste mit `FilterChips`, `Pagination`, Status als `Badge` (`DUNNING_TONE` in `api.ts`). Mahnungsseite mit `DetailHeader` (Kennzahlen Gesamt, Frist mit Warnung nach Ablauf, Anzahl Rechnungen), Tabs Rechnungen, Angaben und Texte, Verlauf; Speichern im Kopf (Entwurf: Frist, Gebühr, Texte, Notizen; danach nur Notizen), Warnung bei ungespeicherten Änderungen, Vorschau, Ausstellen und Senden speichern vorher.

## 0.12.0 – Kern 0.35 Seitenaufbau

Rechnungsseite mit stehendem Kopf (Nummer, Art und Kunde, Status, Format der E-Rechnung, Mahnstufe, Mahnsperre, Bezüge; Kennzahlen Brutto, Offen, Fällig; Aktionen; Speichern im Kopf, bei festgeschriebenen Rechnungen nur Notizen) und Tabs Angaben, Positionen (mit Summen und Abschlägen), Zahlungen, Mahnungen, E-Rechnung & Dateien, Verlauf. Fehler öffnen den Tab mit dem Feld (`tabOfField`), Warnung vor dem Verlassen mit ungespeicherten Änderungen. Partnerauswahl und Rückfragen aus dem Kern (`PartyPicker only="customer"`, `useDialog` statt `window.confirm` im ganzen Modul). Liste mit `SearchBar`, `FilterChips`, `Pagination`, `useListParams`. Teile ohne Zustand der Seite in `InvoiceParts.tsx`.

## 0.11.0 – braucht Kern 0.37

E-Rechnung übernommen (vorher Modul `auvo-erp-erechnung` 0.1.1: ZUGFeRD 2.5 im PDF/A-3, XRechnung 3.0.2 als Datei, KoSIT-Prüfung, strenge Prüfung, Ansprechpartner, Beispielrechnung). Manifest `replaces=["erechnung"]`: `auvo-erp migrate` zieht Freischaltung, Einstellungen (`einvoice_strict`, `einvoice_contact_*`), Recht (`rechnungen.erechnung.read`) und Favoriten (`/rechnungen/erechnung`) um. Neue Einstellung „Rechnungsformat (Standard)“ (`einvoice_default`, ZUGFeRD) für Kunden mit „Standard“. Seite „E-Rechnung“ als Tab der Rechnungen; Formatauswahl und Prüfung an jeder Rechnung ohne Abfrage eines Moduls. CI mit KoSIT-Validator.

## 0.10.0 – braucht Kern 0.32

Widgets für das Dashboard (`dashboardWidgets` in der `index.tsx`, `DashboardWidgets.tsx`): „Offene Rechnungen“ (Summen offen/überfällig, die am längsten fälligen; Anzahl, nur überfällige), „Umsatz“ (netto nach Rechnungsdatum, laufender Monat/Quartal/Jahr oder letzte 12 Monate, Vergleich zum Vorjahreszeitraum, Balken je Monat) und „Mahnvorschläge“ (Recht `rechnungen.dunning`, nutzt `/dunning/proposals`). Routen `GET /dashboard/open` und `GET /dashboard/revenue` (Recht `rechnungen.read`, Stichtag `on` für Tests). Umsatz für Kundenakte und Dashboard aus derselben Funktion (`service._revenue`).

## 0.9.1 – braucht Kern 0.31

Menüeintrag im Bereich „Verkauf“ der Sidebar.

## 0.9.0 – für die EÜR

`public.cash_payments(session, von, bis)`: Zahlungen mit Geldfluss im Zeitraum (ohne Skonto, Ausbuchungen und Verrechnungen), anteilig in Netto und Umsatzsteuer geteilt (`CashPayment.net + vat = amount`; bei Schlussrechnungen ohne die abgezogenen Abschläge), mit Kleinunternehmer-Kennzeichen, Art und Herkunft. Erstattungen negativ.

## 0.8.1

Modellklasse `TextBlock` heißt `InvoiceTextBlock`: Angebote, Aufträge und Rechnungen hatten denselben Klassennamen in der gemeinsamen Registry; Kern 0.28 meldet das als Fehler.

## 0.8.0 – braucht Kern 0.27

Haken beim Festschreiben für andere Module, zuerst E-Rechnung (`hooks.py`, `public.register_seal_hook`): `check()` vor der Nummer (Fehler = 422, keine Nummer verbraucht), `seal()` nach dem PDF ersetzt es ggf. (z. B. mit eingebettetem XML) und fügt Dateien an; nur wo das Modul aktiv ist (`core_api.module_active`), auch beim Storno. Dateien in `rechnungen_invoice_files` (nur anfügbar per Trigger, SHA-256, Download `/invoices/{id}/files/{datei}`, `send` = beim Versand anhängen). Je Rechnung `einvoice_format` (leer = wie beim Kunden; `pdf` = keine E-Rechnung) und `leitweg_id` (abweichend), mit dem Festschreiben gesperrt. „E-Rechnung prüfen“ im Entwurf (`POST /invoices/{id}/einvoice-check`, ändert nichts). `InvoiceInfo` mit `deductions`, `einvoice_format`, `leitweg_id`. Oberfläche: Felder und Kasten „E-Rechnung“ (`EInvoiceCard.tsx`) nur bei aktivem Modul `erechnung`. Migration r006.

## 0.7.0 – braucht Kern 0.26

Rechnungen und Mahnungen gehen per Mail an die E-Mail für Rechnungen des Kunden, wenn gesetzt (nur dorthin), sonst an den Ansprechpartner des Belegs bzw. die E-Mail des Kunden (`invoiceRecipient` in `frontend/api.ts`, vorbelegt und änderbar). Kennzahlen in der Übersicht der Kundenakte (`partyStats`, `PartyInvoiceStats.tsx`): Umsatz netto, offen, überfällig, Zahlungsverhalten, letzte Mahnung, Umsatz der letzten 5 Jahre als Balken; die Karte unter „Belege“ zeigt nur noch die Liste. `/summary` liefert dafür 5 Jahre Umsatz, `paid_count`, `payment_days_median`, `on_time_percent`, `slowest_invoice` (vollständig bezahlte Rechnungen mit Rechnungsdatum in den letzten 24 Monaten, `service.party_payment_behaviour`; Zahlungsdatum = letzter positiver Geldeingang, also nicht Verrechnungen, Abzüge wie „als Abzug verrechnet“ aus Dolibarr oder Ausbuchungen; Rechnungen mit Forderungsausfall oder sonstiger Ausbuchung zählen nicht) und `last_dunning`. Bei bezahlten Rechnungen ist das Zahlungsformular zu („Weitere Zahlung erfassen“), Ausbuchen mit Datum (Standard: letzter Geldeingang statt heute).

## 0.6.0

Karte „Rechnungen“ in der Kundenakte (`partyCards` in `frontend/index.tsx`, braucht Kern 0.22): offen und überfällig (Summe, Anzahl), Umsatz netto dieses und letztes Jahr, Hinweis auf Mahnsperren, die letzten 10 Belege mit Status, Mahnstufe und Mahnsperre, Link auf die gefilterte Liste und „Neue Rechnung“ mit vorbelegtem Kunden. `GET /api/rechnungen/parties/{id}/summary`; Umsatz = Netto aller festgeschriebenen Belege (Stornos und Rechnungskorrekturen negativ) minus der in Schlussrechnungen abgezogenen Abschläge (`service.party_revenue`), nach Rechnungsdatum. Liste liefert `dunning_block`.

## 0.5.0

Zahlungen aus anderen Modulen (für das Modul Bank): Herkunft an der Zahlung (`source` = Modul-ID, `source_ref` = Bezug dort, nur gemeinsam; Migration r005), angezeigt in der Zahlungskarte („Überweisung · Kontoauszug“, Hinweis beim Entfernen). In `public`: `open_invoices`, `record_payment` (mit `write_off_rest`, die Ausbuchung bekommt dieselbe Herkunft; Fehler als `PaymentError` mit deutschem Text), `find_payments` (Betrag, Datum ± Tage, ohne Ausbuchungen, Verrechnungen und schon zugeordnete), `payments_by_ids` (fehlt eine, wurde sie hier entfernt), `set_payment_source`, `delete_payment`. Prüfungen für Zahlungen stehen jetzt in `service.add_payment`/`delete_payment` (API und `public` gemeinsam), `service.write_off` gibt die angelegte Zeile zurück. `InvoiceInfo` hat Skonto (`skonto_percent`, `skonto_days`, `skonto_amount`, `skonto_until`).

## 0.4.0 – braucht Kern 0.21

Skonto: Satz und Frist an der Rechnung (`skonto_percent`, `skonto_days`, Migration r004, nach dem Festschreiben gesperrt), vorbelegt aus dem Kunden (`PartyInfo`) bzw. dem Standard in den Moduleinstellungen (`settings.py`, `ctx.add_settings`); Frist kürzer als das Zahlungsziel, kein Skonto bei Storno/Rechnungskorrektur und sofort fällig. Skonto vom zu zahlenden Betrag (nach Abschlägen), kaufmännisch gerundet; Text im Zahlungshinweis, Platzhalter `object_skonto_*`. Rest ausbuchen (`POST /invoices/{id}/write-off`, Gründe `skonto`, `bad_debt`, `write_off` mit Pflichtnotiz) als Zeile bei den Zahlungen (zählt zum Ausgleich, kein Geldeingang, entfernbar), beim Zahlungseingang mit `write_off_rest`; Vorschlag in der Oberfläche bei Zahlung in der Frist. Altbelege dürfen Ausbuchungen als `LegacyPayment.method` mitbringen.

## 0.3.0

Rechnungskorrektur (Art `credit_note`, im Beleg „Rechnungskorrektur“, nicht „Gutschrift“: das ist umsatzsteuerlich die Abrechnung durch den Kunden): aus einer Rechnung (`POST /invoices/{id}/credit-note`, Positionen negativ zum Bearbeiten) oder frei; beim Festschreiben höchstens bis zum noch nicht korrigierten Betrag, verrechnet mit dem offenen Betrag der Rechnung (Zahlungsart `offset`, paarweise über `related_invoice_id`, Entfernen löscht beide), Rest wird erstattet. Altbelege: `import_legacy(kind="credit_note", corrects_id=…, payments=[LegacyPayment…])`, `import_offset`, `dolibarr_invoice_ids`. Vorschau las `inv.kind` nach dem Rollback (behoben).

## 0.2.0 – braucht Kern 0.16

Mahnwesen: Mahnstufen und Basiszinssatz je Mandant, Mahnlauf mit Vorschlägen je Kunde und Stufe, Sammelmahnung, Verzugszinsen über Zeiträume (5/9 Prozentpunkte), Pauschale 40 € für Firmen, Gebühr, Ausstellen mit Nummer `M{jahr}{nr:05}` und PDF (GoBD-Sperre per Trigger), Versand mit Rechnungs-PDFs, Storno, Mahnsperre je Rechnung und je Kunde (eigenes Feld `mahnsperre`), Mahnverlauf in der Rechnung, Hinweis § 286 Abs. 3 BGB für Privatkunden, Mahnstand in `public`. Recht `rechnungen.dunning`.

## 0.1.0

Rechnung, Abschlags-, Schluss- und Stornorechnung; Festschreiben mit Nummer `R{jahr}{nr:05}`, PDF mit SHA-256, Sperre in API und Datenbank, aufsteigende Daten; aus Aufträgen (ganz, Abschlag in Prozent, Schlussrechnung mit Abzug der Abschläge; Auftrag abgerechnet/zurückgesetzt); Leistungsdatum/-zeitraum, Zahlungsziel aus dem Kunden; Zahlungen von Hand, überfällig; Versand per Mail (Konto „Rechnungen“); Textbausteine; eigene Felder; Liste mit Filtern und Summe offen; Schnittstelle `public` (lesen, PDF, Altbelege).
