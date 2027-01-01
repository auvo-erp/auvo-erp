# AuVo ERP – Eingangsrechnungen

Modul für [AuVo ERP](../../README.md): Rechnungen und Gutschriften
von Lieferanten erfassen, mit Belegdatei buchen (GoBD: danach unveränderbar), Zahlungen und
Skonto festhalten, Gutschriften verrechnen. Seit 0.9 mit **Rechnungsimport** (Upload und
Postfach, vorher Modul `auvo-erp-rechnungsimport`). Grundlage für den Bankabgleich der Ausgänge
und die Einnahmen-Überschuss-Rechnung.

> **Stand:** in Entwicklung (0.x). Änderungen ab 0.41:
> [`CHANGELOG.md`](../../CHANGELOG.md) des Repositorys, frühere Versionen des Moduls:
> [`CHANGELOG.md`](CHANGELOG.md).

Lizenz: GPL-3.0 (siehe [`LICENSE`](../../LICENSE)).

## Funktionen (0.2)

- Lieferant aus dem Kundenstamm (Rolle Lieferant) oder bei Kleinbeträgen nur der Name laut
  Beleg (z. B. Tankstelle)
- Positionen netto oder brutto, Steuer je Satz laut Beleg; Abweichung zur gerechneten Steuer
  bis 1 € ist ein Hinweis, darüber wird das Buchen gesperrt
- Belegseite (seit 0.10) mit Kopf (Status, Kennzahlen Brutto, Offen, Fällig, Skonto bis;
  Buchen, Stornieren) und Tabs Angaben, Positionen, Zahlungen, Lager und Verlauf
- Belegdatei (PDF, XRechnung-XML, PNG, JPEG, höchstens 20 MB) ist Pflicht; Vorschau neben den
  Tabs; dieselbe Datei kann nicht zweimal erfasst werden
- Warnung bei doppelter Rechnungsnummer desselben Lieferanten
- Buchen vergibt die Belegnummer `ER2026-00001` (Nummernkreis „Eingangsrechnungen
  (Belegnummer)“, unter Einstellungen → Nummernkreise änderbar); danach ist der Beleg unveränderbar,
  nur Notiz, Konten der Positionen, Fälligkeit (seit 0.43, mit Grund im Audit-Log) und Storno
  (mit Grund) bleiben. Belege über 0,00 € (seit 0.44) sind nach dem Buchen gleich bezahlt
- Zahlungen: Überweisung, bar, Karte, PayPal, sonstige, Skonto-Abzug; Gutschrift mit einer
  offenen Rechnung verrechnen
- Liste mit Filtern (zu zahlen, überfällig, Skonto möglich, Entwürfe …) und Summe der offenen
  Beträge; Karte und Kennzahlen „Einkauf“ in der Kundenakte
- Widget „Fällige Eingangsrechnungen“ für das Dashboard (seit 0.7): zu zahlen, überfällig,
  Skonto möglich mit Ersparnis, offene Gutschriften und die nächsten Fristen („Skonto bis …“,
  „fällig in 3 Tagen“, „2 Tage überfällig“); Einstellungen Anzahl und Zeitraum in Tagen
- Entwürfe aus anderen Modulen (z. B. Rechnungsimport) mit Herkunft und dem Lieferanten laut
  Beleg: passender Partner im Kundenstamm wird zugeordnet (USt-IdNr., Steuernummer, IBAN oder
  eindeutiger Name), sonst Vorschläge zum Zuordnen oder „Als Lieferant anlegen“ (mit Anschrift,
  USt-IdNr., Bankverbindung und Ansprechpartner; braucht zusätzlich `parties.write`). Seit 0.53
  lassen sich die erkannten Angaben vor dem Anlegen bearbeiten („Bearbeiten und anlegen …“);
  hat der Import keinen Lieferanten erkannt, wird er vollständig eingegeben. Die erkannten
  Daten bleiben als Herkunft unverändert am Beleg. `POST …/create-supplier` nimmt dafür
  optional `supplier` (Felder wie die erkannten Daten); eine Anschrift muss dann vollständig
  sein (Straße, PLZ, Ort)

## Kleinbelege (seit 0.66)

Kassenbons mit dem Handy erfassen, unter Einkauf → Eingangsrechnungen → Kleinbelege
(`/eingangsrechnungen/kleinbelege`, Recht `eingangsrechnungen.write`).

- **Erfassen:** Foto aufnehmen (oder JPEG, PNG, PDF wählen), Händler, Betrag brutto mit Steuersatz
  (auch mehrere), Wofür, Datum, Bezahlt mit. Der Browser verkleinert das Foto auf höchstens
  2400 Pixel und entfernt die Angaben der Kamera (Ort, Gerät). HEIC liest nicht jeder Browser;
  dann erscheint eine Meldung.
- **Wofür** bestimmt Bezeichnung und Konto der Position. Bei bekannten Händlern ist die zuletzt
  genutzte Kategorie vorgeschlagen. Händler kommen nicht in den Kundenstamm.
- **Prüfen und buchen:** Entwürfe mit Foto vergleichen, anhaken, „Geprüfte buchen“
  (`POST /receipts/book`, jeder Beleg für sich).
- **Bezahlt mit** (`paid_with`): Bar ist mit dem Buchen bezahlt (Zahlung am Belegdatum, braucht
  `eingangsrechnungen.pay`). Karte und PayPal bleiben offen („Wartet auf Kontoauszug“), bis die
  Zahlung im Modul Bank zugeordnet ist, sonst zählte die Ausgabe doppelt. Kleinbelege erscheinen
  nie unter „Zu zahlen“, „Überfällig“, im Dashboard oder bei den Überweisungen.
- **Hinweise:** gleicher Händler, Tag und Betrag (vielleicht doppelt); über 250 € reicht ein
  Kassenbon nicht für den Vorsteuerabzug (§ 33 UStDV).
- Das Foto ersetzt den Papierbeleg nicht: Dafür braucht es ein dokumentiertes Scan-Verfahren.

## Umsatzsteuer, die nicht auf dem Beleg steht (seit 0.97)

Bei Positionen mit 0 % gibt man an, wer die Umsatzsteuer schuldet: Leistung oder Ware aus der EU, Leistung
aus dem Drittland, § 13b UStG im Inland (jeweils mit dem deutschen Satz), „Position ist
Einfuhrumsatzsteuer“ (Betrag vom Zoll- oder Speditionsbeleg) oder „keine Steuer geschuldet“. Betrag und
Zahlung bleiben gleich, Steuer und Vorsteuer entstehen nur in der Voranmeldung (Modul Buchhaltung).

AuVo schlägt den Fall vor: aus der E-Rechnung oder dem Text der PDF, wie beim letzten Beleg des
Lieferanten oder nach seinem Land. Die Angabe gehört wie das Konto zur Buchung und bleibt an gebuchten
Belegen änderbar. Eine eigene Einstellung für die Erwerbsschwelle (§ 1a Abs. 3 UStG) gibt es nicht: Wer
mit seiner USt-IdNr. steuerfrei einkauft, verzichtet damit auf sie.

## Überweisung vorbereiten (seit 0.56)

GiroCode (EPC-QR) für die Banking-App, einzeln oder als Sammelüberweisung je Lieferant.

- **An der Rechnung:** Knopf „Überweisung vorbereiten“ im Kopf offener Rechnungen. Er öffnet
  im Tab „Zahlungen“ die Karte „Überweisung“ mit Vorschau.
- **Unter Finanzen → Überweisungen** (`/eingangsrechnungen/ueberweisungen`): offene
  Rechnungen und Gutschriften, nach Lieferant gruppiert, die dringendste Frist (Skonto oder
  Fälligkeit) zuerst. Mehrere Belege eines Lieferanten ergeben eine Überweisung über die Summe.
  Belege ohne Lieferant im Stamm gehen nur einzeln.
- **Betrag:** offener Betrag. Solange die Skontofrist läuft, ist Skonto abgezogen (je Beleg
  abwählbar). Angehakte offene Gutschriften werden abgezogen; danach die Gutschrift mit einer
  Rechnung verrechnen, damit der Kontoauszug aufgeht.
- **IBAN:** Bankverbindung aus dem Lieferantenstamm, bei mehreren zur Auswahl. Weicht die IBAN
  auf einem Beleg davon ab, gibt es eine Warnung (Schutz vor gefälschten Rechnungen). Ohne
  Stamm gilt die IBAN laut Beleg; nennen mehrere Belege verschiedene, geht es nur einzeln. Seit
  0.58 lässt sie sich per Knopf beim Lieferanten speichern (Recht „Kunden bearbeiten“). An der
  Rechnung zeigt die IBAN laut Beleg, ob sie zum Stamm passt, abweicht oder dort fehlt.
- **Verwendungszweck:** Zahlungsreferenz laut Beleg, sonst „Rechnung(en) <Nr. des
  Lieferanten>“, dazu „abzgl. Gutschrift …“ und „abzgl. Skonto“. So ordnet das Modul Bank den
  Ausgang später den Belegen zu. Längere Texte werden auf 140 Zeichen gekürzt (mit Warnung).
- **Vermerk statt Zahlung:** „Überweisung vorbereiten“ vermerkt die Überweisung als vorbereitet
  (Datum, Benutzer, Betrag je Beleg). Beim nächsten Mal warnt AuVo. Bezahlt ist der Beleg erst
  mit dem Kontoauszug oder einer erfassten Zahlung. Vermerke lassen sich erneut als QR-Code
  anzeigen oder entfernen, wenn nicht überwiesen wurde.
- **Über FinTS senden** (seit 0.88, Modul Bank): Hat ein Bankkonto einen FinTS-Zugang, lässt sich die
  vorbereitete Überweisung direkt an die Bank senden. Danach zeigt der Vermerk den Stand, der
  QR-Code entfällt und der Vermerk bleibt.
- **Sammelauftrag über FinTS** (seit 0.95, Modul Bank): Unter „Überweisungen“ Belege mehrerer
  Lieferanten anhaken und „Über FinTS senden“ wählen. Je Lieferant entsteht eine vorbereitete
  Überweisung, gesendet werden alle mit einer Freigabe. Solange nichts gesendet ist, lässt sich der
  Sammelauftrag verwerfen; unter „Zuletzt vorbereitet“ öffnet man ihn wieder.
- Der QR-Code entsteht lokal (segno), es geht keine Anfrage an Dritte.
- **SEPA-Datei** (seit 0.57): Unter „Überweisungen“ lassen sich Belege mehrerer Lieferanten
  zugleich anhaken. „SEPA-Datei erstellen“ liefert eine pain.001.001.09 (DK-Standard) mit
  Ausführungsdatum, je Lieferant eine Überweisung. Die Datei wird im Onlinebanking hochgeladen
  und dort mit TAN freigegeben. Auftraggeber sind IBAN, BIC und Kontoinhaber aus den
  Firmendaten. Jede Überweisung wird einzeln gebucht (keine Sammelbuchung), damit die Bank sie
  zuordnen kann. Alle Überweisungen der Datei werden vermerkt; mit einem Fehler bei einem
  Lieferanten entsteht keine Datei. Unter „Zuletzt vorbereitet“ lässt sich die Datei erneut
  herunterladen (gleiche Nachrichten-ID, mit Rückfrage gegen doppeltes Hochladen).

## Rechnungsimport (seit 0.9)

Unterpunkt „Import“ unter „Eingangsrechnungen“ in der Sidebar (`/eingangsrechnungen/import`, seit 0.12; vorher Tab): Lieferantenrechnungen per Upload
oder aus einem Postfach (IMAP) einlesen; erkannte Rechnungen werden Entwürfe.

- **E-Rechnungen exakt:** XRechnung, ZUGFeRD/Factur-X und Peppol in beiden Syntaxen (UN/CEFACT
  CII und OASIS UBL), Rechnung und Gutschrift: Positionen, Nachlässe, Steuer je Satz,
  Lieferant, IBAN, Verwendungszweck, Fälligkeit, Leistungszeitraum, Skonto (KoSIT-Format), EAN.
- **PDF mit Textebene per Heuristik** (keine OCR): Kopfangaben neben bekannten Bezeichnungen,
  Positionen nur, wenn Menge × Preis = Betrag und die Summe zum Netto passt; sonst eine Zeile je
  Steuersatz aus den Summen mit dem Hinweis „Positionen nicht erkannt“. Seit 0.54 auch
  Zahlungsbedingungen (Skonto „8 Tage 2 % Skonto“, Fälligkeit aus „bis zum …“ oder
  „innerhalb von 10 Tagen“), Leistungsdatum bzw. -zeitraum (auch „Zeitpunkt der Lieferung:
  04.2026“ als Monat, „Leistungsdatum entspricht Rechnungsdatum“), Verwendungszweck und Köpfe
  als Tabelle (Wert unter der Spaltenüberschrift). Eigene Mailadressen (Domain aus E-Mail und
  Website der Firmendaten) gelten nicht als Lieferant.
- **Lieferant über die Mail-Domain** (seit 0.54): nach USt-IdNr., Steuernummer und IBAN zählt
  die Domain der Mailadresse im Beleg (E-Mail, Rechnungs-E-Mail oder Ansprechpartner im
  Kundenstamm), vor dem Namen; Freemailer zählen nicht. Steht im Beleg keine Adresse, gilt der
  Absender der Mail, außer er kommt aus der eigenen Firma (weitergeleitet).
- **Dubletten:** dieselbe Datei an einem Beleg wird nie doppelt übernommen; gleiche
  Rechnungsnummer mit gleichem Betrag beim selben Lieferanten hält an („trotzdem übernehmen“).
- **Nicht erkannt:** bleibt in der Liste, lässt sich als leerer Entwurf übernehmen.
- **Liste als Eingangskorb:** zeigt standardmäßig „Zu prüfen“ (wartet, Dublette, nicht erkannt,
  Fehler und übernommene, deren Beleg noch ein Entwurf ist). Nach dem Buchen, Stornieren oder
  Löschen des Entwurfs steht er unter „Gebucht“ (auch bezahlt) bzw. nur noch unter „Alle“, jeweils
  mit dem Stand des Belegs (Entwurf, Gebucht, Storniert, Entwurf gelöscht) und dem Link zum Entwurf bzw.
  zum Beleg mit Nummer.
- **Postfach:** alle 5 Minuten (Worker), nur TLS mit Zertifikatsprüfung; Mails mit Anhängen
  nach „Verarbeitet“, ohne PDF/XML nach „Ohne Rechnung“. Eine XRechnung mit PDF in derselben
  Mail wird ein Beleg (XML als Original, PDF als Anlage). Zugang unter Einstellungen → Module →
  Eingangsrechnungen → Einstellungen.
- **Aus dem Posteingang** (seit 0.77): An einer Mail im persönlichen Postfach (Modul Posteingang,
  optional) übernimmt ein Klick den Anhang, mit denselben Regeln. Herkunft „Posteingang“; der Link
  zur Mail erscheint nur bei dem, der sie übernommen hat. Scans ohne Text bleiben „nicht erkannt“.
- Nicht übernommene Dateien löscht `auvo-erp purge` nach 6 Monaten (einstellbar).

**Umstieg vom Modul Rechnungsimport:** `auvo-erp migrate` übernimmt Tabelle (`ri_imports` →
`ei_imports`), Freischaltung, Einstellungen samt Passwort, Rechte (`rechnungsimport.*` →
`eingangsrechnungen.import.*`), den letzten Lauf der Aufgabe „Postfach abholen“ und Favoriten.
Danach das alte Paket deinstallieren (`uv pip uninstall auvo-erp-rechnungsimport`).

## Rechte

| Recht | Bedeutung |
|---|---|
| `eingangsrechnungen.read` | Belege und Dateien ansehen |
| `eingangsrechnungen.write` | erfassen, buchen, stornieren |
| `eingangsrechnungen.pay` | Zahlungen erfassen und entfernen, Überweisungen vorbereiten und Vermerke entfernen (Zwei-Faktor-Pflicht); Liste und Vorschau der Überweisungen reichen `read` |
| `eingangsrechnungen.import.read` | Import: Liste und Postfachstand ansehen, Dateien herunterladen |
| `eingangsrechnungen.import.write` | Import: hochladen, übernehmen, erneut versuchen, entfernen (Hochladen und Übernehmen braucht zusätzlich `eingangsrechnungen.write`) |

## Schnittstelle für andere Module

`auvo_erp_eingangsrechnungen.public`: `create_draft` (Entwurf mit Dateien, z. B. aus dem
Import; seit 0.2 mit `source`, `source_ref` und `supplier=SupplierData(...)`),
`get_invoice`, `open_invoices`, `invoice_by_file` / `find_invoices` (Dubletten, seit 0.3),
`record_payment` / `delete_payment` / `set_payment_source` / `payments_by_ids` /
`find_payments` (Bankabgleich), `cash_payments` (Zahlungen nach Konto und Steuersatz für die
EÜR, seit 0.6), `vat_events` (Vorsteuer nach Zeitpunkt, seit 0.94), `booked_invoices` (gebuchte Rechnungen eines Lieferanten, seit 0.8). Für das Senden
von Überweisungen (seit 0.88): `transfer_info`, `transfer_order` (sperrt und prüft Vermerk und
Belege), `transfer_xml` (Auftrag als pain.001) und `set_transfer_state`; für Sammelaufträge (seit
0.95) `transfer_batch`, `transfer_orders` (alle oder keine) und `transfers_xml`. Karten anderer Module
an einer vorbereiteten Überweisung: Platz `eingangsrechnungen.transfer` (`slotCards`, id = Vermerk),
an einem Sammelauftrag `eingangsrechnungen.batch` (id = Kennung des Sammelauftrags).

Haken (seit 0.8): `register_invoice_hook("<modul>", hook)` mit
`async invoice_changed(session, invoice, *, event)` für `event` „booked“ und „cancelled“; nur wo
das Modul aktiv ist, in der Transaktion des Belegs, Rückgabe sind Hinweise
(`InvoiceOut.notices`). Gebuchte Belege zeigen die Tabs anderer Module am Platz
`eingangsrechnungen.invoice` (`slotTabs`, seit 0.10; id = Beleg), z. B. den Tab „Lager“.

## Installation und Tests

Das Modul gehört zu [AuVo ERP](../../README.md) und wird mit dem Workspace installiert
(`uv sync` im Wurzelordner, siehe [`docs/entwicklung.md`](../../docs/entwicklung.md)). Danach
unter Einstellungen → Module je Mandant einschalten und den Rollen die Rechte geben.

```bash
cd backend
uv run pytest ../modules/eingangsrechnungen/tests     # eigener Lauf je Modul, Testdatenbank wie im Kern
```

## Für Entwickler

Es gelten die Regeln aus [`docs/entwicklung.md`](../../docs/entwicklung.md) und [`docs/module.md`](../../docs/module.md) des Repositorys.

- Nur `auvo_erp.core_api`, `auvo_erp.modules` und im Frontend `@auvo/core` verwenden. Andere
  Module (Bank, EÜR, Lager) greifen nur über `auvo_erp_eingangsrechnungen.public` zu, nie
  direkt auf die Tabellen.
- Modellklassen heißen `Purchase…` (`PurchaseInvoice`, `PurchaseLine`, `PurchaseTax`,
  `PurchaseFile`, `PurchasePayment`): Alle Module teilen eine Registry, `Invoice`,
  `InvoiceLine` und `Payment` gibt es schon in Rechnungen (sonst 500 in beiden Modulen).
- Tabellen mit Präfix `ei_`, Migrationen in `src/auvo_erp_eingangsrechnungen/migrations`
  (Revisionen `eNNN_…`, Zweig `eingangsrechnungen`).
- **Beträge laut Beleg:** Position = Menge × Preis (kaufmännisch gerundet), Steuer je Satz wie
  auf dem Beleg, sonst gerechnet (`service.tax_rows`). Abweichung bis 1 € ist ein Hinweis,
  darüber ein Hindernis (`VAT_TOLERANCE`). Die Vorschau im Frontend (`api.ts`, `taxPreview`)
  rechnet gleich; beide Seiten gemeinsam ändern (Beispiele in beiden Tests gleich).
- **GoBD:** Nach dem Buchen sind Beleg, Positionen, Steuer und Dateien unveränderbar
  (Trigger `ei_guard_invoice`, `ei_guard_child`); änderbar bleiben nur die Spalten in `MUTABLE`
  der Migration (Status, bezahlt, Notiz, Storno). Neue Spalten, die nach dem Buchen änderbar
  sein sollen, in einer neuen Migration in die Liste aufnehmen. Belegnummer aus dem Kreis
  `eingangsrechnungen.beleg` erst beim Buchen (lückenlos); Storno nur mit Grund und ohne Zahlungen.
- **Dateien** nur über `core_api` (Zweck `document`), Art am Inhalt erkannt (`service.sniff`),
  dieselbe Datei (SHA-256) nur an einem nicht stornierten Beleg. Echte Belege nie ins Repository
  (`.gitignore` sperrt PDF, XML, Bilder); Testdateien sind erfundene Bytes.
- Zahlungen mit Herkunft (`source`, `source_ref`) für die Bank; Verrechnung (`offset`) immer
  paarweise an Gutschrift und Rechnung, Entfernen löscht beide.
- **Überweisungen** (`transfers.py`, seit 0.56): Tabellen `ei_transfers` und
  `ei_transfer_items` (Migration `e007`). Es sind eigene Tabellen und keine Spalte am Beleg,
  weil der GoBD-Trigger gebuchte Belege sperrt. Routen `/api/eingangsrechnungen/transfers/…`:
  `open`, `preview` (ohne Vermerk), `POST` (Vermerk und QR-Code), `GET/DELETE {id}`. Der
  GiroCode kommt als SVG-Data-URI aus `core_api.girocode_svg`, mit weißem Hintergrund (auf
  dunkler Oberfläche sonst nicht scanbar). Der Menüpunkt liegt in der Gruppe `finanzen`.
  SEPA-Datei (`sepa.py`, seit 0.57, Migration `e008`): `POST /transfers/sepa` (mehrere
  `TransferIn`, Ausführungsdatum) und `GET /transfers/sepa/{msg_id}`. Die Datei ist pain.001.001.09
  mit stdlib-ElementTree, `BtchBookg` false und als Ende-zu-Ende-Referenz die ID der
  vorbereiteten Überweisung (später für den Abgleich nutzbar). Texte laufen durch `sepa_text`
  (DK-Zeichensatz mit Umlauten, & → +). Die Datei ist nicht gespeichert, sie wird aus den
  Vermerken neu erzeugt; ein Zeitstempel je Vermerk mit Mikrosekunden-Abstand hält Reihenfolge
  und `CreDtTm` gleich. `order_state` (seit 0.88, Migration `e012`): `pending` oder `accepted`, sobald
  über FinTS gesendet; solche Vermerke lassen sich nicht entfernen. Sammelauftrag: gemeinsame
  `batch_id` (seit 0.95, Migration `e013`), Routen `/transfers/batches`.
- **Rechnungsimport** (`intake/`, seit 0.9; bis 0.2.1 Modul `auvo-erp-rechnungsimport`):
  Tabelle `ei_imports` (Modell `PurchaseImport`, Migration `e005` übernimmt `ri_imports` per
  `adopt_table`), Routen `/api/eingangsrechnungen/import/…`, Rechte
  `eingangsrechnungen.import.read|write`, Einstellungen `import_*` (`settings.py`), Aufgabe
  `postfach`, Löschlauf `dateien`. Entwürfe entstehen weiter über `public.create_draft` (wie
  für andere Module); Herkunft `source = "rechnungsimport"` bleibt wegen der Bestandsdaten.
  - **Erkennung** (`extract.py`): XML → `einvoice.py` (CII/UBL nach EN 16931, portiert aus
    `auvorechnungsimport_einvoice.php`), PDF → eingebettetes XML per factur-x, sonst
    `textpdf.py` (pdfplumber, Heuristik aus `auvorechnungsimport.lib.php`). `extract` wirft
    nie. XML mit DTD/ENTITY wird abgelehnt (XXE), lxml ohne Netz und ohne Entities.
  - **Ablauf** (`service.py`): `add_import` legt die Datei ab (SHA-256 je Mandant eindeutig),
    `process` prüft der Reihe nach: Datei schon an einem Beleg → Dublette „file“ (nie
    übernehmbar); nichts erkannt → „unrecognized“; gleiche Nummer und Betrag beim selben
    Lieferanten → Dublette „number“. Sonst `create_draft` in einem Savepoint; danach werden die
    Dateikopien des Imports gelöscht (der Beleg hat eigene).
  - **Postfach** (`mailbox.py`): imaplib im Thread, `connect` wird in Tests durch `FakeImap`
    ersetzt. Erst festschreiben, dann verschieben; wiederholbar über die Message-ID.
    Ordnernamen in modifiziertem UTF-7 (`encode_folder`).
  - Testdaten erfunden (`tests/import_samples.py`: XRechnung CII/UBL, ZUGFeRD, Text-PDF).
- **Steuerschuld** (`taxcase.py`, Migration e014): `ei_lines.tax_case` und `case_rate`, nur bei 0 %.
  Vorschlag, Hinweise und Änderung nach dem Buchen (`PUT /invoices/{id}/tax-cases`). Zeitpunkte in `vat.py`.

## Offen

- Lastschrift.
- Artikelzuordnung: Packungseinheiten umrechnen (bisher nur gleiche Einheit), gelernte Regeln
  ansehen und löschen.
- Bank: Ausgänge den Eingangsrechnungen zuordnen (über `public`).
- Kontierung: gelernte Regeln ansehen und löschen, Konto je Lieferant von Hand festlegen.
- Löschlauf nach Aufbewahrungsfrist (mit dem Löschkonzept).
- Seite im neuen Aufbau (Kopf, Tabs, Beleg als Seitenspalte) mit 0.10.
- Kleinbelege (Tankstelle, Baumarkt): Fotos (JPG, PNG, HEIC) im Import annehmen, per Upload und
  Mail, Foto als Beleg am Entwurf; Schnellerfassung mit Datum, Betrag brutto, Steuersatz und
  Händler ohne Eintrag im Kundenstamm.
- OCR (ocrmypdf mit Tesseract, lokal im Worker, nur für PDFs ohne Textebene) erst, wenn
  gescannte Rechnungen regelmäßig vorkommen; bisher haben alle eine Textebene.
- Überweisungen: Kundennummer beim Lieferanten im Verwendungszweck; Abgleich im Modul Bank
  über die Ende-zu-Ende-Referenz.
- Import: Spam-Kopfzeile auswerten; Erinnerungsmail bei offenen Einträgen; mehrere Postfächer;
  OAuth2 (Microsoft, Google); erkannte Angaben vor der Übernahme bearbeiten.

## Lizenz

GPL-3.0-or-later, siehe [`LICENSE`](../../LICENSE).
