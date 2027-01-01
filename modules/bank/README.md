# AuVo ERP – Modul Bank

Kontoauszüge für [AuVo ERP](../../README.md) (GPL-3.0) einlesen,
Eingänge den Rechnungen und Ausgänge den Eingangsrechnungen zuordnen, Buchungen ohne Beleg
kontieren, auch von einem gemischt genutzten Konto. Braucht das Modul
[Rechnungen](../rechnungen/README.md) ab 0.5; die Module
[Eingangsrechnungen](../eingangsrechnungen/README.md) (ab 0.3) und
[Buchhaltung](../buchhaltung/README.md) (ab 0.1, vorher Konten) sind optional. Übertragen aus dem
Dolibarr-Modul [AuVo Bankimport](https://github.com/auvo-erp/dolibarr-auvo-bankimport).

> **Stand:** in Entwicklung (0.x). Änderungen ab 0.41:
> [`CHANGELOG.md`](../../CHANGELOG.md) des Repositorys, frühere Versionen des Moduls:
> [`CHANGELOG.md`](CHANGELOG.md).

- **Konten:** Unter Bank → Konten Name, IBAN (mit Prüfziffer) und BIC. Ein Auszug wird über die
  IBAN seinem Konto zugeordnet; angezeigt werden Kontostand laut letztem Auszug und offene
  Buchungen. Archivierte Konten nehmen keine Auszüge an. Seit 0.5 auch **PayPal-Konten** (mit der
  E-Mail des Kontos statt IBAN) und der Schalter **rein geschäftlich**: Dann wird jede Buchung
  offen eingelesen, nichts nur als Prüfsumme. Seit 0.44 auch **Karten** (guthabenbasierte
  Kreditkarte mit IBAN, z. B. C24 Mastercard) und **Konten bearbeiten** (Stift): Name, BIC,
  „rein geschäftlich“, bei PayPal die E-Mail, Art zwischen Bankkonto und Karte; die IBAN nur bis
  zum ersten Einlesen (sonst würde AuVo schon eingelesene Buchungen nicht wiedererkennen). Jede
  Änderung steht im Audit-Log.
- **Karte / C24** (seit 0.44): Export „Transaktionen“ als CSV. Die Datei gehört über die Spalte
  „Kontonummer“ (letzte zehn Stellen der IBAN) zur Karte, eine Kontowahl gibt es nicht.
  Kartenzahlungen haben den Händler als Gegenseite, Zeitpunkt des Karteneinsatzes und Ort stehen
  im Text; Kategorien von C24 werden nicht übernommen. Die Aufladung vom Girokonto ist eine
  Umbuchung zwischen eigenen Konten (über die IBAN, nie privat), Zinsen und Gebühren sind
  Buchungen ohne Beleg. Ohne Transaktionsnummer kommt die Prüfsumme aus Datum, Zeitpunkt, Betrag,
  Gegenseite und Text.
- **Umsatzliste jeder anderen Bank** (seit 0.99): CSV oder Excel, höchstens 5000 Zeilen. Beim
  ersten Mal Konto wählen und die vorgeschlagenen Spalten prüfen; das Konto merkt sich die
  Zuordnung. Danach geht es ohne Rückfrage, wenn die IBAN des Kontos in der Datei steht, sonst
  ist nur das Konto zu bestätigen. Vorgemerkte und abgelehnte Umsätze werden übersprungen, nicht
  lesbare Zeilen genannt. Beträge werden gegen die Spalte mit dem Kontostand geprüft.
  Gleicht eine Buchung an Tag und Betrag einer schon eingelesenen (z. B. aus CAMT), wird sie
  nicht übernommen, sondern zum Anhaken gezeigt.
- **Karten ohne IBAN** (seit 0.99): Den Ausgleich auf dem Bankkonto als Umbuchung zuordnen;
  vorgeschlagen wird jede offene Gegenbuchung mit demselben Betrag.
- **PayPal** (seit 0.5): Bericht „Aktivitäten herunterladen“ als CSV (Spalten auf Deutsch oder
  Englisch). Übernommen werden abgeschlossene Zeilen mit Wirkung auf das Guthaben (nicht:
  ausstehend, Einbehalt/Reserve, „Memo“, andere Währung). Jede Zahlung über den Bruttobetrag,
  die Gebühr als eigene Buchung, gleich ohne Steuer auf das Gebührenkonto gebucht (Einstellung,
  Standard 4970; ohne Modul Buchhaltung nur mit Notiz). Die Prüfsumme kommt aus dem
  Transaktionscode, erneutes Einlesen ergibt keine Doppelten. Gegenseite ist die E-Mail des
  Partners; „Rechnungsnummer“ steht im Verwendungszweck. Abbuchungen auf das Bankkonto und
  Aufladungen (auch die Lastschrift für eine Zahlung) werden mit der Buchung „PayPal …“ auf dem
  Bankkonto als Umbuchung vorgeschlagen; eine solche Bankbuchung gilt als geschäftlich, sobald es
  ein PayPal-Konto gibt. Bei mehreren PayPal-Konten wählt man das Konto beim Hochladen.
- **PayPal über die API** (seit 0.45): Statt der CSV ruft AuVo die Umsätze eines PayPal-Kontos
  über die REST-API ab. Einrichten: im PayPal-Entwicklerbereich eine App (Live) anlegen, ihr die
  Rechte „Transaction Search“ und für den Kontostand „List Balances“ geben, dann unter System →
  Module → Bank Client-ID, Secret (verschlüsselt gespeichert) und die E-Mail des Kontos
  eintragen. Auf einem rein geschäftlichen Konto läuft der Abruf stündlich im Worker; sonst nur
  über „PayPal abrufen“ (dann mit der Liste der privaten Buchungen wie beim Hochladen). Abgerufen
  wird ab dem letzten Einlesen mit drei Tagen Überlappung (PayPal zeigt neue Zahlungen bis zu
  drei Stunden später). Gleiche Prüfsumme wie bei der CSV, beides lässt sich mischen.
- **Umsätze über FinTS** (seit 0.63): Statt der Datei holt AuVo die Umsätze eines Bankkontos direkt
  bei der Bank, nur auf Knopfdruck. Einrichten: die Registrierungsnummer der Deutschen
  Kreditwirtschaft (je Installation, [fints.org](https://www.fints.org), kostenlos) unter System →
  Module → Bank eintragen, dann unter Bank → Konten beim Konto Bankleitzahl, FinTS-Adresse und
  Benutzerkennung. Beim Abruf gibt man die PIN ein und bestätigt je nach Bank in der Banking-App
  oder mit einer TAN. Die **PIN wird nie gespeichert**, sie steht bis zum Ende des Abrufs
  (höchstens fünf Minuten nach der letzten Eingabe) im Arbeitsspeicher; Registrierungsnummer,
  Kennung und Bankparameter liegen verschlüsselt in der Datenbank. Nach einer Fehlermeldung der
  Bank gibt es keinen zweiten Versuch mit derselben PIN. Danach läuft alles wie beim Hochladen, mit
  der Liste der privaten Buchungen und denselben Prüfsummen. Schreibt die Bank einen
  Verwendungszweck über FinTS anders als in der Datei, weist das Ergebnis auf vielleicht doppelte
  Buchungen hin. Voraussetzung ist, dass die Bank Umsätze im Format CAMT anbietet (HKCAZ). Nutzt
  [python-fints](https://github.com/raphaelm/python-fints) (LGPL). Die API muss als ein einziger
  Prozess laufen.
- **Überweisen über FinTS** (seit 0.88): Vorbereitete Überweisungen aus den Eingangsrechnungen gehen
  direkt an die Bank, einzeln oder als Sammelauftrag und nur auf Knopfdruck. Braucht den FinTS-Zugang am Konto und das Recht
  `bank.pay` (mit Zwei-Faktor) zusätzlich zu `eingangsrechnungen.pay`.
  - **Empfängerprüfung:** Die Bank gleicht Name und IBAN ab. Passt der Name, geht es gleich zur
    Freigabe. Bei einem ähnlichen Namen oder wenn die Bank nicht prüfen kann, fragt AuVo nach. Passt
    er nicht, wird nicht überwiesen.
  - **Freigabe** in der Banking-App oder mit TAN; die PIN wird nicht gespeichert. Bei Kleinbeträgen
    oder eigenen Konten verzichten manche Banken auf die Freigabe.
  - **Unklar:** Kommt nach dem Senden keine eindeutige Antwort (Abbruch, abgelaufene Sitzung,
    Abbrechen während der Freigabe), sperrt AuVo die Überweisung. Bitte im Online-Banking nachsehen
    und „Wurde ausgeführt“ oder „Wurde nicht ausgeführt“ wählen. Gesendet wird nie von selbst zweimal.
  - **Sammelauftrag** (seit 0.95): Überweisungen an mehrere Lieferanten mit einer Freigabe. Die Bank
    prüft jeden Empfänger; Abweichungen bestätigt man einmal für alle. Passt ein Name nicht, geht der
    ganze Auftrag nicht hinaus und lässt sich ohne diesen Lieferanten neu senden. Bietet die Bank für
    Sammelaufträge keine Empfängerprüfung an, wird nicht gesendet. AuVo verlangt Einzelbuchung; bucht
    die Bank trotzdem eine Summe, lässt sie sich im Kontoauszug auf die Rechnungen verteilen.
  - **Höchstbetrag** je Überweisung (1.000 €) und je Sammelauftrag (3.000 €) in den Einstellungen; 0
    schaltet ab. Jeder Auftrag steht mit Ergebnis im Audit-Log.
- **Einlesen:** CAMT.052 oder CAMT.053 (XML, alle Schema-Versionen, bis 10 MB) unter Bank →
  Offene Buchungen. Die Datei wird nur gelesen, nicht gespeichert. Dateien mit DTD werden
  abgelehnt (Schutz gegen XXE). Eingelesen werden Eingänge und (seit 0.4) Ausgänge; alte
  Auszüge lassen sich dafür erneut einlesen, bekannte Eingänge werden übersprungen. Übersprungen
  und nicht gespeichert: vorgemerkte Umsätze (kommen mit dem nächsten Auszug) und Umsätze in
  anderer Währung. Jede Buchung bekommt eine Prüfsumme (Konto, Buchungstag, Betrag, Gegenkonto,
  Ende-zu-Ende-Referenz, Verwendungszweck, mit einem Zufallswert je Konto); dieselbe Buchung in
  CAMT.052 und CAMT.053 hat dieselbe, überlappende Zeiträume sind also kein Problem.
- **Geschäftlich oder privat:** Ein Eingang ist geschäftlich, wenn eine erfasste Zahlung mit
  gleichem Betrag (Datum ± 3 Tage, einstellbar) noch keiner Buchung gehört, eine offene
  Rechnungsnummer (oder Bestellnummer des Kunden) im Verwendungszweck steht, das Gegenkonto als
  Bankverbindung bei einem Kunden steht (bei mehreren Kunden werden deren Rechnungen angeboten,
  keine vorausgewählt; archivierte zählen nicht), eine geschäftliche Regel greift oder die Gegenseite genau wie ein Kunde heißt
  (Reihenfolge, Groß-/Kleinschreibung, Satzzeichen und Umlaute egal; nur ein Hinweis, nichts
  vorausgewählt). Ein Ausgang ist geschäftlich, wenn eine erfasste Zahlung an einer
  Eingangsrechnung passt, die Rechnungsnummer des Lieferanten oder die Zahlungsreferenz einer
  offenen Eingangsrechnung im Verwendungszweck steht, das Gegenkonto dem Lieferanten gehört
  (Bankverbindung im Stamm oder IBAN am Beleg), die Gegenseite wie ein Lieferant heißt oder eine
  geschäftliche Regel greift. In beiden Richtungen geschäftlich: Buchungen von oder an ein eigenes
  Konto (Umbuchung). Eine private Regel gewinnt gegen alles außer einer erfassten Zahlung. Alles
  andere gilt als privat: Davon bleibt nur die Prüfsumme. Nach dem Einlesen stehen die privaten
  **einmalig** zum Anhaken da, falls doch geschäftlich (auf Wunsch mit Regel für das Gegenkonto);
  die Angaben gehen dafür signiert an den Browser und zurück.
- **Kleinbelege (seit 0.66):** Ein Ausgang mit genau dem Betrag eines Kleinbelegs, der mit Karte
  oder PayPal bezahlt ist, gilt bis 10 Tage nach dem Belegdatum als geschäftlich und wird
  vorgeschlagen, auch wenn der Händler im Kontoauszug anders heißt. Deshalb Kleinbelege buchen,
  bevor der Kontoauszug eingelesen wird.
- **Erneut einlesen (seit 0.43):** Schon als privat gespeicherte Buchungen werden mit den Angaben
  aus der Datei erneut geprüft. Passen sie jetzt zu einem Beleg (z. B. einer inzwischen gebuchten
  Eingangsrechnung), stehen sie in derselben Liste, schon angehakt und als „früher privat, jetzt
  erkannt“ markiert; übernommen wird erst auf Klick. Greift eine private Regel, bleiben sie
  privat; die Zusammenfassung nennt dann die Zahl „privat durch Regel“.
- **Offene Buchungen:**
  - **Rechnung bezahlen:** eine oder mehrere offene Rechnungen (Vorschläge, dazu Suche nach
    Nummer oder Kunde). Der Betrag wird der Reihe nach verteilt; fehlt etwas, kann der Rest der
    letzten als Skonto oder Forderungsausfall ausgebucht werden. Vorbelegt mit Skonto, wenn der
    Abzug zum Skonto der Rechnung passt und in der Frist gezahlt wurde oder „Skonto“/„abzgl.“ im
    Verwendungszweck steht. Je Rechnung entsteht eine Zahlung mit Herkunft „Kontoauszug“.
    Das Gegenkonto wird als Bankverbindung beim Kunden gespeichert (abschaltbar, nur mit Recht
    `parties.write`), die nächste Zahlung von dort erkennt AuVo dann am Konto.
  - **Eingangsrechnung bezahlen** (Ausgang) bzw. **Gutschrift erstattet** (Eingang, seit 0.4):
    offene Belege der Eingangsrechnungen, verteilt wie bei den Rechnungen, Rest auf Wunsch als
    Skonto; Vorauswahl über Nummer im Verwendungszweck oder das Konto des Lieferanten. Ist die
    Zahlung höher (z. B. mit Mahngebühr), stehen die übrigen offenen Belege desselben
    Lieferanten dabei, vorausgewählt, wenn sie genau aufgehen (seit 0.43); mehr als offen lässt
    sich nicht zuordnen. Je Beleg
    eine Zahlung mit Herkunft „Kontoauszug“, das Gegenkonto wird beim Lieferanten gespeichert.
  - **Erfasste Zahlung:** Eine schon von Hand eingetragene Zahlung (Rechnungen oder
    Eingangsrechnungen) bekommt den Bezug zum Kontoauszug, es entsteht keine zweite.
  - **Ohne Beleg** (seit 0.4): mit dem Modul Buchhaltung auf ein Konto, z. B. 4970 Gebühren, 4360
    Versicherung, 1800 Entnahme, 1890 Einlage, wahlweise mit dem im Betrag enthaltenen
    Steuersatz (19 % oder 7 %; die EÜR rechnet ihn heraus, außer als Kleinunternehmer); „Für dieses
    Gegenkonto merken“ legt eine Regel mit Konto an. Ohne das Modul Buchhaltung mit Notiz.
  - **Umbuchung** (seit 0.4): Gegenbuchung auf einem anderen eigenen Konto (gleicher Betrag,
    umgekehrtes Vorzeichen, Datum ± Toleranz); beide werden zusammen erledigt (Geldtransit, nicht
    in der EÜR).
  - **Privat:** Der Inhalt wird gelöscht, die Prüfsumme bleibt; auf Wunsch das Gegenkonto als
    privat merken.
- **Navigation (seit 0.8, Kern 0.39):** „Bank“ zeigt die offenen Buchungen; Erledigt, Konten
  und Regeln sind Unterpunkte in der Sidebar. Suche, Filter und Seite stehen in der Adresse.
- **Erledigt:** Liste mit den Zahlungen, dem Konto oder der Gegenbuchung je Buchung, Filter
  Eingänge, Ausgänge und „Nicht kontiert“ (ohne Beleg erledigt, aber ohne Konto, z. B. vor 0.4),
  und „Rückgängig“ (angelegte Zahlungen werden entfernt, zugeordnete gelöst, eine Umbuchung
  öffnet beide Buchungen). Wird eine Zahlung in den Rechnungen oder Eingangsrechnungen entfernt,
  ist die Buchung wieder offen.
- **Regeln:** Gegenkonto (IBAN), PayPal-Adresse (seit 0.5, auch mit Kunde; beim Zuordnen
  gelernt) oder Text (in Gegenseite, Verwendungszweck, Buchungstext) als
  geschäftlich oder privat, geschäftliche mit Konto und Steuersatz für Buchungen ohne Beleg. Konten von Kunden stehen als Bankverbindung in der Kundenakte; alte
  IBAN-Regeln mit Kunde (bis 0.1) übernimmt der Knopf „Übernehmen“ unter Regeln dorthin.
- **Aufbewahrung:** Buchungen werden 8 Jahre nach Ende des Buchungsjahres gelöscht (täglicher
  Aufräumlauf des Kerns, `auvo-erp purge`); die Frist ist unter Einstellungen → Module → Bank
  einstellbar (mindestens 8 Jahre). Die Zahlungen an den Rechnungen bleiben.
- **Dashboard** (seit 0.6): Widget „Bankbuchungen“ mit den letzten Buchungen der Firma (private
  nie), offenen und nicht kontierten Buchungen und einem Hinweis, wenn ein Konto seit mehr als
  7 Tagen nicht eingelesen wurde. Einstellungen: Anzahl, nur offene. Kontostände zeigt es nicht,
  weil auf den Konten auch private Buchungen liegen.
- **Für andere Module** (`auvo_erp_bank.public`, seit 0.4): `account_bookings` (ohne Beleg
  kontierte Buchungen im Zeitraum mit Konto und Steuersatz) und `unsettled_count` (offene oder
  nicht kontierte Buchungen), z. B. für die EÜR.
- **Rechte:** `bank.read` (ansehen), `bank.import` (einlesen, zuordnen, kontieren, privat markieren),
  `bank.manage` (Konten und Regeln, mit Zwei-Faktor-Pflicht). Einlesen, Zuordnen, Rückgängig
  und Privat stehen im Protokoll (Privat ohne Inhalt), Konten und Regeln mit Änderungen.
- **Einstellungen** (Einstellungen → Module → Bank): Datumsabweichung für erfasste Zahlungen,
  Aufbewahrung, Konto für PayPal-Gebühren.

## Datenschutz

Gespeichert werden nur geschäftliche Buchungen (Eingänge und seit 0.4 Ausgänge) mit Datum,
Betrag, Gegenseite, IBAN bzw. PayPal-Adresse und Verwendungszweck. Von privaten Buchungen bleibt nur die Prüfsumme
ohne Datum oder Betrag; die Datenbank erzwingt das (CHECK `ck_bank_lines_private`). Entnahmen und
Einlagen lassen sich deshalb nur aus ausdrücklich kontierten Buchungen (1800/1890) summieren. Die
Auszugsdatei wird nicht gespeichert.

Von Überweisungen über FinTS bleiben Empfänger, IBAN, Betrag, Verwendungszweck, Ergebnis der
Empfängerprüfung (bei ähnlichem Namen der Name laut Bank) und Rückmeldung der Bank, so lange wie
die Buchungen. PIN und TAN werden nicht gespeichert.

## Installation und Tests

Das Modul gehört zu [AuVo ERP](../../README.md) und wird mit dem Workspace installiert
(`uv sync` im Wurzelordner, siehe [`docs/entwicklung.md`](../../docs/entwicklung.md)). Danach
unter Einstellungen → Module je Mandant einschalten und den Rollen die Rechte geben.

Die Testauszüge sind erfunden.

```bash
cd backend
uv run pytest ../modules/bank/tests     # eigener Lauf je Modul, Testdatenbank wie im Kern
```

## Für Entwickler

Es gelten die Regeln aus [`docs/entwicklung.md`](../../docs/entwicklung.md) und [`docs/module.md`](../../docs/module.md) des Repositorys.

- Nur `auvo_erp.core_api`, `auvo_erp.modules`, `auvo_erp_rechnungen.public`, optional
  `auvo_erp_eingangsrechnungen.public` und `auvo_erp_buchhaltung.public` (nur über `links.py`:
  `purchases`/`konten` liefern None, wenn nicht installiert oder nicht aktiv) und im
  Frontend `@auvo/core` verwenden. Zahlungen nie direkt in die Tabellen der Module schreiben,
  sondern über `record_payment`, `set_payment_source`, `delete_payment` (Herkunft
  `source="bank"`, `source_ref` = ID der Buchung; `service.payment_api(module)` wählt das
  Modul). `bank_line_payments.payment_id` ohne Fremdschlüssel, `module` sagt, wem sie gehört;
  Zahlungen eines nicht aktiven Moduls nie als entfernt behandeln (`sync_removed`).
- Tabellen mit Präfix `bank_`, Migrationen in `src/auvo_erp_bank/migrations` (Revisionen
  `bNNN_…`, Zweig `bank`).
- **Datenschutz:** Private Buchungen nur als Prüfsumme (`status = 'private'`, alle Spalten aus
  `CONTENT` leer, CHECK `ck_bank_lines_private`). Neue Inhaltsspalten in `CONTENT` (Modell) und
  in der Migration aufnehmen. Gilt seit 0.4 auch für Ausgänge. Auszugsdateien nie speichern; private
  Buchungen nie protokollieren (Audit-Text ohne Betrag, Name, IBAN). Echte Kontoauszüge nie
  ins Repository (`.gitignore` sperrt `*.xml` außer `tests/fixtures`); Testauszüge erzeugt
  `tests/camtdata.py` mit erfundenen Daten.
- **PayPal-Leser** (`paypal.py`) ohne Datenbank; Prüfsumme `row_hash` (Transaktionscode) nicht
  ändern. Echte PayPal-CSVs nie ins Repository; Testdaten erzeugt `tests/test_paypal.py`.
- **PayPal-API** (`paypal_api.py`, seit 0.45) ohne Datenbank; Netzwerk nur über `_request`
  (urllib im Thread, Tests ersetzen es, siehe `tests/test_paypal_api.py`). Ereigniscodes T15/T21/T98
  (Einbehalte) zählen nicht, T03/T04 sind Bewegungen zum eigenen Bankkonto. Einlesen über
  `service.import_items` wie bei Dateien; Aufgabe `service.paypal_job`.
- **Umsatzlisten** (seit 0.99): `tabular.py` liest ohne Datenbank, `tables.py` macht Vorschau
  und Einlesen (`POST /imports/preview`, `POST /imports/table`). Neue Überschriften gehören in
  `TARGETS`, feste Vorlagen je Bank gibt es mit Absicht nicht. `bank_accounts.table_format`
  enthält nur Überschriften und Zuordnung, nie Umsätze, und schaltet die Prüfung auf Doppelte
  (`service._duplicates`) für alle Quellen des Kontos ein. Die Prüfsumme (`row_hash`) nicht
  ändern. Testdaten erfindet `tests/test_umsatzliste.py`.
- **C24-Leser** (`c24.py`, seit 0.44) ohne Datenbank, erkannt am Spaltenkopf vor PayPal; Konto
  über die Kontonummer (`_card_account`, auch Bankkonten). Prüfsumme `row_hash` (Felder der Zeile
  plus laufende Nummer gleicher Zeilen) nicht ändern. Testdaten erzeugt `tests/test_karte.py`.
  Die IBAN eines Kontos ist nach dem ersten Einlesen fest (`PATCH /accounts` antwortet 409).
- **CAMT-Leser** (`camt.py`) ohne Datenbank: lehnt DTD/ENTITY und UTF-16 vor dem Parsen ab
  (XXE, Entity-Expansion). Prüfsumme (`entry_hash`) nicht ändern, sonst tauchen schon
  eingelesene Buchungen wieder auf; der Zufallswert je Konto (`hash_salt`) wird nie ausgegeben
  und signiert auch die privaten Buchungen für „doch übernehmen“ (HMAC).
- **Einordnung** (`service.suggest`): Reihenfolge wie im Dolibarr-Modul (Docstring von
  `service.py`); Eingänge `_suggest_in`, Ausgänge `_suggest_out`, Belege der Eingangsrechnungen
  `_purchase_candidates`, Umbuchungen `transfer_candidates`. Beträge: Eingang positiv, Ausgang
  negativ; Zahlungen in den anderen Modulen sind immer positiv (`abs`). Vorschläge werden beim
  Anzeigen neu berechnet, nicht gespeichert. `GET /lines` gleicht vorher Zahlungen ab, die in
  den Rechnungen oder Eingangsrechnungen entfernt wurden (`sync_removed`) und öffnet deren
  Buchungen wieder.
- **Überweisen** (`transfers.py` mit Datenbank, `fints_transfer.py` Ablauf mit der Bank, seit 0.88):
  Tabelle `bank_transfers` (Migration `b006`), Routen `/api/bank/transfers/…`, Karte am Platz
  `eingangsrechnungen.transfer`; Sammelauftrag (seit 0.95) mit `batch_id` (Migration `b007`), Routen
  `/api/bank/transfer-batches/…`, Karte am Platz `eingangsrechnungen.batch`. Regeln, die nicht aufgeweicht werden dürfen:
  - Vor jeder Nachricht, die Geld bewegen kann, liefert der Ablauf `Ask("ready")`; `transfers.py`
    prüft dann noch einmal, setzt `sending` bzw. `pending` und schreibt fest. Erst danach wird
    gesendet. Ein eindeutiger Index lässt je Vermerk nur einen solchen Auftrag zu.
  - Fehler nach dem Senden sind `Unclear`, außer die Bank lehnt eindeutig ab. Nie wiederholen.
  - Der Ablauf folgt den Rückmeldungscodes (FinTS „Verification of Payee“ 1.02): `3945` Auftrag ruht,
    mit HKVPA und bytegleichem Auftrag neu senden; ohne `3945` HKVPA zusammen mit der Freigabe;
    `3091` kein HKVPA; `3040` Ergebnis mit Polling-ID und Aufsetzpunkt nachfragen; `3076` keine
    Freigabe nötig. Als Ausführung zählt nur `0010`/`0020` zum Auftrag oder zur Freigabe.
  - Sammelauftrag (HKCCM): eine Zeile je Überweisung, alle mit demselben Stand. Der Prüfbericht
    nennt nur Abweichungen einzeln, Treffer nur als Anzahl; wer fehlt, gilt nur mit passender Anzahl
    als Treffer, sonst als nicht prüfbar. `3210`, `3220` und `9220` (einzelne Posten fehlerhaft) sind
    unklar. „Einzelbuchung erlaubt“ (HICCMS) gilt nicht für pain.001 mit `BtchBookg` und wird
    ignoriert.
  - Tests gegen eine nachgebildete Bank (`tests/fintsbank.py`, `tests/test_fints_ueberweisung.py`,
    `tests/test_fints_sammel.py`).
- Tests für Ausgänge, Kontierung und Umbuchungen in `tests/test_ausgaenge.py` (eigene Fixture
  `module_candidates` mit Eingangsrechnungen, Konten und einem Prüfmodul für `public`;
  übersprungen, wenn die Module fehlen).
## Offen

- PayPal: Fremdwährung (bisher übersprungen), API-Zugang für mehr als ein Konto, Kunden über
  ihre E-Mail im Kundenstamm erkennen (bisher Regel nach E-Mail).
- Feld „für Zeitraum“ bei Umsatzsteuer ans Finanzamt (10-Tage-Regel), sobald der Mandant nicht
  mehr Kleinunternehmer ist.
- Ausgänge an Kunden (Erstattung einer Gutschrift aus dem Modul Rechnungen).
- Konto einer ohne Beleg erledigten Buchung direkt ändern (bisher Rückgängig und neu).
- FinTS: Terminüberweisung. Den Ausgang im Kontoauszug über
  die Ende-zu-Ende-Referenz der Überweisung zuordnen.
- EBICS, MT940, Kontoauszüge als PDF; Gebührenspalten und fremde Währung in Umsatzlisten.
- Textregel mit Kunde von Hand anlegen (Kundenauswahl in der Oberfläche; die API kann es).
- Alte IBAN-Regeln mit Kunde samt `Context.party_ibans` entfernen, sobald alle Mandanten
  übernommen haben.
- Kleine Betragsabweichung zu erfassten Zahlungen (Dolibarr: bis 1 €) als Vorschlag.
- Rückbuchungen (Lastschrift-Rückgabe) als negative Zahlung an der Rechnung.

## Lizenz

GPL v3 oder später, siehe [LICENSE](../../LICENSE).
