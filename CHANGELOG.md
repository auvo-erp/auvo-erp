# Änderungen – AuVo ERP

Neueste Version oben. Versionen 0.x: neue Funktion = Minor, Fehlerbehebung = Patch. Seit 0.41
haben Kern und Module eine gemeinsame Version. Bis 0.40 betreffen die Einträge nur den Kern; die
Geschichte der Module bis dahin steht in `modules/<modul>/CHANGELOG.md`.

## 0.103.0 – Beispieldaten

- AuVo ERP lässt sich mit Beispieldaten ausprobieren: `compose.demo.yaml` startet eine erfundene Tischlerei mit Kunden,
  Artikeln, Lager, Angeboten, Aufträgen, Rechnungen, Eingangsrechnungen und Kontoauszug, mit Daten passend zum heutigen
  Tag. Anleitung: `docs/docker.md`.
- Die Beispieldaten liegen immer in einer eigenen Datenbank, nie neben echten Daten. Jede Seite trägt den Hinweis
  „Beispieldaten“, den Zugang zeigt die Anmeldeseite.
- Mails werden damit nicht versendet, Zwei-Faktor ist keine Pflicht. Die Container haben keinen Weg ins Internet, also auch
  nicht zu Bank, Shop oder Versand.

## 0.102.1 – Docker: Sicherungen

- Docker: Eine Sicherung gilt nicht mehr als unvollständig, wenn währenddessen zum ersten Mal Daten einer Art entstehen,
  z. B. bei der ersten Anmeldung. Beim Zurückspielen wird auch die nächtliche Pflege angehalten (`docs/docker.md`).

Das erste veröffentlichte Docker-Image ist 0.102.1, für 0.102.0 gibt es keines.

## 0.102.0 – Docker

- AuVo ERP gibt es jetzt als Docker-Image, für PCs und ARM-Rechner. `compose.yaml` startet alles Nötige: Datenbank, App,
  Hintergrunddienst und Prüfdienst für E-Rechnungen, auf Wunsch auch das Kundenportal. Anleitung: `docs/docker.md`.
- Passwörter und Schlüssel erzeugt der erste Start selbst. Die üblichen Module sind von Anfang an eingeschaltet.
- Gesichert wird jede Nacht und vor jedem Update, mit Probe-Wiederherstellung. Ein älteres Image startet nicht mit einer
  neueren Datenbank.
- Betrieb ohne Docker: Der Hinweis „Datenbank auvo_erp_pruefung existiert nicht“ erscheint beim Update nicht mehr.
- Rechnungen: Fehlt für eine XRechnung der Ansprechpartner, nennt die Meldung jetzt die richtige Stelle in den
  Einstellungen.

Der bisherige Betrieb mit `install.sh` und `auvo-erp-update` bleibt unverändert.

## 0.101.0 – Releases

- Jede neue Version erscheint jetzt als Release auf GitHub, mit den Änderungen aus dieser Datei.
- `sudo auvo-erp-update` nimmt das neueste Release statt des letzten Stands von `main` und geht ohne Angabe nie auf eine
  ältere Version zurück. Den Stand von `main` gibt es weiter mit `sudo auvo-erp-update main`.

### Update

Das neue Verhalten gilt ab dem nächsten Update, dieses nimmt noch den Stand von `main`.

## 0.100.1 – Datum in deutscher Zeit

- AuVo rechnet jetzt durchgehend in deutscher Zeit, auch wenn Server oder Datenbank auf UTC stehen. Bisher konnte dort kurz
  nach Mitternacht das Datum vom Vortag erscheinen, z. B. als Rechnungsdatum.
- Shop: Das Auftragsdatum einer Bestellung ist das Datum in deutscher Zeit. Bestellungen kurz nach Mitternacht bekamen bei
  Shopware und Shopify bisher das vom Vortag.

## 0.100.0 – Teilrechnungen

Für Betriebe, die einen Auftrag über längere Zeit in Teilen liefern und jede Lieferung berechnen.

### Module

- Rechnungen: **Teilrechnungen zu einem Auftrag**, einzuschalten unter Einstellungen → Module → Rechnungen. AuVo schlägt
  je Position vor, was geliefert und noch nicht berechnet ist; die Mengen lassen sich ändern, höchstens bis zur
  bestellten. Leistungsdatum und Einleitung nennen die abgerechneten Lieferscheine.
- Berechnen vor der Lieferung geht mit Hinweis, z. B. für Dienstleistungen ohne Lieferschein.
- Ein Storno gibt die Mengen wieder frei, eine Rechnungskorrektur nicht.
- Aufträge: berechnete Menge je Position, Kennzeichen **„Teilweise abgerechnet“**. Berechnete Positionen lassen sich nicht
  löschen oder unter die berechnete Menge kürzen. „Nicht abgerechnet“ zählt nur noch den Rest.
- Entfällt der Rest eines Auftrags, ist er abgerechnet, sobald das Gelieferte berechnet ist.

Ausgeschaltet bleibt es bei einer Rechnung je Auftrag. Aufträge mit Abschlägen werden weiter mit der Schlussrechnung
abgerechnet, nicht in Teilrechnungen.

### Update

Migrationen `o010_berechnet` und `r012_teilrechnungen`.

## 0.99.0 – Kontoauszüge jeder Bank als CSV oder Excel

Für Betriebe, deren Bank weder CAMT noch FinTS anbietet, und für Kreditkarten.

### Kern

- Für Module: Tabellen lesen, deren Überschriften nicht in der ersten Zeile stehen (`read_rows`).

### Module

- Bank: **Umsatzlisten beliebiger Banken einlesen** (CSV, Excel). AuVo schlägt vor, was in welcher Spalte
  steht, zeigt vor dem Einlesen Anzahl, Zeitraum, Summen und Beispiele und merkt sich die Zuordnung je Konto.
  Steht der Kontostand in der Datei, werden die Beträge dagegen geprüft; vertauschte Vorzeichen fallen so auf.
- Zeilen, die sich nicht lesen lassen, werden mit Zeilennummer genannt und müssen bestätigt werden.
- **Vielleicht doppelt:** Gleicht eine Buchung an Tag und Betrag einer schon eingelesenen, übernimmt AuVo sie nicht,
  sondern zeigt sie zum Anhaken. Das gilt für Konten mit Umsatzliste, dort auch beim Wechsel zu CAMT oder FinTS.
- **Kreditkarten ohne IBAN** lassen sich als Konto anlegen. Für den monatlichen Ausgleich schlägt die Bankbuchung
  die Gegenbuchung mit demselben Betrag als Umbuchung vor; ausgewählt wird sie von Hand.

### Update

Migration `b008_tabellen`. CAMT, FinTS, PayPal und C24 funktionieren wie bisher. Nicht gelesen werden MT940 und
PDF-Auszüge; Buchungen in fremder Währung werden übersprungen.

## 0.98.0 – Zusammenfassende Meldung, Prüfung der USt-IdNr., Nachweise

Für Betriebe mit Umsatzsteuer, die an Unternehmen in der EU oder ins Drittland verkaufen.

### Kern

- Kunden aus anderen EU-Ländern: **USt-IdNr. beim Bundeszentralamt für Steuern prüfen**, nur auf Knopfdruck in
  der Karte „Steuer und Rechnung“. Übertragen werden die eigene und die fremde USt-IdNr., Name und
  Rechnungsadresse; ein Dialog sagt das vorher. Das Ergebnis bleibt mit Datum gespeichert und steht in der
  Datenschutz-Auskunft.
- Belege nach dem Fall „Unternehmen in der EU“ weisen auf eine fehlende oder erfolglose Prüfung hin.

### Module

- Buchhaltung: **Zusammenfassende Meldung** auf der Seite „Voranmeldung“, sobald es Umsätze mit Unternehmen in
  der EU gibt: Werte je USt-IdNr. zum Übertragen, Belege je Zeile, Frist, Abgabe festhalten, Hinweis auf
  Berichtigungen. Vierteljährlich, bei Lieferungen über 50.000 € im Vierteljahr monatlich. Kleinunternehmer
  geben keine ab. Fällige Meldungen stehen auch im Dashboard-Widget.
- Rechnungen: **Gelangens- und Ausfuhrnachweise** an der festgeschriebenen Rechnung ablegen. Fehlt einer, zeigen
  das die Rechnung und der neue Filter „Nachweis fehlt“ in der Liste.
- Rechnungen halten beim Festschreiben die USt-IdNr. des Kunden fest (EU und § 13b).

### Update

Migrationen `0037_ustid_pruefung`, `r011_nachweise` und `b006_zusammenfassende_meldung`. Der Server braucht für die
Prüfung ausgehend HTTPS zu `api.evatr.vies.bzst.de`. AuVo übermittelt keine Meldungen an ELSTER oder das BZSt.

## 0.97.0 – Eingangsrechnungen aus dem Ausland und nach § 13b

Auf Rechnungen aus dem Ausland oder mit „Reverse Charge“ steht keine Umsatzsteuer. Meist schuldet sie der
Betrieb dann selbst, auch als Kleinunternehmer. AuVo rechnet sie jetzt aus.

### Module

- Eingangsrechnungen: Bei Positionen mit 0 % gibt man an, worum es geht: Leistung oder Ware aus der EU,
  Leistung aus dem Drittland, § 13b UStG im Inland, Einfuhrumsatzsteuer oder keine Steuer geschuldet. Dazu
  gehört der deutsche Steuersatz (19 % oder 7 %). Rechnungsbetrag und Zahlung ändern sich nicht.
- AuVo schlägt den Fall vor: wie beim letzten Beleg des Lieferanten, sonst nach seinem Land. Beim Import
  zählt die Steuerkategorie der E-Rechnung oder der Text („Reverse Charge“, „Steuerschuldnerschaft des
  Leistungsempfängers“, „innergemeinschaftliche Lieferung“).
- Die Angabe lässt sich auch an gebuchten Belegen ändern, jede Änderung steht im Verlauf.
- Import: USt-IdNrn. mit Buchstaben (Österreich, Niederlande, Irland, Frankreich, Spanien) werden in
  PDF-Rechnungen vollständig erkannt.
- Buchhaltung: Die Voranmeldung füllt die Kennzahlen 46, 84, 89 und 93 mit der Steuer und die Vorsteuer in
  61, 62 und 67. Kleinunternehmer schulden die Steuer ohne Vorsteuerabzug; das betroffene Quartal steht
  dann als offen in der Übersicht.
- Neue Prüfungen: Zeilen, die aus Belegen und von Hand gefüllt sind, und ausländische Umsatzsteuer. Diese
  zählte bisher fälschlich als Vorsteuer.
- EÜR: Gezahlte Einfuhrumsatzsteuer steht bei der gezahlten Vorsteuer, bei Kleinunternehmern auf dem Konto
  der Position.

### Update

Migration `e014_steuerschuld`. Wer solche Rechnungen bisher von Hand in die Voranmeldung eingetragen hat:
**Eintrag löschen, bevor am Beleg etwas angegeben wird**, sonst zählt die Rechnung doppelt.

## 0.96.0 – Rechnungen ohne Umsatzsteuer: EU, Drittland, § 13b

Für Betriebe mit Umsatzsteuer, die an Kunden im Ausland oder nach § 13b UStG verkaufen. Für
Kleinunternehmer ändert sich nichts.

### Kern

- Belege kennen einen **Grund ohne Umsatzsteuer**: Unternehmen in der EU, Drittland, Kunde schuldet die
  Steuer (§ 13b UStG) oder steuerfrei aus anderem Grund. Die Artikelpreise bleiben, der Kunde zahlt den
  Nettopreis.
- Kunden: neues Häkchen „schuldet die Umsatzsteuer selbst (§ 13b UStG)“, neue Belege übernehmen es.
- Standardvorlagen: Bei Kunden im Ausland steht das Land in der Anschrift.

### Module

- Angebote, Aufträge, Rechnungen: neue Karte **Umsatzsteuer** über den Positionen. AuVo schlägt den Fall
  nach Land und USt-IdNr. des Kunden vor, umgestellt wird von Hand. Bei EU und Drittland gibt man je
  Position an, ob sie Ware oder Leistung ist (bei Artikeln vorbelegt).
- Pflichttext und beide USt-IdNrn. stehen automatisch auf dem Beleg. Angebot, Auftrag, Abschlag,
  Schlussrechnung und Storno übernehmen den Fall.
- Rechnungen: Fehlt eine Pflichtangabe, z. B. die USt-IdNr. des Kunden in der EU, lässt sich die Rechnung
  nicht festschreiben. Dasselbe gilt für Positionen mit 0 % an Kunden im Ausland ohne gewählten Grund.
- E-Rechnung: Steuerkategorie nach dem gewählten Fall, auch § 13b im Inland. Leistungen ins Drittland und
  Waren brauchen getrennte Rechnungen.
- Buchhaltung: Die Voranmeldung füllt die Kennzahlen 21, 41, 43, 45, 48 und 60. Umsätze mit Unternehmen
  in der EU zählen dabei unabhängig von der Zahlung. Die EÜR nutzt je Fall ein eigenes Erlöskonto,
  neu ist 8336.

### Update

Migrationen `0036_steuerschuld_kunde`, `g005_steuerfall`, `o009_steuerfall` und `r010_steuerfall`.
**Eigene Belegvorlagen** müssen den Platzhalter `{mycompany_vat_note}` enthalten, sonst fehlt der
Pflichttext; die Standardvorlagen enthalten ihn.

Noch nicht enthalten: Rechnungen von Lieferanten aus dem Ausland, Zusammenfassende Meldung, Verkauf an
Privatkunden in der EU mit deren Steuersatz (OSS), Dreiecksgeschäfte.

## 0.95.0 – Sammelüberweisung über FinTS

Mehrere Lieferanten mit einer Freigabe bezahlen.

### Module

- Eingangsrechnungen: Unter Finanzen → Überweisungen lassen sich Belege mehrerer Lieferanten als
  **Sammelauftrag** direkt an die Bank senden („Über FinTS senden“). Je Lieferant bleibt es eine
  Überweisung, freigegeben wird einmal. Die SEPA-Datei gibt es weiterhin.
- Bank: Die Bank prüft Name und IBAN **jedes Empfängers**. Ähnliche oder nicht prüfbare Namen bestätigt
  man einmal für alle. Passt ein Name nicht, geht der ganze Auftrag nicht hinaus; er lässt sich ohne
  diesen Lieferanten neu senden.
- Bank: Bricht die Verbindung ab oder nimmt die Bank nur einen Teil an, sind die Überweisungen gesperrt,
  bis sie zusammen oder einzeln geklärt sind.
- Bank: neue Einstellung „Höchstbetrag je Sammelauftrag“ (3.000 €, 0 schaltet ab). Der Höchstbetrag je
  Überweisung gilt weiter.
- Eingangsrechnungen: Die Tabellen unter „Überweisungen“ passen jetzt auf das Handy.

### Update

Migrationen `b007_sammelauftrag` und `e013_sammelauftrag`. Nichts weiter zu tun.

## 0.94.0 – Umsatzsteuer-Voranmeldung

Für Betriebe mit Umsatzsteuer: AuVo rechnet die Werte der Voranmeldung aus den Belegen, zum Übertragen
in Mein ELSTER. AuVo sendet nichts an das Finanzamt.

### Module

- Buchhaltung: neue Seite **Voranmeldung** unter Finanzen.
  - Je Betrieb festlegen: Ist- oder Soll-Versteuerung, monatlich, vierteljährlich oder befreit,
    Dauerfristverlängerung und Sondervorauszahlung (mit Vorschlag aus dem Vorjahr).
  - Alle Zeiträume eines Jahres mit Frist, Betrag und Stand. Fristen berücksichtigen Wochenenden und
    bundesweite Feiertage.
  - Die Kennzahlen stehen in der Reihenfolge des Vordrucks 2027 zum Kopieren, jede Zeile lässt sich bis
    zum Beleg öffnen. Entnahmen, Leistungen aus dem Ausland und anderes trägt man von Hand ein.
  - Prüfungen melden, was fehlt: Umsätze ohne Umsatzsteuer, offene Bankbuchungen, Entwürfe und
    Rechnungen aus dem Ausland, für die der Betrieb die Steuer schuldet (§ 13b UStG, gilt auch für
    Kleinunternehmer).
  - Abgegebene Voranmeldungen werden mit PDF festgehalten. Ändert sich danach etwas, zeigt AuVo die
    Abweichung für die berichtigte Voranmeldung.
  - Neue Rechte „Voranmeldung ansehen“ und „Voranmeldung bearbeiten“, Dashboard-Widget und ein Punkt
    im Jahresabschluss.
- Rechnungen, Eingangsrechnungen: Schnittstelle `vat_events` für Umsätze und Vorsteuer nach Zeitpunkt.

## 0.93.0 – Varianten importieren

### Module

- Artikel: Der Import aus CSV und Excel legt auch **Varianten** an. Die Spalte „Grundartikel“ nennt
  dessen Nummer, dazu kommt je Merkmal eine Spalte, z. B. Größe und Farbe.
  - Fehlende Merkmale und Ausprägungen werden angelegt, vorhandene ohne Rücksicht auf Groß- und
    Kleinschreibung wiederverwendet.
  - Fehlt der Grundartikel in der Datei und in AuVo, entsteht er aus der ersten Variante, wenn sie eine
    Bezeichnung hat. Der Probelauf zeigt das an.
  - Ohne eigene Nummer bekommt die Variante eine aus Grundnummer und Kürzeln (z. B. `10001-ROT-XL`).
  - Ohne eigenen Preis oder mit gleichem Preis folgt die Variante dem Grundartikel, sonst gilt ihr
    Preis als von Hand gesetzt.
  - Vorhandene Varianten lassen sich über ihre Nummer aktualisieren, z. B. mit einer Preisliste.

### Kern

- Import: Eine Angabe kann mehrere Spalten aufnehmen (`ImportColumn(repeat=True)`).

## 0.92.0 – Import aus CSV und Excel

Vorhandene Kunden, Lieferanten und Artikel lassen sich aus einer Tabelle übernehmen, ohne Terminal
und ohne Dolibarr.

### Kern

- **Einstellungen → Import:** Datei wählen (CSV oder Excel .xlsx), Spalten zuordnen, Probelauf, übernehmen.
  - Gängige Überschriften werden erkannt, eigene Felder sind wählbar. Die Zuordnung wird je Betrieb
    für die nächste Datei gemerkt. Eine leere Mustertabelle gibt es zum Herunterladen.
  - Der Probelauf ändert nichts und zeigt je Zeile neu, geändert, unverändert, übersprungen oder
    abgelehnt mit Grund. Der Bericht lässt sich als CSV speichern. Fehlerhafte Zeilen bleiben draußen.
  - Vorhandene Einträge werden an der Nummer erkannt und übersprungen, auf Wunsch aktualisiert. Dabei
    zählen nur gefüllte Spalten, nichts wird geleert.
  - Kunden und Lieferanten: mit Rechnungs- und Lieferanschrift, Bankverbindung und Ansprechpartnern
    (mehrere Zeilen mit derselben Nummer). Ohne Nummer gilt gleiche E-Mail oder gleicher Name mit
    gleicher PLZ als mögliche Dublette; sie wird übersprungen und lässt sich einzeln freigeben.
  - Der Nummernkreis läuft hinter der höchsten übernommenen Nummer weiter.
  - Neues Recht „Daten importieren“, zusätzlich nötig ist das Schreibrecht für Kunden bzw. Artikel.
    Administratoren haben es. Jede Übernahme steht im Protokoll.
  - Die Datei wird nicht gespeichert. Grenzen: 10 MB und 5.000 Zeilen. Ein ganzer Import lässt sich
    nicht zurücknehmen, deshalb vorher an eine Sicherung denken.
- Module können eigene Importarten anmelden (`ctx.add_import`, siehe `docs/module.md`).

### Module

- Artikel: Import von Waren und Leistungen mit Preisen (netto oder brutto), Gruppe, Hersteller, EAN und
  Lieferant. Varianten sind noch nicht dabei.

## 0.91.0 – Für jede Branche

Begriffe, Startwerte und Beispiele sind nicht mehr auf Druck und Textil zugeschnitten. Gespeicherte
Daten ändern sich nicht.

### Kern

- Datenschutz: Vorschlag für Ablageorte neutral („Kundendateien, Fotos“), neutrale Beispiele in
  Eingabefeldern und Mailvorlagen.

### Module

- Aufträge: Die Druckfreigabe heißt jetzt „Freigabe“, die Bezeichnung ist unter System → Module →
  Aufträge einstellbar. **Wer schon Aufträge hat, behält „Druckfreigabe“.** Dateien der Art
  „Druckdaten“ heißen „Vorlage“.
- Märkte: Zwei Felder des Bestellzettels sind einstellbar, neu „Artikel, Ausführung“ und „Wünsche“.
  **Wer schon Märkte hat, behält die bisherigen Felder.**
- Kundenportal: Der Abschnitt „Druckfreigaben“ heißt „Freigaben“.
- Zeiten: neutrale Tätigkeiten für neue Betriebe, vorhandene bleiben.

## 0.90.0 – Labels über Sendcloud

### Module

- Aufträge: Mit einem Konto bei Sendcloud lassen sich **Labels direkt am Auftrag kaufen** (DHL, DPD,
  GLS und was dort freigeschaltet ist, auch mit eigenen Verträgen). Ohne Konto bleibt alles wie bisher.
  - Verkauf → Versand → Sendcloud: Konto verbinden und Versandarten übernehmen. Die Schlüssel werden
    verschlüsselt gespeichert.
  - Am Auftrag Empfänger und Gewicht prüfen, Preis abfragen, bestätigen. Label, Sendungsnummer und
    Porto stehen danach an der Sendung. Erst die Bestätigung kostet Geld.
  - Label stornieren, solange das Paket nicht abgegeben ist und der Paketdienst es zulässt.
  - Bleibt die Antwort auf einen Kauf aus, wird nie von selbst noch einmal gekauft. „Bei Sendcloud
    nachsehen“ klärt, ob es das Label gibt.
  - Vor dem ersten echten Paket einen Vertrag zur Auftragsverarbeitung mit Sendcloud schließen und
    Sendcloud in der Datenschutzerklärung nennen.

## 0.89.1 – Übernommene Rechnungen als Kleinunternehmer

### Module

- Buchhaltung: Aus Dolibarr übernommene Rechnungen **ohne Umsatzsteuer** standen in der EÜR auf dem
  Erlöskonto 8400 (Zeile 15). Liegt ihr Rechnungsjahr in „Kleinunternehmer in den Jahren“, zählen
  sie jetzt auf 8195 und in Zeile 12. Das gilt auch für schon übernommene Rechnungen, ein neuer
  Import ist nicht nötig. Der Gewinn ändert sich nicht. Bereits abgeschlossene Jahre bitte prüfen.

## 0.89.0 – Versand am Auftrag

### Module

- Aufträge: Neue Karte **„Versand“** im Tab „Belege“, sobald es einen Lieferschein gibt. Je Paket
  Versandart, Datum, Sendungsnummer, Gewicht, Porto, Notiz und das gekaufte Label als PDF. Die
  Lieferanschrift lässt sich zeilenweise kopieren.
  - **Versandmail** auf Knopfdruck: vorbereiteter Text mit Sendungsnummer und Link, für alle Pakete
    des Lieferscheins, auf Wunsch mit Lieferschein als PDF. Von selbst wird nichts gesendet.
  - Verkauf → Versand: alle Sendungen mit Suche, Pakete und Porto je Monat. Das Porto dient nur der
    Übersicht und wird nicht gebucht.
  - Versandarten zum Anpassen, vorbelegt mit den Onlinepreisen von Deutsche Post und DHL ab
    Januar 2027; weitere Paketdienste lassen sich ergänzen.
  - Aufträge lassen sich auch über die Sendungsnummer finden.
  - An Paketdienste übermittelt AuVo nichts; das Label wird dort selbst gekauft.
- Kundenportal: Am Auftrag stehen Versanddatum, Paketdienst und Link zur Sendungsverfolgung.

## 0.88.0 – Überweisen über FinTS

### Module

- Bank und Eingangsrechnungen: Vorbereitete Überweisungen lassen sich **direkt an die Bank senden**,
  unter Finanzen → Überweisungen oder am Beleg. Freigegeben wird wie gewohnt in der Banking-App oder
  mit einer TAN; die PIN wird jedes Mal eingegeben und nicht gespeichert.
  - Die Bank prüft vorher, ob Name und IBAN zusammenpassen. Passt der Name nicht, wird nicht
    überwiesen. Bei einem ähnlichen Namen zeigt AuVo den Namen laut Bank und fragt nach.
  - Nichts wird von selbst zweimal gesendet. Bricht die Verbindung nach dem Senden ab, gilt die
    Überweisung als **unklar** und bleibt gesperrt, bis Sie im Konto nachgesehen und das Ergebnis
    eingetragen haben.
  - Bezahlt ist der Beleg weiterhin erst mit dem Kontoauszug oder einer erfassten Zahlung.
  - Neues Recht „Überweisen über FinTS“ (mit Zwei-Faktor), Höchstbetrag je Überweisung 1.000 €,
    änderbar unter System → Module → Bank (0 schaltet das Überweisen ab)
  - Braucht einen eingerichteten FinTS-Zugang am Konto. GiroCode und SEPA-Datei bleiben.
- Eingangsrechnungen: Der Knopf „QR-Code erzeugen“ heißt jetzt „Überweisung vorbereiten“.

## 0.87.0 – Kundenportal: Übersicht mit Anmeldung

### Module

- Kundenportal: Freigeschaltete Kunden melden sich mit ihrer E-Mail-Adresse und einem **Code aus der
  Mail** an, ohne Passwort. Sie sehen Druckfreigaben, Angebote, Aufträge mit Lieferstand und
  Rechnungen, die Belege als PDF.
  - Was auf eine Antwort wartet, steht oben und lässt sich dort freigeben oder annehmen.
  - Entwürfe und noch nicht gesendete Angebote sieht der Kunde nicht.
  - Freischalten in der Kundenakte, Tab „Belege“, je Ansprechpartner oder für die allgemeine Adresse;
    auf Wunsch mit Einladung per Mail. Ohne Freischaltung ändert sich nichts.
  - Verkauf → Kundenportal zeigt alle Zugänge und die letzte Anmeldung.
- Links aus Mails öffnen weiterhin nur den einen Vorgang, ohne Anmeldung.

## 0.86.0 – Angebote online annehmen

### Kern

- Positionseditor: Häkchen „Individuell angefertigt“, bisher nur in Angeboten (`customMade`)
- Für Module: `core_api.portal_tenants`

### Module

- Angebote: Beim Senden kommt auf Wunsch ein **Link ins Kundenportal** mit.
  - Der Kunde nimmt an oder lehnt ab, mit Name und Bemerkung. Er bekommt eine Bestätigung per Mail,
    wer gesendet hat, eine Nachricht. Den Auftrag legen Sie weiterhin selbst an.
  - Ersetzte und abgelaufene Angebote lassen sich nur noch ansehen.
  - Neuer Tab **Online** am Angebot: gesendet, geöffnet, Antwort, Link sperren
- Angebote an **Privatkunden**: Übersicht mit Gesamtpreis und Knopf „Zahlungspflichtig bestellen“,
  danach Bestätigung mit Angebot und Rechtstexten als Anhang
  - Ausgeschaltet, bis unter Verkauf → Kundenportal AGB, Widerrufsbelehrung und die Mitteilung zur
    Gewährleistung hinterlegt sind und die Freischaltung in den Einstellungen gesetzt ist. Das ERP
    liefert keine Rechtstexte; bitte Texte und Ablauf vorher prüfen lassen.
  - Je Position „Individuell angefertigt“: Der Kunde liest vor der Bestellung, dass er diese Position
    nicht widerrufen kann.
- Kundenportal: Funktion **Vertrag widerrufen**, auch ohne Link erreichbar. Der Kunde bekommt sofort
  eine Eingangsbestätigung. Widerrufe stehen unter Verkauf → Kundenportal und in den Offenen Enden,
  bis sie bearbeitet sind.
- Neue Rechte `portal.read` und `portal.write`

## 0.85.0 – Kundenportal und Druckfreigabe

### Kern

- Kundenportal als eigener Dienst unter eigener Adresse, freiwillig. Nach dem Update einmal
  `install.sh --portal-domain` ausführen, siehe `docs/betrieb.md`. Ohne das ändert sich nichts.
- Für Module: `ctx.add_portal_router`, `core_api.portal_session`, `core_api.Throttle`

### Module

- Neues Modul **Kundenportal**: Kunden öffnen über einen Link aus der Mail genau einen Vorgang, ohne
  Konto. Links laufen ab und lassen sich zurückziehen.
- Aufträge: **Druckfreigabe** im Tab „Dateien“
  - PDF, PNG und JPEG zur Freigabe senden; der Kunde gibt frei oder beschreibt die Änderung.
  - Wer gesendet hat, bekommt die Antwort per Mail.
  - Jede Vorlage ist eine Fassung. Eine neue ersetzt die alte, deren Link zeigt dann „überholt“.
  - Antworten per Telefon oder Mail von Hand eintragen, auch ohne Kundenportal
  - Freigegebene Dateien lassen sich nicht löschen, solange es den Auftrag gibt.
  - „In Arbeit“ warnt bei offener Freigabe, sperrt aber nicht.
  - Offene Enden: „Kunde wünscht eine Änderung“ und „seit über 3 Tagen ohne Antwort“

## 0.84.0 – Teillieferungen

### Module

- Aufträge: Lieferscheine über Teilmengen
  - Karte **Lieferung** im Tab „Belege“: je Position bestellt, geliefert und was jetzt mitgeht
  - Jeder Lieferschein hat eine eigene Nummer, z. B. `AT202600012-1`, und nennt, was noch folgt.
  - Einzelne Lieferscheine stornieren; Nummer und PDF bleiben.
  - Gelieferte Positionen lassen sich nicht löschen und nicht unter die gelieferte Menge kürzen.
  - „Erledigt“ fragt bei offenem Rest, ob er auch geliefert ist oder entfällt.
  - Offene Enden: neue Liste „Teilweise geliefert, Rest offen“
- Lager: Ein Lieferschein bucht nur seine Mengen ab, der Rest bleibt reserviert. Bisher ging mit dem
  ersten Lieferschein der ganze Auftrag vom Bestand ab.
- Aufträge, die schon einen Lieferschein haben, behalten die bisherige Regel. Ihr Bestand ändert sich
  durch das Update nicht.
- Eigene Vorlagen für den Lieferschein: `{object_ref}` ist jetzt die Nummer des Lieferscheins, die
  Auftragsnummer steht in `{object_order_ref}`, das Lieferdatum in `{object_date_delivery}`.

## 0.83.0 – Dateien am Auftrag

### Module

- Aufträge: neuer Tab **Dateien**, auch bei Entwürfen und erledigten Aufträgen
  - Druckdaten, Freigaben, Fotos und Sonstiges hochladen, je Datei bis 25 MB; am Handy direkt mit
    der Kamera
  - Bemerkung je Datei, Vorschau für PDF, PNG und JPEG
  - Feld für den Ordner auf dem Netzlaufwerk, für große Originale
  - Dateien stehen in der Datenschutz-Auskunft und werden mit dem Auftrag gelöscht.
- Posteingang: Anhänge einer Mail lassen sich an einen Auftrag des Kunden hängen.

## 0.82.0 – Märkte: Varianten

### Module

- Märkte: Varianten eines Artikels werden in PayPal POS **ein Produkt**, dort ausgewählt über Merkmale
  wie Größe und Farbe. Es enthält nur die Varianten, die im Sortiment des Markts stehen. Bei mehr als
  3 Merkmalen oder 99 Varianten bleibt es bei einzelnen Produkten.
- Märkte: Mengen aller Varianten eines Artikels auf einmal eintragen; das Sortiment zeigt sie unter
  ihrem Artikel, sortiert nach Ausprägung.
- Schon einzeln übertragene Varianten stehen in der App danach doppelt. Das ERP nennt sie unter
  **Vorbereitung**, bitte dort von Hand löschen. Frühere Verkäufe bleiben zugeordnet.

## 0.81.0 – Märkte, Teil 3

### Module

- Märkte: neuer Tab **Abschluss**
  - Kassenabgleich je Tag mit Wechselgeld, Einlagen, Entnahmen und gezähltem Geld; Kassenbericht als
    PDF
  - Verkaufte Artikel per Knopf vom Lager abbuchen, auch zurücknehmen
  - Ergebnis des Markts: Umsatz, Wareneinsatz, Gebühren, Standgebühr, Gewinn
- Märkte: Anzahlungen einer offenen Rechnung zuordnen (z. B. Abschlagsrechnung); sie ist damit
  bezahlt und der Betrag zählt nicht noch einmal am Markt.
- Märkte: Gebühren der Kartenzahlungen werden mit den Verkäufen geholt (Recht `READ:FINANCE`).
- Buchhaltung: Die EÜR enthält Umsatz und Gebühren der Märkte und meldet, wenn dort etwas fehlt.
  Auszahlungen von PayPal und eingezahltes Bargeld in der Bank auf 1360 „Geldtransit“ buchen.
- Rechnungen: Abschlagsrechnungen aus einem Auftrag blieben für Kleinunternehmer ohne Position und
  ließen sich nicht festschreiben. Behoben.

## 0.80.0 – Märkte, Teil 2

### Module

- Märkte: neuer Tab **Vorbereitung**
  - Sortiment mit Mengen, eigenen Marktpreisen und Haken „gepackt“; von einem früheren Markt
    übernehmen
  - Artikel und Preise per Knopf in PayPal POS übertragen, dazu „Sonstiges“ und „Anzahlung“ mit
    freiem Betrag. Der API-Schlüssel braucht dafür das Recht `WRITE:PRODUCT`.
  - Packliste, Preisschilder, Bestellzettel und Notbelege als PDF
- Märkte: Verkäufe übertragener Produkte sind auch ohne Artikelnummer zugeordnet.

## 0.79.0 – Märkte, Teil 1

### Module

- Neues Modul **Märkte** für den Verkauf am Marktstand. Kassiert wird in der App PayPal POS (früher
  Zettle/iZettle), bar und mit Karte; das ERP holt die Verkäufe über die API. Es ist selbst keine
  Kasse.
  - Verbindung zu PayPal POS mit eigenem API-Schlüssel (verschlüsselt gespeichert), mit Prüfung der
    Rechte
  - Märkte mit Tagen, Ort und Standgebühr; Verkäufe und spätere Erstattungen per Knopf holen,
    ohne Doppelte
  - Umsatz je Tag, getrennt nach bar und Karte
  - Verkaufte Produkte über Artikelnummer oder EAN zugeordnet, der Rest von Hand
- Nach dem Update unter System → Module einschalten.

## 0.78.3 – Dolibarr-Import

### Module

- Dolibarr-Import: Die Seite scheitert nicht mehr mit Fehler 500, wenn der Dienst den Ordner mit den
  Original-PDFs nicht lesen darf (im Betrieb z. B. unter `/home`), sondern nennt die Ursache. Ebenso
  bei ungültiger Adresse oder Einstellung.

## 0.78.2 – Sicherheit, Teil 2

### Kern

- Anmeldung: Fremde Fehlversuche sperren dich nicht mehr auf Geräten aus, auf denen du dich schon
  angemeldet hast. Dort gilt eine eigene Grenze (5 Versuche in 15 Minuten).
- Große Anfragen werden abgelehnt, bevor sie im Speicher landen; nginx begrenzt die Zahl der Anfragen
  an die Anmeldung.
- Website eines Kunden: nur noch http und https; ohne Angabe wird https:// ergänzt.
- Für Module: `core_api.csv_text` für Texte in CSV-Dateien, `core_api.web_address`.

### Module

- CSV von Bestellungen, Zählliste und EÜR: Texte werden beim Öffnen nicht als Formel ausgeführt.

## 0.78.1 – Sicherheit

Ergebnis einer Sicherheitsprüfung der ganzen Anwendung. Bitte zeitnah einspielen.

### Kern

- Zwei-Faktor: Falsche Codes zählen jetzt je Konto über alle Anmeldungen, mit wachsender Sperre (1 bis
  60 Minuten) und Warnmail.
- Mailkonto: Ein geänderter Server, Port oder eine andere Verschlüsselung verlangt das Passwort neu.
- Offene Passwort- und Einladungslinks verfallen bei neuem Passwort und bei neuer E-Mail-Adresse.
- Sicherheitshinweis per Mail auch beim Passwort über einen Link und, an die bisherige Adresse, bei
  geänderter E-Mail-Adresse.
- „Mein Konto“: höchstens 5 falsche Passwörter in 15 Minuten.
- Betrieb: API und Worker sind auf je 2 GB Arbeitsspeicher begrenzt.
- Für Module: Geheimnisse in Einstellungen nennen mit `sent_to`, an welche Adresse sie gehen.

### Module

- Eingangsrechnungen: PDFs werden in einem eigenen Prozess mit Zeit- und Speichergrenze gelesen. Zu
  aufwendige Dateien erscheinen im Import als nicht erkannt.
- Posteingang, Shop und Rechnungspostfach: Eine geänderte Server- oder Shop-Adresse verlangt das
  Passwort bzw. den Schlüssel neu.

## 0.78.0 – Offene Enden erweitert

### Kern

- Widget „Offene Enden“: Mit „Passt so“ lässt sich ein Eintrag ausblenden, auf Wunsch mit Grund. Er
  fehlt dann für alle Benutzer im Widget und in den Hinweisen am Beleg und lässt sich unter
  „Ausgeblendete“ zurückholen. Braucht das Schreibrecht der Belegart, steht im Änderungsprotokoll.
- Für Module: `scope.filter` und `scope.skip` für Regeln, `ctx.add_open_end(write=…)`,
  `core_api.STALE_DAYS`. Eigene Regeln müssen `scope.skip` beachten, sonst bleibt „Passt so“ dort
  wirkungslos.

### Module

- Neu in „Offene Enden“: Angebote, die seit über einer Woche abgelaufen und nicht entschieden sind,
  Entwürfe von Angeboten, Aufträgen, Bestellungen und Eingangsrechnungen, die seit über einer Woche
  liegen, und ungeklärte Dateien im Rechnungsimport.

## 0.77.0 – Rechnung aus der Mail

### Kern

- Für Module: `core_api.file_infos` (Angaben zu Dateien samt Prüfsumme, ohne sie zu lesen).

### Module

- Eingangsrechnungen und Posteingang: An einer empfangenen Mail mit PDF oder XML lässt sich jeder
  Anhang mit einem Klick als Eingangsrechnung übernehmen (Entwurf). Die Karte zeigt Lieferant,
  Nummer, Betrag und später den Stand des Belegs. XRechnung und PDF derselben Mail werden ein Beleg,
  dieselbe Datei wird nie doppelt übernommen.
- Die Mail bleibt liegen, gilt als gelesen und gehört danach zum erkannten Lieferanten. Im
  Rechnungsimport führt der Betreff zurück zur Mail.
- Für Module: `auvo_erp_posteingang.public.get_mail`, `mark_done`.

## 0.76.0 – Schriftverkehr

### Kern

- Kundenakte: Der Tab „Schriftverkehr“ (bisher „Korrespondenz“) zeigt Briefe, Mails aus dem ERP und
  Mails aus dem eigenen Postfach in einer Liste, eingehend und ausgehend, mit Suche in Betreff und
  Text. Dieselbe Mail aus zwei Quellen erscheint einmal.
- Für Module: `ctx.add_correspondence`, `ctx.add_party_documents`, `core_api.flow_docs`,
  `party_documents`, `party_locked`, `sent_mails`, `blocked_attachment`.

### Module

- Posteingang: Eine Maske für neue Mails, Antworten, Weiterleitungen und Entwürfe, mit Kopie,
  Blindkopie, eigenen Dateien, Textvorlagen und den Belegen des Kunden (Angebot,
  Auftragsbestätigung, Lieferschein, Rechnung, Brief) als Anhang.
- Posteingang: „Allen antworten“; Entwürfe lassen sich weiterschreiben; beim Weiterleiten sind
  Anhänge abwählbar; die Signatur steht sichtbar über dem Zitat.
- Posteingang: Unter einer Mail steht die ganze Unterhaltung, auch die Rechnung aus dem ERP, auf die
  geantwortet wurde.
- Posteingang: Mails lassen sich an einem Auftrag ablegen und erscheinen dort; Antworten kommen von
  selbst dazu.
- Behoben (Posteingang): Gesendete Antworten erscheinen sofort. Bei JMAP war die Message-ID falsch
  gespeichert (Antworten verwiesen nicht richtig, gesendete Mails konnten doppelt erscheinen), bei
  IMAP die Verweise auf frühere Mails; vorhandene Mails werden berichtigt. Gesendete Mails tragen ein
  Datum. Ging nach dem Versand etwas schief, sah es aus, als sei die Mail nicht gesendet worden.

## 0.75.0 – Belegfluss

### Kern

- Leiste über Angebot, Auftrag, Rechnung, Bestellung und Eingangsrechnung: jeder Schritt bis zur
  Zahlung mit Nummer und Stand, zum Anklicken. Fehlt der nächste Beleg, steht dort der passende
  Schritt, z. B. „Rechnung erstellen“.
- Tab „Belegfluss“ mit allen zusammengehörigen Belegen aus Verkauf, Einkauf und Fertigung samt
  Datum, Betrag und Stand. Belege anderer Kunden aus einer Sammelbestellung erscheinen nicht.
  Belege ohne Leserecht fehlen.
- Hinweise auf Liegengebliebenes im Tab und im neuen Dashboard-Widget „Offene Enden“: Angebot
  angenommen ohne Auftrag, Auftrag erledigt ohne Rechnung, alte Rechnungsentwürfe, Ware ohne
  Lieferantenrechnung. Der Beginn der Suche ist im Widget einstellbar (Standard 01.01.2026).
- Für Module: `ctx.add_flow_kind`, `ctx.add_flow_links`, `ctx.add_open_end`, `FlowBar`, `FlowTab`;
  Widget-Einstellung vom Typ `date`.
- Behoben: Am PC verdeckte der Kopf der Detailseiten den oberen Rand des Inhalts.

### Module

- Bestellungen: Tabs „Bestellung“, „Belegfluss“ und „Verlauf“; ungespeicherte Angaben warnen vor
  dem Verlassen der Seite.
- `public`: Angebote `accepted_quotes`, Lager `invoices_of_orders`, Eingangsrechnungen
  `valid_invoices`.

## 0.74.0 – Zeiterfassung

### Zeiten (neues Modul)

- Stoppuhr für einen Auftrag, einen Kunden oder ohne Bezug. Sie läuft auf dem Server weiter, steht
  auf jeder Seite in der Kopfzeile und fragt nach über 10 Stunden nach der richtigen Dauer. Je
  Benutzer läuft eine Uhr.
- Zeiten nachtragen, ändern und löschen, minutengenau; Tätigkeiten sind änderbar.
- Am Auftrag ein Tab „Zeiten“: Einträge, geplante und gebrauchte Stunden, Gewinn oder Verlust nach
  Material und Arbeitszeit. Der Stundensatz steht in den Einstellungen des Moduls; erfasste Zeiten
  behalten ihren.
- Auswertung nach Woche, Monat, Tätigkeit und Kunde, erledigte Aufträge im Vergleich, CSV.
- Karte in der Kundenakte, Dashboard-Widget, Auskunft und Löschung.

### Kern, Aufträge, Bestellungen

- Platz `core.header` für Module in der Kopfzeile, Symbol `clock`.
- Aufträge: `public.list_orders`. Bestellungen: `public.material_of` und Platz `bestellungen.costs`
  unter dem Material im Tab „Einkauf“.

## 0.73.0 – Rechnung zur Bestellung

### Bestellungen

- An der Eingangsrechnung ein Tab „Bestellung“, auch schon im Entwurf. Steht unsere Bestellnummer
  oder die des Lieferanten auf dem Beleg, wird die Bestellung vorgeschlagen.
- Abgleich je Position: bestellt, geliefert, berechnet und Preis. Hinweise bei höherem Preis (Grenzen
  in den Einstellungen des Moduls), zu viel berechneter und nicht bestellter Ware; Versand und
  Nachlässe zählen als Nebenkosten. Gesperrt wird nichts.
- Eine Rechnung kann mehrere Bestellungen abdecken und umgekehrt; Gutschriften mindern die Menge.
- Die Bestellung zeigt ihre Rechnungen und was noch nicht berechnet ist.
- Am Auftrag im Tab „Einkauf“: Material laut Rechnung, Bestellung oder letztem Einkaufspreis mit
  anteiligem Versand, und was vom Auftragswert übrig bleibt. Bei Kleinunternehmern brutto.

### Eingangsrechnungen, Produktion

- Eingangsrechnungen: eigener Platz `eingangsrechnungen.draft` für Tabs an Entwürfen; für Module
  `public.document_text`.
- Produktion: neue Schnittstelle `public.production_for` (Material je Kundenauftrag).

## 0.72.0 – Bestellungen an Lieferanten

### Bestellungen (neues Modul)

- Einkauf → Bestellungen: Entwurf, bestellt, teilweise geliefert, geliefert, storniert. Positionen
  mit Nummer des Lieferanten und letztem Einkaufspreis, Varianten im Raster.
- Einkauf → Bedarf: was unter Mindestbestand liegt oder für Aufträge und Produktion fehlt, je
  Lieferant in einen Entwurf übernehmen. Am Auftrag ein Tab „Einkauf“.
- Bestellen im Webshop (Liste kopieren oder CSV, danach vermerken) oder per Mail mit PDF, wahlweise
  ohne Preise.
- „Ware ist da“ legt den Wareneingang mit den offenen Mengen an; Teillieferungen werden verfolgt.
- Überfällige Lieferungen im Menü und im Dashboard-Widget, Bestellungen in der Lieferantenakte und
  in der globalen Suche.

### Lager

- Der Bestellvorschlag zeigt auch Artikel ohne Mindestbestand, von denen mehr reserviert als da ist,
  und zieht Bestelltes ab.
- Wareneingänge zeigen die Bestellung, zu der sie gehören.
- Für Module: `public.register_purchase_source`, `needs`, `create_receipt`, `receipts_of_order`.

### Artikel

- Für Module: `public.search_orderable`.

## 0.71.0 – Datenschutz: Fristen und Aufräumen

### Kern

- Datenschutz → Fristen: Jahre für Belege (mindestens 8), Geschäftsbriefe (mindestens 6) und
  Kontakte ohne Auftrag (Standard 3), dazu eine Übersicht, was täglich von selbst gelöscht wird.
  Die Frist für Geschäftsbriefe gilt auch für das tägliche Aufräumen gesendeter Mails und Briefe.
- Datenschutz → Aufräumen: Vorschläge zum Löschen für gesperrte Kunden nach Ablauf der Frist, alte
  Kontakte ohne Auftrag und alte Belege. Gelöscht wird nur nach Freigabe.
- Datenschutz → Verzeichnis: Entwurf des Verarbeitungsverzeichnisses als PDF oder ODT.
- Werbesperre am Kunden, sichtbar in Kundenakte, Liste und beim Schreiben einer Mail.
- Zusammenhängende Belege (Storno, Schlussrechnung, Verrechnung, Mahnung) laufen gemeinsam ab.
- Für Module: `activity` bei `ctx.add_privacy`, `ctx.add_privacy_hold`, `ctx.add_processing`.

### Rechnungen, Eingangsrechnungen

- Festgeschriebene Belege lassen sich nach Ablauf der gesetzlichen Frist löschen. Die Datenbank
  prüft die Frist selbst; vorher und zum Ändern bleibt der Schutz bestehen.

### Buchhaltung

- Rechnungen zu Anlagegütern bleiben, bis die Frist nach dem Abgang vorbei ist.

## 0.70.0 – Datenschutz: Auskunft und Löschung

### Kern

- Neue Seite Einstellungen → Datenschutz, je Kunde auch über die Kundenakte. Neues Recht
  `privacy.manage` (braucht Zwei-Faktor).
- Anfragen mit Eingang und Frist von einem Monat; offene stehen als Zahl im Menü. Mit dem Modul
  Aufgaben lässt sich daraus eine Aufgabe anlegen.
- Auskunft: alles zu einem Kunden durchsehen, einzelne Einträge abwählen, als Schreiben (PDF) oder
  mit maschinenlesbarer Datei, Belegen und Anhängen als ZIP herunterladen.
- Löschung mit Vorschau. Ohne Aufbewahrungspflicht verschwindet der Kunde ganz, sonst wird er bis
  zum Ende der Frist gesperrt (Belege 8 Jahre, Geschäftsbriefe 6 Jahre) und ist nur noch mit dem
  neuen Recht `privacy.locked` zu sehen. Neue Vorgänge mit gesperrten Kunden sind nicht möglich.
- Alte Werte im Protokoll werden dabei entfernt; das geht nur zusammen mit einer Löschung.
- Einzelne Ansprechpartner löschen, die Firma bleibt.
- Löschliste ohne Namen, mit Prüfung nach dem Einspielen einer Sicherung.
- Der Import legt gelöschte Kunden nicht wieder an und ändert gesperrte nicht.
- Für Module: `ctx.add_privacy(...)` meldet gespeicherte Kundendaten an.

### Module

- Angebote, Artikel, Aufgaben, Aufträge, Bank, Buchhaltung (Fahrten), Eingangsrechnungen, Lager,
  Posteingang, Rechnungen und Shop melden ihre Kundendaten für Auskunft und Löschung.

### Rechnungen

- Behoben: Ein Ansprechpartner, der auf einer festgeschriebenen Rechnung oder Mahnung stand, ließ
  sich nicht löschen.

## 0.69.0 – Jahresabschluss-Check

### Buchhaltung

- Seite „Jahresabschluss“ unter EÜR: zeigt je Steuerjahr, was noch fehlt, mit Link zur richtigen
  Stelle. Geprüft werden Bankbuchungen und Kontoauszüge, Entwürfe, Rechnungsimport, nicht
  abgerechnete Aufträge und die Prüfungen der EÜR.
- Regelmäßige Zahlungen um den Jahreswechsel (Zehn-Tage-Regel) werden aufgelistet.
- Rechner für den betrieblichen Anteil an Telefon und Internet (Zeile 44).
- Rechner für Räume zu Hause: Werkstatt nach Fläche (Zeile 40), Büro als Jahrespauschale, nach
  Fläche (Zeile 66) oder als Tagespauschale (Zeile 67).
- Kleinunternehmer: Umsatz des Jahres gegen die Grenze von 25.000 € für das Folgejahr.
- Aufgabe für die Abgabefrist anlegen (Modul Aufgaben).

### Bank, Rechnungen, Eingangsrechnungen, Aufträge

- Neue Zählfunktionen in `public` für den Jahresabschluss (`statement_coverage`, `draft_count`,
  `pending_import_count`, `uninvoiced_count`).

## 0.68.0 – Aufgaben und Wiedervorlagen

### Neues Modul Aufgaben

- Aufgaben mit Fälligkeit, Uhrzeit, Notiz, „wichtig“ und Wiederholung (täglich bis jährlich).
- Seite „Aufgaben“ nach Fälligkeit; abhaken und verschieben mit einem Tipp.
- In der Kundenakte, an Angeboten, Aufträgen, Rechnungen und Mails anlegen und ansehen.
- Widget „Fällige Aufgaben“ für das Dashboard, Treffer in der globalen Suche.
- Verschickte Angebote bekommen die Aufgabe „Angebot nachfassen“ (Standard nach 7 Tagen, einstellbar
  oder aus). Sie erledigt sich, wenn das Angebot angenommen, abgelehnt oder ersetzt wird.
- Je Mandant einschalten unter Einstellungen → Module.

### Kern

- Menüeinträge können eine Zahl zeigen (`ctx.add_menu_item(..., count=fn)`, `GET /api/menu/counts`).

### Angebote, Rechnungen, Posteingang

- Angebote: Haken `register_quote_hook` für andere Module, Platz `angebote.quote` für Tabs.
- Rechnungen: Platz `rechnungen.invoice` für Tabs.
- Posteingang: `public.get_message` und Platz `posteingang.message` für Karten.

## 0.67.0 – Fahrtenliste

### Buchhaltung

- Neue Seite „Fahrten“ unter EÜR: betriebliche Fahrten mit dem privaten Auto eintragen (Datum, Ziel,
  Zweck, Kilometer, auf Wunsch Kunde), häufige Ziele zum Antippen.
- 0,30 € je gefahrenem Kilometer stehen automatisch in Zeile 72 der EÜR, auch im Zwischenstand auf
  dem Dashboard und in der Ausfüllhilfe.
- Jahresliste als PDF (eigene Belegart „Fahrtenliste“) und CSV.
- Prüfung C14: Hinweis, wenn neben der Kilometerpauschale Autokosten gebucht sind.
- In einem abgeschlossenen Jahr fragt die Fahrtenliste vor Änderungen nach.
- Migration `b003_fahrten`.

## 0.66.0 – Kleinbelege

### Eingangsrechnungen

- Neue Seite „Kleinbelege“: Kassenbon mit dem Handy fotografieren, Händler, Betrag, Wofür und
  Zahlart angeben, als Entwurf speichern; danach prüfen und mehrere auf einmal buchen.
- Bar bezahlte Kleinbelege sind mit dem Buchen bezahlt, mit Karte oder PayPal bezahlte warten auf
  den Kontoauszug. Sie erscheinen nie unter „Zu zahlen“ oder bei den Überweisungen.
- Fotos werden vor dem Hochladen verkleinert, Ort und Gerät entfernt.
- Hinweise bei vielleicht doppelten Kleinbelegen und über 250 €.
- Migration `e009_kleinbelege`.

### Bank

- Zahlungen zu Kleinbelegen werden über Betrag und Datum erkannt, auch wenn der Händler im
  Kontoauszug anders heißt.

## 0.65.0 – Globale Suche

### Kern

- Das Suchfeld in der Kopfzeile findet Kunden, Lieferanten, Belege, Artikel und Seiten des Menüs:
  Treffer beim Tippen, gruppiert, genau eingegebene Nummern zuerst. Strg+K springt ins Feld,
  Pfeiltasten und Enter wählen aus; auf schmalen Bildschirmen öffnet es eine Lupe. Jeder sieht nur,
  wofür er das Leserecht hat; Suchbegriffe werden nicht gespeichert.
- Neue Schnittstelle für Module: `ctx.add_search`, dazu `core_api.SearchHit`, `like_pattern`,
  `search_amount`, `exact_first`, `search_page` und `party_names`.
- Kunden und Lieferanten auch über Telefonnummer (Schreibweise egal) und den vollen Namen eines
  Ansprechpartners zu finden. `%` und `_` gelten in der Suche wörtlich.

### Rechnungen, Eingangsrechnungen

- Listen und Suche finden Belege auch über den genauen Betrag (z. B. „142,50“).
- Mahnungen: Suchfeld in der Liste.

### Produktion

- Suchfeld in der Liste der Aufträge, auch nach der Nummer des Endprodukts.

### Angebote, Aufträge, Artikel, Lager

- In der globalen Suche. Wareneingänge auch über die Nummer der Eingangsrechnung zu finden.

## 0.64.0 – Anlagenverzeichnis und Ausfüllhilfe

### Buchhaltung

- Anlagenverzeichnis mit linearer und degressiver Abschreibung, Computer und Software im ersten
  Jahr, Sonderabschreibung nach § 7g Abs. 5 EStG, Übernahme älterer Anlagegüter und Abgang.
- AfA, Sonderabschreibung und Restbuchwerte stehen automatisch in der EÜR; die Anlage AVEÜR 2026
  im PDF. Bisher von Hand erfasste AfA zählt weiter, doppelte meldet die Prüfung C13.
- Prüfung C7 nennt Käufe auf Anlagekonten, die im Verzeichnis fehlen.
- Ausfüllhilfe für Mein ELSTER: Zeilen der Anlagen EÜR und AVEÜR zum Kopieren und Abhaken.
- Migration `b002_anlagen`.

### Eingangsrechnungen

- Schnittstelle `invoices_by_accounts` für andere Module.

## 0.63.0 – Umsätze über FinTS

### Bank

- Umsätze eines Bankkontos auf Knopfdruck direkt bei der Bank abrufen (FinTS 3.0 mit PIN/TAN,
  Freigabe in der Banking-App oder TAN). Zugang je Konto unter Bank → Konten, Registrierungsnummer
  in den Moduleinstellungen. Die PIN wird nie gespeichert.
- Gleiche Prüfsummen und gleiche Behandlung privater Buchungen wie beim Hochladen; Hinweis auf
  vielleicht doppelte Buchungen.
- Neue Abhängigkeit: python-fints. Migration `b005_fints`.

## 0.62.0 – Betrieb auf Port 80

### Kern

- Betriebs-Setup in `deploy/production/`, Anleitung in `docs/betrieb.md`: nginx auf Port 80 hinter
  einem öffentlichen Webserver mit HTTPS, feste Versionen unter `/opt/auvo-erp`, eigener
  Dienstbenutzer, abgesicherte Systemdienste, getrennt von der Entwicklung.
- `install.sh` übernimmt die vorhandene Datenbank für den Betrieb und legt für die Entwicklung eine
  eigene, leere an. `sudo auvo-erp-update` baut, sichert, migriert und schaltet um.
- Tägliche Sicherung von Datenbank und Schlüssel mit Probe-Wiederherstellung (lokal, 14 Tage).
- Content-Security-Policy, HSTS und weitere Kopfzeilen für die Seiten; `/docs` und `/openapi.json`
  sind im Betrieb nicht erreichbar.

## 0.61.0 – Gerade Ecken

### Kern und Module

- Buttons, Karten, Felder, Badges, Tabs, Menü und Dialoge haben gerade statt abgerundeter Ecken.
  Rund bleiben nur das Logo und der Statuspunkt in der Kopfzeile.
- Die Tailwind-Klassen `rounded-sm` bis `rounded-3xl` gibt es nicht mehr (`--radius-*: initial`),
  damit auch Module von Dritten dazu passen.

## 0.60.0 – Helle Ansicht

### Kern

- Neben der dunklen gibt es eine helle Ansicht. Umschalten in der Kopfzeile (Sonne/Mond), unter
  „Mein Konto“ zusätzlich „Wie Gerät“ (Standard). Die Wahl gilt je Benutzer und Mandant
  (`ui.theme` in `/api/me/preferences`), der Browser merkt sie sich für Start und Anmeldung.
- Symbolleiste und Untermenü bleiben auch in der hellen Ansicht dunkel.
- Feste Farbwerte in Kern und Modulen durch Design-Tokens ersetzt. Neu: `soft`, `accent-bg`,
  `info-line`, `info-bg`, `info-hover`, `violet-text`, `violet-bg`.

### Posteingang

- Ordnerliste: Hervorhebung unter der Maus sichtbar, Text des gewählten Ordners besser lesbar.

## 0.59.0 – Neues Menü

### Kern

- Die Hauptbereiche stehen jetzt als Symbolleiste ganz links statt in der Kopfzeile, die
  Einstellungen unten. Der Name erscheint bei Maus und Tastaturfokus als Tooltip. Ein Klick
  öffnet wie bisher das Dashboard des Bereichs.
- Daneben das Untermenü mit dem Namen des Bereichs, seinem Dashboard und seinen Seiten, darunter
  die Favoriten. Es lässt sich über den Knopf in der Kopfzeile ganz ausblenden (vorher auf
  Symbole verkleinern) und erscheint beim Klick auf einen Bereich wieder.
- Die Kopfzeile zeigt den Seitenpfad (Bereich › Seite) und einen Stern, um die Seite als Favorit
  anzuheften. Suche, Status, Mandant und Benutzermenü bleiben.
- Neue Design-Tokens `rail` und `nav`.

## 0.58.0 – Bankverbindung des Lieferanten leichter erreichbar

### Kern

- Die Karte „Bankverbindungen“ steht jetzt auch im Formular „Bearbeiten“ eines Kunden oder
  Lieferanten und speichert sofort. Enter speichert nur die Bankverbindung, nicht das ganze
  Formular. Löschen fragt über den App-Dialog nach statt über das Browserfenster.
- Beim Anlegen lässt sich eine erste Bankverbindung (IBAN, BIC, Kontoinhaber) gleich mit
  eintragen; `POST /api/parties` nimmt dafür `bank_accounts`.

### Eingangsrechnungen

- Die IBAN laut Beleg zeigt den Abgleich mit dem Lieferantenstamm: „wie im
  Lieferantenstamm“, „weicht vom Lieferantenstamm ab“ oder „nicht im Lieferantenstamm“
  (`iban_check`). Mit dem Recht „Kunden bearbeiten“ gibt es „Beim Lieferanten speichern“
  (`POST …/invoices/{id}/iban-to-supplier`).
- In der Überweisung bzw. Vorschau: Kommt die IBAN nur vom Beleg, lässt sie sich per Knopf
  beim Lieferanten speichern. Fehlt sie oder weicht sie ab, führt ein Link zu den
  Bankverbindungen des Lieferanten. Die Vorschau nennt die Herkunft der IBAN (`iban_source`).

## 0.57.0 – SEPA-Datei für Überweisungen

### Eingangsrechnungen

- Unter Finanzen → Überweisungen lassen sich Belege mehrerer Lieferanten zugleich auswählen.
  „SEPA-Datei erstellen“ liefert eine pain.001.001.09 mit Ausführungsdatum zum Hochladen im
  Onlinebanking, je Lieferant eine Überweisung. Skonto, Gutschriften, IBAN und
  Verwendungszweck sind wie beim GiroCode berechnet.
- Auftraggeber aus den Firmendaten (IBAN, BIC, Kontoinhaber). Jede Überweisung wird einzeln
  gebucht, damit die Bank sie den Belegen zuordnet. Texte im SEPA-Zeichensatz (Umlaute bleiben,
  & wird +).
- Alle Überweisungen der Datei werden vermerkt (Badge „SEPA-Datei“ unter „Zuletzt
  vorbereitet“). Die Datei lässt sich erneut herunterladen, mit Rückfrage gegen doppeltes
  Hochladen. Neue Spalten `sepa_msg_id` und `execution_date` an `ei_transfers`.

## 0.56.0 – Überweisung vorbereiten mit GiroCode

### Kern

- `core_api.girocode_svg`: GiroCode (EPC-QR) als SVG-Data-URI für die Oberfläche, mit weißem
  Hintergrund. Er nutzt denselben Generator wie der GiroCode auf Rechnungen.
- Icon `qr` für Menüeinträge.

### Eingangsrechnungen

- „Überweisung vorbereiten“ an offenen Rechnungen und neuer Menüpunkt „Überweisungen“ unter
  Finanzen. Ein GiroCode für die Banking-App, einzeln oder als Sammelüberweisung über mehrere
  Belege eines Lieferanten.
- Betrag abzüglich Skonto, solange die Frist läuft (abwählbar), und abzüglich angehakter
  offener Gutschriften. Der Verwendungszweck nennt die Zahlungsreferenz bzw. Rechnungsnummern,
  damit die Bank den Ausgang zuordnet.
- IBAN aus dem Lieferantenstamm (bei mehreren zur Auswahl). Warnung, wenn die IBAN auf dem
  Beleg abweicht; ohne Stamm die IBAN laut Beleg.
- Der QR-Code wird als „vorbereitet“ vermerkt (Datum, Benutzer) und warnt vor doppeltem
  Überweisen. Er lässt sich erneut anzeigen oder entfernen. Die Zahlung entsteht weiter erst
  mit dem Kontoauszug. Neue Tabellen `ei_transfers` und `ei_transfer_items`, Recht
  `eingangsrechnungen.pay`, Audit-Log.

## 0.55.0 – Hersteller, UVP, Material und Druckdetails an Artikeln

### Artikel

- Hersteller als eigene Liste: Unterpunkt „Hersteller“ unter „Artikel“ (anlegen, umbenennen,
  archivieren), API `/api/artikel/manufacturers`. Am Artikel als Auswahl; ein archivierter
  Hersteller bleibt an Artikeln sichtbar, die ihn schon haben.
- Neue Felder an Produkten: UVP brutto, Materialeigenschaften und Druckdetails (Freitext, bis
  5000 Zeichen), in der Karte „Hersteller und Material“ im Tab „Übersicht“. Leistungen zeigen
  die Karte nicht.
- Varianten übernehmen Hersteller, UVP, Materialeigenschaften und Druckdetails vom
  Grundartikel; Änderungen am Grundartikel gehen an alle Varianten.
- Artikelliste über die API nach Hersteller filterbar (`manufacturer_id`). Alle Änderungen im
  Audit-Log.

## 0.54.0 – Bessere Erkennung von PDF-Rechnungen

### Kern

- `core_api.find_parties(…, emails=[…])`: Partner über die Domain der Mailadresse finden
  (E-Mail, Rechnungs-E-Mail oder Ansprechpartner), nach IBAN und vor dem Namen; Freemailer
  wie gmx.de oder gmail.com zählen nicht. `core_api.mail_domain` liefert die Domain.

### Eingangsrechnungen

- PDF mit Textebene: Skonto („8 Tag(e) 2% Skonto“, „2 % Skonto bei Zahlung innerhalb von 7
  Tagen“), Fälligkeit aus „ohne Abzug bis zum …“, „Zahlbar bis zum …“ oder „innerhalb von 10
  Tagen ohne Abzug“, Leistungsdatum (Liefer-/Leistungsdatum, Leistungszeitraum, „Zeitpunkt der
  Lieferung: 04.2026“ als Monat, „… entspricht Rechnungsdatum“) und Verwendungszweck werden
  jetzt gelesen.
- Rechnungsdatum vorsichtiger: „Rechnungsdatum“ vor „Datum“, „Auftragsdatum“ und
  „Lieferdatum“ zählen nicht mehr als Rechnungsdatum; auch „TT-MM-JJJJ“ und Köpfe als Tabelle
  (Wert unter „Rechnungsnummer“ bzw. „RG-Datum“).
- Summen mit großem Spaltenabstand („Nettosumme      EUR      30,54“) und „Total €“ bzw.
  „Netto €“ werden gefunden; damit gehen bei mehr Rechnungen die Positionen auf.
- Rechnungsnummer ohne Tausenderpunkte („2.607.739“ → „2607739“); Absenderzeile mit „*“ als
  Trenner, Ort ohne Text aus der Spalte daneben.
- Eigene Mailadressen (Domain aus E-Mail und Website der Firmendaten) gelten nicht als
  Lieferanten-Mail; ohne Adresse im Beleg gilt der Absender der Mail.
- Lieferant wird auch über die Mail-Domain zugeordnet bzw. vorgeschlagen („gleiche
  Mail-Domain“).

## 0.53.0 – Lieferanten im Rechnungsimport bearbeiten und eingeben

### Eingangsrechnungen

- Lieferant laut Beleg: „Bearbeiten und anlegen …“ öffnet die erkannten Angaben (Name,
  Anschrift, USt-IdNr., Steuernummer, IBAN, BIC, E-Mail, Telefon, Ansprechpartner) in einem
  Formular; angelegt wird mit den bearbeiteten Angaben. Die erkannten Daten bleiben als
  Herkunft unverändert am Beleg.
- Hat der Import keinen Lieferanten erkannt, zeigt der Entwurf „Lieferant nicht erkannt“ mit
  „Lieferant eingeben und anlegen“: dasselbe Formular, vorbelegt mit dem Namen laut Beleg und
  der IBAN.
- `POST /invoices/{id}/create-supplier` nimmt optional `supplier` mit diesen Feldern, auch bei
  Entwürfen ohne erkannte Daten. Passende Partner im Stamm (USt-IdNr., Steuernummer, IBAN,
  Name) werden wie bisher gemeldet, mit `force` trotzdem angelegt; eine teilweise Anschrift
  wird abgelehnt statt still weggelassen.

## 0.52.0 – Testbestellungen wieder entfernen

### Kern

- Befehle der Module für die Kommandozeile: `ctx.add_command(name, help, fn)` meldet
  `auvo-erp <modul> <name>` an, wirkt in einem Mandanten (`--tenant`, Standard „standard“),
  in dem das Modul aktiv ist; der Kern schreibt fest, beim Probelauf (`--dry-run`) nicht.
- `core_api.delete_unused_party`: Partner mit Ansprechpartnern, Adressen und Bankverbindungen
  löschen, wenn nichts mehr auf ihn verweist (alle Fremdschlüssel, auch Mails und Briefe);
  sonst kommen die Gründe zurück.

### Shop

- `auvo-erp shop remove-test-order <bestellnummer>` entfernt eine Testbestellung: den Auftrag
  (auch bestätigt) mit Auftragsbestätigungen, Lieferscheinen und Lagerbewegungen, den Kunden,
  wenn er mit der Bestellung neu angelegt wurde und sonst nichts an ihm hängt, und den Eintrag
  der Bestellung. Bricht ab, wenn es zum Auftrag eine Rechnung gibt. `--dry-run` zeigt nur,
  was entfernt würde; `--connection` wählt bei mehreren Shops. Die Auftragsnummer bleibt
  verbraucht, das Audit-Log bleibt und vermerkt das Entfernen.

### Aufträge

- `public.remove_order`: Auftrag endgültig entfernen (abgerechnete nie); die Haken bekommen
  vorher das Ereignis `deleted`.

### Lager

- Ein entfernter Auftrag nimmt seine Lagerbewegungen und seine Reservierung mit; der Bestand
  ist danach wie vor der Bestellung.

### Rechnungen

- `public.invoices_for_order`: alle Rechnungen zu einem Auftrag, auch Entwürfe.

## 0.51.0 – Bestand und Verfügbar in der Artikelliste

### Kern

- Spalten in den Listen anderer Module (`listColumns` in der `index.tsx`, `useListColumns`
  und `ListCellView`): Werte für alle Zeilen einer Seite in einem Aufruf, nur mit aktivem
  Modul und Recht.

### Artikel

- Die Artikelliste (Produkte) zeigt Spalten anderer Module (Platz `artikel.items`).

### Lager

- Spalten **Bestand** und **Verfügbar** (Bestand − Reservierungen) in der Artikelliste;
  Grundartikel zeigen die Summe ihrer Varianten, Artikel ohne Bestandsführung „–“, unter
  Mindestbestand oder negativ wird hervorgehoben.
- `GET /api/lager/stock/items?ids=…`: Bestand und verfügbar für mehrere Artikel.

## 0.50.0 – Artikelbeschreibung nicht mehr auf Belegen

### Angebote, Aufträge, Rechnungen

- Die Beschreibung eines Artikels wird nicht mehr in Positionen übernommen und steht damit
  nicht mehr auf Angeboten, Auftragsbestätigungen, Lieferscheinen und Rechnungen. Sie bleibt
  am Artikel (z. B. für den Shop). Ein eigener Text an der Position („Beschreibung“ im
  Positionseditor) wird weiter gedruckt.
- Positionen offener Belege (Angebote im Entwurf oder offen, Aufträge bis „in Arbeit“,
  Rechnungsentwürfe), deren Text genau der Artikelbeschreibung entspricht, leert die
  Migration einmalig. Festgeschriebene Rechnungen bleiben unverändert.

### Kern

- Positionseditor: Beim Wählen eines Artikels bleibt die Beschreibung der Position leer.

## 0.49.0 – Shop: Shopware 6 mit Artikeln, Varianten und Bestellungen

### Shop (neues Modul)

- **Das ERP führt die Artikel:** Artikel werden für den Shop freigegeben (mit allen Varianten) und
  beim Abgleich in Shopware angelegt, mit Merkmalen und Ausprägungen als Eigenschaften, dem
  gewählten Verkaufskanal und zunächst inaktiv (einstellbar). Danach schreibt das ERP Name,
  Beschreibung, Preis, EAN und den verfügbaren Bestand (Bestand − Reservierungen) je Variante;
  leere Angaben im ERP überschreiben den Shop nicht, archivierte Artikel werden abgeschaltet.
- **Vorhandene Shop-Produkte** werden über Artikelnummer bzw. EAN zugeordnet, lassen sich von
  Hand zuordnen oder einmalig als Artikel mit Varianten übernehmen. Die Liste „Artikel im Shop“
  blättert seitenweise.
- **Kategorien:** Der erste Abgleich übernimmt den Kategoriebaum unter der Startkategorie des
  Verkaufskanals und die Kategorien der vorgefundenen Produkte; danach führt das ERP. Unter
  Shop → Kategorien anlegen, umbenennen, verschieben, sortieren, abschalten und löschen
  (mit Unterkategorien); Artikel einzeln oder markiert mehreren Kategorien zuordnen, Liste
  nach Kategorie filtern. Später im Shop angelegte Kategorien bleiben stehen und lassen sich
  übernehmen oder löschen; Kategorien außerhalb des Baums bleiben unberührt.
- **Bestellungen werden Aufträge:** ab einem Stichtag je Verbindung, danach nur geänderte;
  stornierte werden übersprungen. Kunden (auch Gäste) werden über Kundenkonto bzw. E-Mail
  erkannt oder angelegt, Lieferanschrift am Auftrag, Rabatte und Versand als Positionen je
  Steuersatz, Netto-Shops werden in Brutto umgerechnet. Sind alle Artikel zugeordnet und stimmt
  die Summe, wird der Auftrag bestätigt (und reserviert im Lager), sonst bleibt er Entwurf bzw.
  die Bestellung wartet auf Klärung (erneut versuchen, Kunden zuordnen).
- **Erledigte Aufträge** meldet das ERP an den Shop (Lieferung versandt, Bestellung
  abgeschlossen).
- **Oberfläche** unter Verkauf → Shop: Verbindungen mit Stand des letzten Abgleichs,
  Bestellungen mit Status und Link zum Auftrag, Artikel im Shop mit Zuordnung, Kategorien.
- Zugang zu Shopware über eine Integration (Zugangs- und Geheimschlüssel, verschlüsselt
  gespeichert), Shop-Adressen nur mit `https://`. Abgleich alle 15 Minuten im Worker und per
  Knopf, nie zwei Läufe gleichzeitig je Verbindung.
- PrestaShop und Shopify vorläufig und ungeprüft: Bestellungen lesen, Bestand und Status
  schreiben, noch keine Artikel anlegen.

### Artikel

- `public.variants_of` (Varianten mit Merkmalen), `public.item_by_number`; `import_item` auch
  ohne Dolibarr-ID (legt dann neu an), z. B. für die Übernahme aus einem Shop.

### Aufträge

- `public.create_order` (Auftrag aus anderen Modulen anlegen) und `public.confirm_order`
  (Entwurf bestätigen mit Nummer, Auftragsbestätigung und Haken).

## 0.48.0 – Durchsicht Posteingang und Produktion, Materialreservierung

### Lager

- **Reservierungen anderer Module:** `public.register_reservation_source` meldet eine Quelle an
  (Art und Link je Reservierung); sie mindert den verfügbaren Bestand wie offene Aufträge und
  steht im Tab „Lager“ der Artikelseite unter „Reserviert“.

### Produktion

- **Materialreservierung:** Geplante und laufende Aufträge reservieren ihr offenes Material im
  Lager (anteilig zur Restmenge). Prüfungen beim Anlegen und Fertigmelden zählen den eigenen
  Auftrag nicht gegen sich selbst; die Materialmangel-Liste zählt alle offenen Aufträge.
- **Behoben:** Ein stornierter Auftrag lebte nach dem Storno einer Teil-Fertigmeldung wieder
  auf („geplant“); er bleibt jetzt storniert. Tippfehler in einer Fehlermeldung.

### Posteingang

- **Behoben: Versand per SMTP** (IMAP-Postfächer und Ersatzweg bei JMAP) fand keine Empfänger
  und schlug fehl.
- **SMTP prüft das Zertifikat** des Servers (SSL und STARTTLS mit Standardkontext).
- **Externe Inhalte gesperrt:** Eine Content-Security-Policy im Vorschau-iframe sperrt auch
  Bilder über `srcset`, CSS-Hintergründe, Stylesheets und Schriften, solange externe Bilder
  ausgeblendet sind; der Hinweis „externe Bilder“ erkennt diese Fälle.
- **JMAP-Adresse nur mit `https://`** (Zugangsdaten gehen per Basic-Auth mit).
- httpx schreibt nicht mehr jede Abrufanfrage ins Journal.

### Doku

- `partyActions` in `docs/module.md`.

## 0.47.0 – Produktion: Stücklisten, Aufträge und Kalkulation

### Artikel

- **Produktionseigenschaften je Artikel:** Einstufung als Rohmaterial und/oder Endprodukt sowie die
  Schalter bestellbar, produzierbar, verkaufbar und verarbeitbar (Migration
  `a005_produktion_eigenschaften`). Sie stehen in der Schnittstelle `artikel.public`
  (`ItemInfo`) und im Artikelformular; Leistungen sind standardmäßig nicht bestellbar/verarbeitbar.
  Die Stücklisten-Auswahl nutzt die Schalter (nur verarbeitbare Rohstoffe, nur produzierbare
  Endprodukte).

### Lager

- **`book_movement` in der Schnittstelle:** Andere Module buchen Bewegungen mit Herkunftsverweis
  (`source`/`source_id`) — Grundlage der Produktionsbuchung.

### Produktion (neues Modul)

- **Stücklisten (Rezepte) je Endprodukt:** Positionen aus Rohmaterialien (Menge je Stück plus
  Verschnitt-Faktor in %, Bedarf = Soll × (1 + Faktor)) und Arbeitszeit (Stunden je Stück).
- **Produktionsaufträge** mit Nummernkreis `P{jahr}{nr:05}`: Bedarfsvorschau beim Anlegen, Status
  geplant/läuft/fertig/storniert, Teil-Fertigmeldungen möglich.
- **Prüfungen:** Materialbedarf (inkl. Verschnitt) gegen verfügbaren Bestand — mit genauer
  Fehlmenge („Bitte X nachbestellen“) am Auftrag, in der Materialmangel-Liste und im Widget;
  Terminplausibilität (Arbeitsstunden gegen verbleibende Arbeitstage × Tageskapazität;
  „Termin nicht haltbar“ bei Materialmangel).
- **Fertigmeldung mit Lagerbuchung:** Ist-Mengen je Position (Abweichung = Verschnitt/Ausschuss);
  Rohstoffe werden abgebucht, das Endprodukt zugelagert, jeweils mit Verweis auf den Auftrag.
  Storno kehrt die Buchungen um. Ob Materialmangel blockiert, ist eine Einstellung.
- **Preiskalkulation:** Materialkosten (Ist × Einkaufspreis) + Arbeitskosten (Stunden × Stundensatz)
  + Gemeinkosten-Aufschlag → Selbstkosten je Stück und Deckung zum Verkaufspreis. Als eigene
  Rechenfunktion gebaut für spätere globale Nutzung bei normalen Artikeln.
- Navigation im Bereich Produktion mit neuem Icon `factory`; Dashboard-Widgets „Produktionsaufträge“
  und „Materialmangel“.

## 0.46.0 – Posteingang: persönliches Postfach je Benutzer

### Kern

- **`core_api.encrypt_text`/`decrypt_text`** (Zweck-Schlüssel aus `AUVO_SECRET_KEY`): Module
  können Geheimnisse je Benutzer oder Datensatz speichern, ohne Schlüssel oder Algorithmus zu
  sehen. Genutzt vom Posteingang für die Postfach-Passwörter.
- **`core_api.party_by_email`**: Partner zu einer E-Mail-Adresse finden — allgemeine Adresse,
  Rechnungsadresse und Ansprechpartner; archivierte zählen nicht. Grundlage der Erkennung im
  Posteingang.
- **`accountCards`** im Frontend: Module hängen Karten auf „Mein Konto“ (nur für den eigenen
  Benutzer, nur wenn das Modul aktiv ist) — genutzt für die Postfach-Konfiguration.
- **Dateizweck `incoming_mail`** für empfangene Mails und ihre Anhänge (Migration
  `0030_dateizweck_posteingang`); `delete_file` darf ihn löschen.
- Neue Karten-Platz-Typ in `module-api.ts` (`AccountCard`), Sammlung in `modules.ts`.

### Posteingang (neues Modul)

- **Persönliches Postfach je Benutzer**: In „Mein Konto“ (Karte „E-Mail-Postfach“) hinterlegt
  jeder seine Zugangsdaten — E-Mail, Benutzername, Server, Protokoll (`auto` = JMAP zuerst, sonst
  IMAP), Ports und Passwort (empfohlen ein App-Passwort nur fürs ERP, z. B. in Stalwart getrennt
  widerrufbar). Das Passwort wird verschlüsselt gespeichert und nie angezeigt; „Verbindung
  testen“ und „Jetzt abholen“ auf der Karte. Fremde Postfächer bleiben auch für die Verwaltung
  unsichtbar.
- **Abgleich im Worker** alle 5 Minuten je Konto: JMAP über `Email/query` und danach
  `Email/changes` mit gespeichertem Stand (Anhänge als Blobs), IMAP über `UID`-Abgleich je Ordner
  mit `UIDVALIDITY` und Flag-Auffrischung. Der Server bleibt führend; das ERP spiegelt Ordner und
  Nachrichten für Anzeige und Suche. Zu große Mails nur mit Kopfdaten.
- **Ordner verwalten:** Baumansicht der Ordner links in der Liste (mit Ungelesen-Zählung);
  neue Ordner anlegen (auch als Unterordner), umbenennen und leere Ordner löschen — auf dem Server
  (JMAP `Mailbox/set`, IMAP `CREATE`/`RENAME`/`DELETE`); Mails lassen sich per Drag & Drop in
  einen Ordner ziehen.
- **Lesen und Zwei-Wege-Aktionen**: Suche, Detail mit Text und gesperrter
  HTML-Vorschau (keine Skripte oder externen Bilder), Anhänge nur als Download, Rohmail als
  `.eml`. Gelesen/Wichtig, Verschieben und Löschen (Papierkorb des Servers) gehen an den Server
  zurück; Änderungen von außen kommen beim Abgleich an.
- **Antworten, Weiterleiten und Entwürfe:** Über JMAP-`EmailSubmission` senden (Rohmail als
  Blob hochladen, als Entwurf importieren, absenden; die Gesendet-Kopie legt der Server ab), bei
  IMAP weiter über SMTP mit Sent-Kopie per `APPEND`. Mit `In-Reply-To`/`References` an die
  Originalmail; beim Weiterleiten werden Anhänge mitgesendet (z. B. Rechnungsmails
  an das Postfach des Rechnungsimports, Adresse als Vorschlag aus den Moduleinstellungen).
- **Spam markieren und Ordner leeren:** Direkt aus der Liste per Symbolknopf als Spam markieren
  (serverseitig in den Spam-Ordner verschieben); Spam und Papierkorb lassen sich per
  „Ordner leeren“ endgültig leeren (serverseitig löschen, nur diese beiden Ordner).
- **Neue Mails und Signatur:** „Neue Mail“ im Posteingang und als Knopf in der Kopfzeile der
  Kundenakte neben „E-Mail schreiben“ (neuer Frontend-Platz `partyActions`); vorbefüllt mit der
  Partei-Adresse. Je Benutzer eine **Signatur** in „Mein Konto“, die an jede ausgehende Mail
  angehängt wird.
- **Entwürfe:** Im Verfassen als Entwurf speichern (JMAP-Import mit `$draft` bzw. IMAP-
  `APPEND` in den Entwürfe-Ordner des Servers); aus dem Ordner heraus senden oder verwerfen.
- **Erkennung und Kundenakte**: Absender und Empfänger werden über `party_by_email` geprüft;
  genau ein Treffer ordnet die Mail automatisch zu, sonst gibt es einen Vorschlag. Zugeordnete
  Mails erscheinen als Karte „E-Mails (empfangen)“ in der Kundenakte (nur das eigene Postfach)
  und als Dashboard-Widget „Neue Mails“.
- **Aufbewahrung**: Zugeordnete Mails 6 Jahre, übrige 1 Jahr ab Jahresende (Einstellungen);
  `auvo-erp purge` löscht Spiegel, Anhänge und Rohmail lokal. Rechte `posteingang.read`/
  `posteingang.write`; Zuordnen in der Akte braucht `parties.write`.

## 0.45.0 – PayPal über die API abrufen

### Bank

- **PayPal-Umsätze über die REST-API** (Transaction Search) statt CSV: eingerichtet unter
  System → Module → Bank mit Client-ID und Secret einer eigenen PayPal-App (Recht „Transaction
  Search“, für den Kontostand „List Balances“) und der E-Mail des PayPal-Kontos; das Secret wird
  verschlüsselt gespeichert. Ein Zugang für ein Konto.
- Abruf stündlich im Worker (Aufgabe `bank.paypal`), nur auf rein geschäftlichen Konten; sonst und
  zusätzlich über „PayPal abrufen“ an der Karte „Kontoauszug einlesen“, mit derselben
  Zusammenfassung wie beim Hochladen. Zeitraum ab dem letzten Einlesen mit drei Tagen
  Überlappung (beim ersten Mal 31 Tage), in Stücken zu höchstens 31 Tagen.
- Dieselben Regeln wie bei der CSV (Gebühr als eigene Buchung auf das Gebührenkonto, Einbehalte,
  ausstehende Zahlungen und andere Währungen übersprungen) und dieselbe Prüfsumme aus dem
  Transaktionscode: Per CSV eingelesene Buchungen kommen nicht doppelt. Im Audit-Log als
  „PayPal-Abruf“. API: `GET /api/bank/paypal`, `POST /api/bank/paypal/fetch`.

## 0.44.0 – Karten (C24) und Konten bearbeiten

### Bank

- **Kontoart „Karte“** für guthabenbasierte Kreditkarten mit IBAN (z. B. C24 Mastercard).
  Umsätze als C24-CSV („Transaktionen“) einlesen: erkannt am Spaltenkopf, dem Konto über die
  Kontonummer zugeordnet (keine Frage nach dem PayPal-Konto mehr). Die Aufladung vom Girokonto
  ist eine Umbuchung zwischen eigenen Konten; private Kartenzahlungen bleiben wie überall nur
  Prüfsumme. Migration `b004_karte`.
- **Konten bearbeiten** unter Bank → Konten (Stift): Name, BIC, „rein geschäftlich“, E-Mail
  bei PayPal, Art zwischen Bankkonto und Karte, IBAN nur bis zum ersten Einlesen. Änderungen im
  Audit-Log. API: `PATCH /api/bank/accounts/{id}` nimmt `kind`, `iban`, `email`.

### Eingangsrechnungen

- **Belege über 0,00 € buchbar** (z. B. kostenloser Monat): Sie bekommen eine Belegnummer, werden
  mit der Datei archiviert und gelten gleich als bezahlt; im Bankabgleich stehen sie nicht als
  offen. Der Entwurf zeigt den Hinweis „Beleg über 0,00 €“, damit ein Lesefehler auffällt.
  Negative Summen bleiben gesperrt (dafür eine Gutschrift).

## 0.43.0 – Bankabgleich nachbessern, Fälligkeit änderbar

### Bank

- **Erneut eingelesene Auszüge prüfen private Buchungen neu:** Buchungen, die beim ersten Einlesen
  als privat galten (nur Prüfsumme gespeichert), werden mit den Angaben aus der Datei erneut
  eingeordnet. Passen sie jetzt zu einem Beleg, z. B. einer inzwischen gebuchten
  Eingangsrechnung, bietet die Liste nach dem Einlesen sie schon angehakt an („früher privat,
  jetzt als geschäftlich erkannt“); übernommen wird erst auf Klick. Bisher zählten sie nur als
  „schon bekannt“.
- Die Zusammenfassung nennt Buchungen, die eine private Regel privat hält („privat durch Regel“).
- **Zahlung höher als die Rechnung** (z. B. mit Mahngebühr): Neben der genannten Rechnung
  stehen die übrigen offenen Belege desselben Lieferanten zur Auswahl (`why = "supplier"`).
  Ergeben sie zusammen genau den Betrag, sind sie vorausgewählt.
- „Zuordnen“ bei Eingangsrechnungen ist gesperrt, solange mehr verteilt würde, als die
  gewählten Belege offen haben (vorher lehnte erst der Server ab); der Hinweis nennt den Betrag.
- API: `PrivateEntry.recognized`, `ImportOut.private_rule`.

### Eingangsrechnungen

- **Fälligkeit nach dem Buchen änderbar** (Stift an „Fällig“ unter Angaben), optional mit
  Grund; jede Änderung steht im Audit-Log und im Verlauf. Nicht bei Entwürfen (dort im
  Formular) und stornierten Belegen, nicht vor dem Rechnungsdatum. Die Fälligkeit ist
  Zahlungsplanung, kein Inhalt des Belegs; Migration `e006_faelligkeit` lässt `due_date` im
  GoBD-Schutz zu, alles andere bleibt gesperrt. API: `PUT /api/eingangsrechnungen/invoices/{id}/due-date`.

## 0.42.0 – Rechnungsimport als Eingangskorb

### Eingangsrechnungen

- **Import-Liste zeigt standardmäßig „Zu prüfen“:** nur Einträge, bei denen noch etwas zu tun
  ist (wartet, Dublette, nicht erkannt, Fehler, übernommen mit noch nicht gebuchtem Entwurf).
  Gebuchte (auch bezahlte) stehen unter „Gebucht“ (ersetzt den Filter „Übernommen“), stornierte
  und gelöschte Entwürfe nur unter „Alle“. API: `GET /api/eingangsrechnungen/import/imports`
  mit `status=open` bzw. `status=booked`, Zähler `counts.open` und `counts.booked`.
- **Stand des Belegs statt „Übernommen“:** Entwurf, Gebucht (auch bezahlt), Storniert oder Entwurf
  gelöscht; der Link heißt nur bei Entwürfen „Zum Entwurf“, sonst „Zum Beleg“ mit Belegnummer.
  API: `invoice_state` hat jetzt die Werte `draft`, `booked`, `cancelled`, `deleted` (vorher
  `ok` statt `draft`/`booked`), neu `invoice_doc_number`.
- Nach dem Hochladen führt „Entwürfe ansehen“ zu den neuen Entwürfen.

## 0.41.0 – Ein Repository

Kern und alle Module liegen in einem Repository (`auvo-erp`, vorher `auvo-erp-core` und je Modul
ein eigenes) und haben eine gemeinsame Version.

- **Aufbau:** uv-Workspace mit dem Metapaket `auvo-erp` an der Wurzel (hängt von allem ab),
  Kern in `backend/` (Paket `auvo-erp-core`), Module in `modules/<name>/` (Pakete
  `auvo-erp-<name>`). Ein `uv sync` an der Wurzel installiert alles editierbar; eine Sperrdatei
  `uv.lock` an der Wurzel. Die Module wurden mit ihrer Historie übernommen (`git subtree`).
- **Versionen:** alle Pakete 0.41.0 (Module vorher 0.2 bis 0.13), Abhängigkeiten untereinander
  und die Kern-Version im Manifest der Module genau gleich (`==0.41.0`).
  `scripts/version.py <version>` setzt sie überall, ohne Argument prüft es, dass alle gleich
  sind (auch in der CI).
- **Grenzen:** `tests/test_modulgrenzen.py` prüft, dass Module vom Kern nur `core_api` und
  `modules` (in Migrationen zusätzlich `migration_utils`) und von anderen Modulen nur `public`
  importieren.
- **CI:** ein Workflow für Kern und Module (Ruff je Paket, pytest je Modul in eigenem Lauf, KoSIT-
  Prüfdienst für die E-Rechnung, Frontend mit allen Modulen); kein Auschecken anderer
  Repositories und kein `CORE_READ_TOKEN` mehr. Dependabot für uv an der Wurzel.
- **Doku:** README mit den Modulen im Repository, `docs/entwicklung.md` für den Workspace,
  Installation und Tests in den Modul-READMEs vereinheitlicht.

## 0.40.0 – Dashboards je Bereich

Neben dem Haupt-Dashboard (`/`, vorn in der Kopfzeile als „Dashboard“) hat jeder Bereich der Navigation ein Dashboard (`/dashboard/<bereich>`); ein Bereich in der Kopfzeile führt dorthin, in der Sidebar steht es oben („Dashboard“, in den Favoriten „Dashboard Verkauf“, `NavArea.dashboard`, `NavEntry.longLabel`). Spalte `area` an `dashboards` (`main` oder Bereich, CHECK, eindeutig je Benutzer bzw. Rolle und Bereich, Migration 0029, Bestand → `main`); `?area=` an `/api/dashboard` und den Vorlagen, `TemplateInfo.areas`. Standardauswahl eines Bereichs: Widgets der Module mit Menüeinträgen dort oder mit `DashboardWidget.areas` (`moduleAreas`, `defaultItems(catalog, area, …)`, `catalogFor`: Widgets des Bereichs zuerst). Vorlagen je Rolle und Dashboard unter Einstellungen → Benutzer & Rechte → Dashboard-Vorlagen.

## 0.39.1

Anmeldeseite ohne den Zusatz „| Leitstand“ neben dem Namen.

## 0.39.0 – Unterpunkte

Menüeinträge der Module mit `parent` (Pfad des Hauptpunkts, `MenuItem.parent`, `/api/menu`): in der Sidebar eingerückt, aufgeklappt, wenn der Hauptpunkt oder ein Unterpunkt aktiv ist, Pfeil zum Auf- und Zuklappen (`NavBranch` in `Layout.tsx`, `NavEntry.children`, `flatten()`). Ohne sichtbaren Hauptpunkt normaler Eintrag. Genutzt von Artikel 0.9 (Warengruppen, Merkmale, Dienstleistungsgruppen) und Lager 0.6 (Wareneingang, Umbuchungen, Bestellvorschlag, Inventur). Dazu `core_api.user_names(session, ids)` (Anzeigenamen der Benutzer des Mandanten, z. B. „gebucht von“) und Menü-Icons `check`, `sliders`, `swap`, `tag`.

## 0.38.0 – Hauptnavigation

Kopfzeile mit Hauptbereichen (Stammdaten, Einkauf, Produktion, Warenwirtschaft, Verkauf, Finanzen, Einstellungen; Bereiche ohne Seiten ausgeblendet, unter xl nur Symbole), die Sidebar zeigt Übersicht, Favoriten und die Seiten des aktiven Bereichs (`navEntries.ts`: `useNavEntries().areas`, `activeEntry` mit dem längsten passenden Pfad, `activeArea`). `MENU_GROUPS` mit `stammdaten`, `produktion`, `warenwirtschaft` (alter Schlüssel `lager` über `MENU_GROUP_ALIASES`), `system` heißt „Einstellungen“. Ab `md` stehen Kopfzeile und Sidebar fest, nur `<main>` scrollt (beim Seitenwechsel nach oben). Kunden und Lieferanten als eigene Listen (`/kunden` ohne reine Lieferanten über `no_pure_suppliers`, `/lieferanten`; „Neu“ dort als Lieferant; `/kunden?rolle=supplier` leitet weiter; Zurück-Links über `partyList()`). Dashboard: Anpassen als Zahnrad neben der Überschrift, Zurücksetzen und Herkunftshinweis nur beim Bearbeiten (`DashboardBoard`: `heading`, `editNote`). Modul-CI-Vorlage testet gegen gleichnamige Branches. Dazu Artikel 0.8 mit „Dienstleistungen“ (`/artikel/leistungen`). Aktives hervorgehoben durch Flächen statt Linien: Hauptbereich gefüllt in Akzentfarbe, Sidebar, Tabs (`tabStyle`, `TAB_BAR` in `components/ui.tsx`) und `Segmented` getönt.

## 0.37.1

`useCan()` prüft Muster wie das Backend (`grants()` in `api/auth.ts`, Gegenstück zu `matches()` in `access/registry.py`): auch mehrstufige wie `rechnungen.erechnung.*` (entstehen beim Umzug ersetzter Module) und `*.read`; vorher blendete die Oberfläche dabei Aktionen aus. `auvo-erp migrate` meldet ersetzte Module als „ersetzt“ statt „nicht mehr installiert“.

## 0.37.0

Rechnungsformat „Standard“ am Kunden (`invoice_format = "standard"`, neuer Standardwert; das Rechnungsmodul entscheidet nach seiner Einstellung). Migration 0028 macht alle bisherigen „pdf“ (alter Standardwert) zu „standard“; „Nur PDF / Papier“ ist jetzt eine bewusste Wahl.

## 0.36.0 – Modul ersetzt Modul

Module legen andere zusammen (`replaces` im Manifest, dazu `replace_permissions`, `replace_keys`, `replace_settings`, `replace_paths`). `auvo-erp migrate` legt den Migrationsstand des alten Moduls beiseite und zieht einmalig je Mandant um: Freischaltung, Einstellungen (samt Geheimnissen), Rechte in Rollen (fein, Standard `<neu>.<alt>.…`, auch Muster), Aufgaben, Nummernkreise, Belegarten, Feldobjekte, Widgets, Favoriten; Audit-Log `module.replace`; vergebene Ziele brechen ab ohne Änderung (`modules/replace.py`, `module_installs.replaced_by`, Migration 0027). Tabellen übernimmt das neue Modul mit `migration_utils.adopt_table` (umbenennen samt Constraints, Indizes, Sequenzen, Triggern). Ein noch installiertes altes Paket wird nicht geladen („Ersetzt durch …“), Abhängigkeiten davon erfüllt das neue Modul.

## 0.35.1

Kennzahlen anderer Module im Detailkopf (`extraFigures`, `FigureItem`), `ModuleSlot` mit `fallback` (z. B. `null` im Kopf), Speichern-Knopf im Kopf mit `type="button"`. Erste Seite im neuen Aufbau: Artikel 0.6 mit Lager 0.4 (Tab „Lager“, Bestand und Verfügbar im Kopf).

## 0.35.0 – Seitenaufbau

Bausteine für alle Seiten in `@auvo/core`: Detailseiten mit stehendem Kopf (Nummer, Titel, Badges, Kennzahlen, Aktionen, „Ungespeichert“ und Speichern), Tabs mit `?tab=` (Pfeiltasten, Anzahl, Seitenspalte), Warnung vor dem Verlassen mit ungespeicherten Änderungen (`useUnsavedChanges`); Tabs anderer Module (`slotTabs`, `useSlotTabs`); Suchleiste, Filter-Chips, Seitenblättern mit Zustand in der Adresse (`useListParams`); `Badge` mit Tönen; Hinweise je Bereich (`setNotices`, `<Notices>`); Rückfragen im Leitstand-Design statt `window.confirm` (`useDialog`: confirm, prompt mit Mindestlänge, alert; Escape, Fokus im Dialog); Partnerauswahl mit Tastatur (`PartyPicker`); `HistoryCard` für Module. Kundenakte mit dem neuen Kopf, Modulseite mit dem neuen Dialog. `Input`, `Select`, `Textarea`, `Button` reichen `ref` durch.

## 0.34.0

Karten auf den Seiten anderer Module (`slotCards` in der `index.tsx`, Typ `SlotCard`, `<ModuleSlot slot="<modul>.<platz>" id={…} />` in `@auvo/core`, `components/ModuleSlot.tsx`): Plätze gehören dem Modul vor dem Punkt, nur aktive Module mit Recht, Fehler je Karte. Erster Platz: `artikel.item` (Artikel 0.5) für die Karte des Lagers.

## 0.33.0

`YearBars` zeigt negative Werte als Balken nach unten (Warnfarbe, Nulllinie), z. B. Verlust eines Monats im Widget der EÜR; nur positive Werte sehen aus wie bisher.

## 0.32.0 – Dashboard

Übersicht als Dashboard mit Widgets je Benutzer: 12-Spalten-Raster (react-grid-layout 2.4, nur mit dem Dashboard geladen), „Anpassen“ mit Ziehen, Größe an der Ecke, Tastaturknöpfen für Position und Größe, Einstellungen je Widget (Formular aus `settings`), Katalog, Entfernen; schmale Bildschirme untereinander ohne Bearbeitung. Tabelle `dashboards` (RLS, Migration 0026): Layout eines Benutzers oder Vorlage einer Rolle; `GET/PUT/DELETE /api/dashboard` (eigenes, nur Anmeldung), ohne eigenes die Vorlage der ersten Rolle (Systemrollen in Reihenfolge von `SYSTEM_ROLES`, dann eigene nach Namen), sonst die Standardauswahl des Frontends. Vorlagen unter System → Benutzer & Rechte → Dashboard-Vorlagen (`/api/dashboard/templates`, Recht `settings.manage`, Audit-Log). Widgets der Module über `dashboardWidgets` in der `index.tsx` (Typen `DashboardWidget`, `WidgetProps` in `@auvo/core`), Kern-Widgets Schnellzugriff (Favoriten), Neue Kunden & Lieferanten, Systemzustand. Beispiel-Widget im Modul „Hallo“.

## 0.31.0 – Navigation

Sidebar mit fachlichen Bereichen (Verkauf, Einkauf, Lager & Artikel, Finanzen, Weitere, System; `MENU_GROUPS` in `modules/base.py`), Module wählen ihren Bereich mit `ctx.add_menu_item(..., group=…)`, `/api/menu` liefert Bereich, Bezeichnung und Reihenfolge. Bereiche einklappbar (Zustand im Browser, Bereich der aktiven Seite öffnet sich), ganze Leiste auf Icons einklappbar. Favoriten je Benutzer und Mandant (Stern am Eintrag, oben angeheftet, höchstens 20), gespeichert in `user_preferences` (RLS, Migration 0025) über `GET/PUT /api/me/preferences/{key}` (nur bekannte Schlüssel in `PREFERENCES`, `preferences/api.py`). Alle Module mit Menüeintrag in neuer Version mit `group`.

## 0.30.1

Behoben: Tailwind durchsuchte die kopierten Frontend-Teile der Module nicht (`frontend/src/modules/*/` steht in `.gitignore`); Klassen, die nur in Modulen vorkommen (z. B. `h-[75vh]`, `xl:sticky`), fehlten im CSS. Jetzt `@source "./modules/*/"` in `index.css`.

## 0.30.0 – Partner erkennen und anlegen

`core_api.find_parties` (der Reihe nach USt-IdNr., Steuernummer nur Ziffern, IBAN, genauer Name; archivierte zählen nicht) mit `PartyMatch.by`, `core_api.create_party` (neu anlegen mit denselben Prüfregeln wie die API, gemeinsamer Teil mit `import_party` in `_save_party`), `PartyInfo.tax_number`. Grundlage für „Als Lieferant anlegen“ in Eingangsrechnungen 0.2 und den Rechnungsimport.

## 0.29.0 – Hintergrundaufgaben

Module melden mit `ctx.add_job(name, label, fn, every=…, timeout=…)` Aufgaben an (`modules/jobs.py`); der Worker führt sie neben dem Postausgang in jedem Mandanten aus, in dem das Modul aktiv ist. Letzter Lauf je Mandant in `module_jobs` (RLS, Migration 0024), Sperre je Mandant und Aufgabe (`pg_try_advisory_lock` auf fest gehaltener Verbindung), Fehler und Zeitlimit nur für den Lauf. Anzeige unter System → Module → Einstellungen (`GET /api/modules/{id}/jobs`), für Module `core_api.job_status`. Grundlage für den Rechnungsimport (Postfach abholen).

## 0.28.0 – Modellklassen prüfen

Nach dem Aktivieren prüft der Kern die Klassennamen in `core_api.Base` (Kern und aktive Module, `check_model_classes` in `modules/registry.py`): Ein Modul mit einem schon vergebenen Namen bekommt den Status „Fehler“ mit Begründung (Log, System → Module), und die Mapper werden schon beim Start eingerichtet (`configure_mappers`), damit Fehler im Log stehen statt erst als 500. Test `test_installierte_module_mit_eindeutigen_modellklassen` lädt alle installierten Module. Dazu umbenannt: `TextBlock` in Angebote 0.4.1, Aufträge 0.3.1, Rechnungen 0.8.1.

## 0.27.0 – Grundlagen E-Rechnung

`core_api.module_active(session, id)` für Haken, die nur greifen, wo ein Modul aktiv ist; `CompanyInfo` mit Telefon, Website, Geschäftsführung, Handelsregister und Bankname. Genutzt von Rechnungen 0.8 (Haken beim Festschreiben, Dateien zur Rechnung, Format und Leitweg-ID je Rechnung) für das Modul E-Rechnung (`auvo-erp-erechnung` 0.1: ZUGFeRD 2.5 im PDF/A-3, XRechnung 3.0.2, KoSIT-Validator als Benutzerdienst `auvo-erp-kosit` auf 127.0.0.1:8081).

## 0.26.0 – Kennzahlen in der Kundenakte

Karte „Kennzahlen“ oben in der Übersicht aus den Modulen (`partyStats` in der `index.tsx`, Typ `PartyStats`, Bausteine `StatTile` und `YearBars` in `@auvo/core`, `components/PartyStats.tsx`; nur aktive Module mit Recht, Fehler je Modul abgefangen, ohne Kacheln keine Karte). Modulkarten im Tab „Belege“ zeigen nur noch die Listen. Kundenformular in voller Breite, ab `xl` dreispaltig. Genutzt von Rechnungen 0.7 (Umsatz, Offenes, Überfälliges, Zahlungsverhalten 24 Monate als Median, letzte Mahnung, Umsatz je Jahr), Aufträge 0.3 und Angebote 0.4.

## 0.25.0 – Kundenakte aufgeräumt

E-Mail für Rechnungen am Kunden (`invoice_email`, Migration 0023, Formular und Akte unter „Steuer und Rechnung“, Audit-Log, `PartyInfo.invoice_email`); Rechnungen 0.7 schickt Rechnungen und Mahnungen dann nur dorthin. Akte mit Tabs Übersicht, Belege (Karten der Module, nur wenn es welche gibt), Korrespondenz (Briefe, E-Mails) und Verlauf (nur mit `audit.view`, lädt erst beim Öffnen); Tab in der Adresse (`?tab=…`), nach Brief und Mail zurück auf „Korrespondenz“. Adressen in der Akte bearbeiten (`AddressesCard.tsx`). `IconButton` in `components/ui.tsx`.

## 0.24.0 – Aufräumen für Module

`ctx.add_purge(name, label, fn)` (`modules/purge.py`): `auvo-erp purge` ruft die Löschläufe der installierten Module je Mandant auf (auch wo abgeschaltet), als Tabelleneigentümerin, je Lauf eigene Transaktion, Fehler isoliert (Lauf endet dann mit Fehlercode), Audit-Log `purge` (Kategorie `data`). `--dry-run` zählt nur (Kern-Teile übersprungen). `core_api.retention_cutoff(jahre)`: Stichtag ab Jahresende. Erster Nutzer: Bank 0.3 (Buchungen nach 8 Jahren, Frist in den Moduleinstellungen).

## 0.23.0

`core_api.has_permission(auth, recht)` für Prüfungen innerhalb einer Route (Muster gelten), z. B. Bank 0.2: IBAN beim Kunden speichern nur mit `parties.write`. Dazu Karten in der Kundenakte aus Rechnungen 0.6, Aufträge 0.2 (Filter „Nicht abgerechnet“) und Angebote 0.3; Bank 0.2 erkennt Kunden über ihre Bankverbindungen und übernimmt alte IBAN-Regeln mit Kunde per Knopf.

## 0.22.0 – Kundenakte

Karten aus Modulen in der Kundenakte (`partyCards` in der `index.tsx` eines Moduls, Typ `PartyCard` in `@auvo/core`; nur aktive Module, nur mit Recht, Fehlergrenze je Karte). Bankverbindungen der Kunden (Tabelle `party_bank_accounts`, mehrere je Kunde, IBAN geprüft, je Kunde eindeutig, Audit-Log; Karte in der Akte), für Module `PartyInfo.bank_accounts`, `parties_by_iban`, `add_party_bank_account`, IBAN-Hilfen, und `import_party(..., bank_accounts=…)` mit `warnings`. Briefe an Kunden: „Brief schreiben“ in der Akte (Ansprechpartner, Vorlage, Datum, Betreff, Text, PDF-Vorschau), Ablage als PDF (Tabelle `letters`, Dateizweck `letter`, unveränderbar), Karte „Briefe“ mit Download und „Per Mail“ (Kundenmail mit dem PDF als Anhang, `?brief=<id>`), Aufbewahrung 6 Jahre ab Jahresende (`AUVO_LETTER_YEARS`, `auvo-erp purge`). Briefvorlagen (Tabelle `letter_templates`, Platzhalter wie Kundenmails) unter System → Firma & Belege. Recht `parties.letter` (Büro/Vertrieb über `parties.*`). Migration 0022.

## 0.21.0 – Skonto beim Kunden

Kunden haben Skontosatz und -frist (`skonto_percent`, `skonto_days`, Migration 0021; beides oder nichts, leer = Standard des Rechnungsmoduls, Frist kürzer als das Zahlungsziel), in `PartyInfo` für Module, Kundenformular und Akte. Der Dolibarr-Import überschreibt die Werte nicht (nicht in `_PARTY_FIELDS`). Behoben: Prüfregeln über mehrere Felder in Moduleinstellungen (`model_validator`) führten zu einem Serverfehler; jetzt 422 für das ganze Formular (`values`), beim Lesen gilt der Standard.

## 0.20.0 – Moduleinstellungen

Module beschreiben Einstellungen je Mandant als Pydantic-Modell (`ctx.add_settings`, `modules/settings.py`; Text, Zahl, Dezimal, Ja/Nein, Auswahl, Geheimnis), Tabelle `module_settings` (RLS, Migration 0020), Geheimnisse mit `AUVO_SECRET_KEY` verschlüsselt und nie ausgegeben, Prüfung mit dem Modell und deutschen Fehlern am Feld, Audit-Log (Geheimnisse maskiert). Lesen über `core_api.module_settings`. `GET/PUT /api/modules/{id}/settings` (Recht `system.modules.manage`). Oberfläche System → Module → Einstellungen (`/system/module/<id>`), Formular aus den Angaben des Moduls. Beispielmodul „Hallo“ mit Grußwort als Einstellung.

## 0.19.0 – Module je Mandant

Installiert ist ein Modul je Server, aktiv je Mandant (Tabelle `tenant_modules`, Migration 0019; `modules/tenant.py`). Inaktive Module: Routen 404 (`require_module` über `ctx.add_router`), Menü, Rechte-Katalog, Nummernkreise, Belegarten, Vorlagen und Feldobjekte ausgeblendet, Seiten hinter `ModuleGate`; Daten bleiben. Abhängigkeiten werden nach Rückfrage mit ein- bzw. ausgeschaltet. Recht `system.modules.manage` (Zwei-Faktor), Audit-Log. `/api/auth/me` liefert `modules`. `auvo-erp migrate` pflegt `module_installs` (Version, Migrationsstand), legt den Stand entfernter Module beiseite und aktivierte beim Umstieg auf 0.19 alle laufenden Module in allen Mandanten; neu installierte sind nirgends aktiv. CLI `auvo-erp modules list|activate| deactivate|install|uninstall`. Oberfläche System → Module mit Schaltern.

## 0.18.0 – Lieferantennummern

Zweiter Nummernkreis `supplier` („Lieferantennummern“, Standard ab 100001): Partner, die beim Anlegen Lieferant sind (auch zugleich Kunde), bekommen ihre Nummer daraus, alle anderen aus `party` (`party_range()` in `tenants/numbers.py`, gilt für API und `import_party`); ein späterer Rollenwechsel ändert die Nummer nicht.

## 0.17.0 – Import-Schnittstelle

Kunden aus Altsystemen anlegen und aktualisieren (`core_api.import_party`, erkannt an `dolibarr_id` an Kunden und Ansprechpartnern, Migration 0018), eigene Felder bei Bedarf anlegen (`ensure_field_definition`), Nummernkreis hinter alte Nummern legen (`reserve_numbers`), abgelehnte Datensätze als `ImportRejected` mit deutschen Gründen. Behoben: Bei abgelaufener Sitzung blieb die App bei „Lädt …“ statt zur Anmeldung zu gehen (`qc.clear()` während der laufenden Abfrage `/api/auth/me`).

## 0.16.0

Vorlage „Brief mit Tabelle“ für Module (`core_api.table_document_template`, `TableColumn`: freie Spalten, Zeilenschleife, Summenzeilen, Absätze danach, GiroCode), z. B. für Mahnungen.

## 0.15.0 – Grundlagen für Rechnungen

`PartyInfo` mit Zahlungsziel, Rechnungsformat und Leitweg-ID; Belegpositionen mit negativen Beträgen (symmetrisch gerundet, Rabatt mit Vorzeichen, `formatSignedMoney`); Modulrechte mit Zwei-Faktor-Pflicht (`ctx.add_permission(..., mfa=True)`, `MODULE_MFA_PERMISSIONS` in `auth/mfa.py`); Vorlage mit Absätzen nach den Summen und GiroCode (`after_sums`, `girocode`).

## 0.14.0 – Belegpositionen

Gemeinsame Rechenregeln für Belege mit Positionen (`core_api.compute_totals`, brutto, Rabatt je Position und gesamt, Steuer je Satz, Kleinunternehmer), Zeilen und Summen für Vorlagen (`line_values`, `LINE_ROWS`, `LINE_VARIABLES`), mitgelieferte Vorlage mit Positionen (`line_document_template`, auch ohne Preise für Lieferscheine); im Frontend Positionseditor, Summenblock und Vorschau der Summen in `@auvo/core`; Vorlage mit eigener Anschrift (`recipient`, z. B. Lieferanschrift). Genutzt von Angebote (ab 0.2.0) und Aufträge.

## 0.13.1

Belegarten aus Modulen mit Vorlage, die im Code erzeugt wird (`ctx.add_document_kind(..., default_template=<Funktion>)`).

## 0.13.0 – Modulobjekte

Eigene Felder an Objekten aus Modulen (`ctx.add_field_entity`, `core_api.check_custom_fields`, `searchable_custom_fields`, Bausteine in `@auvo/core`). Bilder aus Modulen (Dateizweck `image`, Migration 0017, `core_api.image_type`, `delete_file`). Anmeldungen abgeschalteter Module verschwinden beim Start.

## 0.12.1 – Navigation

Menü „System“ zusammengefasst und einklappbar: Benutzer & Rechte (Tabs Benutzer, Gruppen, Rollen & Rechte), Firma & Belege (Firmendaten, Dokumentvorlagen, Nummernkreise), E-Mail, Eigene Felder, Module, Protokoll. `PageTabs` und `FieldAction` auch für Module in `@auvo/core`. Felder und Knöpfe in Formularzeilen bündig.

## 0.12.0 – Belege

Firmendaten je Mandant (Anschrift, Steuernummer, USt-IdNr., Handelsregister, Bankverbindung mit IBAN-Prüfung, Kleinunternehmer mit Hinweistext, Logo), System → Firmendaten. Dokumentvorlagen je Belegart (.odt hochladen, Standard setzen, archivieren, Prüfung auf unbekannte Platzhalter, mitgelieferte Vorlage herunterladen, PDF-Vorschau mit Platzhalternamen), System → Dokumentvorlagen. ODT-Renderer kompatibel zu Dolibarr (Platzhalter, Zeilenschleifen, Kopf-/Fußzeilen, zerteilte Platzhalter), Logo und GiroCode (EPC-QR) über benannte Bilder, PDF/A-3 per LibreOffice. Belegart „Brief an Kunden“ im Kern mit Standardvorlage nach DIN 5008; Module über `ctx.add_document_kind()` und `core_api.render_document()`. Dateizwecke `template` und `logo` (Migration 0016).

## 0.11.0 – Modulplattform

Migrationen je Modul als eigener Alembic-Zweig, `auvo-erp migrate` (Kern und alle installierten Module, Kern-Migrationen im Paket). Kern-Schnittstelle `auvo_erp.core_api` (Kunden lesen und suchen, Nummern, Dateien mit Zweck „document“, Mail mit Anhängen, Audit). Nummernkreise mit Format (`R{jahr}{nr:05}`, Zähler läuft über Jahre weiter), Startwert bis zur ersten Vergabe änderbar, Kreise der Module über `ctx.add_number_range()`; Oberfläche System → Nummernkreise, Recht `settings.manage` (Zwei-Faktor-Pflicht). Frontend-Teile der Module (`AuvoModule.frontend`, `@auvo/core`, `auvo-erp modules frontend`), Beispielmodul „Hallo“ mit eigener Seite. pytest-Plugin `auvo_erp.testing` und Extra `auvo-erp-core[test]`, CI-Vorlage für Modul-Repositories, Anleitung `docs/module.md`.

## 0.10.4 – Restpunkte

Audit-Log: anfügen nur in den gebundenen Mandanten, ohne Bindung (Anmeldung, CLI) frei (Migration 0013). Formulare übernehmen geladene Daten nicht mehr per `useEffect`: Sie werden erst mit fertigen Daten gerendert, ungespeicherte Eingaben bleiben beim Neuladen im Hintergrund erhalten (vorher überschrieben); oxlint-Regel `set-state-in-effect` wieder an; 28 Frontend-Tests.

## 0.10.3 – Sicherheitsprüfung A8

CI auf GitHub (Backend mit PostgreSQL, Frontend), Actions auf Commits festgelegt, Dependabot; oxlint (React-Hooks, jsx-a11y) und Vitest (22 Tests für `http.ts`, Formularbausteine, eigene Felder, Anmelden, Kundenformular); Seiten werden nachgeladen (Hauptdatei 41 KB statt 530 KB, Bibliotheken getrennt); Fehlermeldungen an Formularfeldern für Screenreader verknüpft.

## 0.10.2 – Sicherheitsprüfung A4, A7

Getrennte Datenbankrollen: `auvo` (Eigentümerin, Migrationen und Aufräumen), `auvo_app` (Laufzeit ohne Eigentümerschaft, Audit-Log nur lesen und anfügen), `auvo_test` (nur Testdatenbank); Einrichtung mit `deploy/setup-db-roles.sh`. Audit-Log: Die Ausnahme `auvo.audit_purge` (alle Mandanten sichtbar) gilt nicht für `auvo_app` (Migration 0012).

## 0.10.1 – Sicherheitsprüfung A3/A5/A7

uvicorn ohne Vertrauen in `X-Forwarded-For` (`--no-proxy-headers`), Drosseln mit begrenztem Speicher (`auth/throttle.py`); Links für ein neues Passwort 60 Minuten gültig (Einladungen weiter 7 Tage), Token im Fragment (`/aktivieren#…`) und im Anfragekörper statt im Pfad, `Referrer-Policy: no-referrer` und weitere Sicherheitsheader; gesperrte Konten antworten wie falsches Passwort; RLS-Wächtertest und `migration_utils.py`; Länge eigener Felder höchstens 10.000 Zeichen.

## 0.10.0

Mails an Kunden aus der Kundenakte: Empfänger aus Firma und Ansprechpartnern oder frei, Kopie, Blindkopie an mich (Standard), Konto je Zweck, Anhänge (zusammen 20 MB, keine ausführbaren Dateien) per Auswahl oder Ziehen; Karte „E-Mails“ in der Akte mit Text und Anhängen zum Herunterladen. Kundenvorlagen mit Platzhaltern (Anrede aus Ansprechpartner, Firma, Kundennummer, mein Name) unter System → E-Mail. Dateiablage `files` (verschlüsselt in PostgreSQL). Aufbewahrung externer Mails 6 Jahre ab Ende des Kalenderjahres. Recht `parties.mail` (Büro/Vertrieb über `parties.*`), Lesen mit `parties.read`.

## 0.9.1 – Sicherheitsprüfung A1/A2

Bestehende Konten werden eingeladen statt still aufgenommen (annehmen/ablehnen unter „Mein Konto“, 14 Tage, Zurückziehen durch die Verwaltung, Mail „Einladung (bestehendes Konto)“); Passwort, E-Mail und Zwei-Faktor eines Kontos, das auch anderen Mandanten gehört, ändert nur, wer überall Admin ist; keine Zugangsänderungen an Benutzern mit mehr Rechten; Zwei-Faktor-Pflicht für alle Verwaltungsrechte. Oberfläche erklärt gesperrte Aktionen.

## 0.9.0

Mailversand über eigenen SMTP-Server: Mailkonten je Zweck (Systemmails, Allgemein, Rechnungen, Angebote; Rückfall auf Allgemein), Passwort verschlüsselt, Testmail; Vorlagen (Einladung, neues Passwort, Sicherheitshinweis) je Mandant anpassbar mit Vorschau, Sandbox; Postausgang in PostgreSQL mit Worker-Dienst, Wiederholungen, erneut senden/abbrechen; Archiv extern 6 Jahre, intern 12 Monate (`auvo-erp purge`). Einladung und Passwort-Link per Mail, „Passwort vergessen?“ auf der Anmeldeseite, Hinweismails bei Passwort-, Zwei-Faktor- und Rollenänderung. `AUVO_PUBLIC_URL` für Links. Recht `mail.manage`. Oberfläche: System → E-Mail.

## 0.8.0

Audit-Log je Mandant, unveränderbar: Anmeldungen (auch Fehlversuche, Sperren, Zwei-Faktor), Benutzer, Rollen, Gruppen, Rollenvergabe (mit Diff), CLI-Aufrufe, und automatisch alle Änderungen an Kunden, Ansprechpartnern, Adressen und eigenen Feldern mit Alt/Neu. Aufbewahrung 12 Monate (Anmeldungen) bzw. 10 Jahre, Aufräumen per `auvo-erp audit purge` und täglichem systemd-Timer. Oberfläche: System → Protokoll mit Filter und Suche, Verlauf in Kundenakte und Benutzer. Recht `audit.view`.

## 0.7.0

Zwei-Faktor-Anmeldung mit TOTP (Authenticator-App, QR-Code vom Server), Pflicht für Administratoren (Einrichtung nach der Anmeldung erzwungen), für alle anderen freiwillig; Geheimnis verschlüsselt mit `AUVO_SECRET_KEY`, jeder Code nur einmal gültig, 5 falsche Codes beenden die Sitzung; 10 Wiederherstellungscodes (nur als Hash, neu erzeugbar); Zurücksetzen durch die Verwaltung und per CLI `auvo-erp user reset-mfa`; Übersicht der eigenen angemeldeten Geräte mit Beenden. Oberfläche: Code-Eingabe, Einrichtung, Mein Konto.

## 0.6.0

Rollen, Gruppen und Rechte je Mandant: Rechtekatalog aus Kern und Modulen mit Mustern, Systemrollen Administrator, Büro/Vertrieb, Produktion, Buchhaltung/Steuerberater, Nur lesen (anpassbar, nicht löschbar; Administrator fest), eigene Rollen, Gruppen mit Rollen, Prüfung an jeder Route, Schutz vor Rechteausweitung und vor dem Verlust des letzten Administrators, Menü nach Rechten gefiltert, Modul-IDs des Kerns gesperrt. Oberfläche: System → Rollen & Rechte (Matrix), Gruppen, Rollen am Benutzer.

## 0.5.0

Anmeldung und Benutzer: E-Mail + Passwort (Argon2id), Sitzung im Cookie (HttpOnly, SameSite=Strict, Token nur als Hash gespeichert), 12 h Inaktivität bzw. 14 Tage mit „Angemeldet bleiben“, wachsende Sperre nach 5 Fehlversuchen, Drossel je IP, CSRF-Header, Mandantenwechsel, Passwort ändern (meldet andere Geräte ab), Einladung und Passwort-Reset per Einmal-Link (7 Tage, wird angezeigt statt gemailt), Benutzerverwaltung je Mandant (einladen, sperren, Sitzungen beenden), CLI `auvo-erp user create-admin|set-password|unlock|list`. Alle Routen geschützt. Oberfläche: Anmelden, Einladung annehmen, Benutzermenü, Mein Konto, System → Benutzer.

## 0.4.0

Mandanten: Tabelle `tenants`, `tenant_id` in allen Kerntabellen, Row-Level Security (FORCE), Mandant je Transaktion über `app.tenant_id`, Nummernkreise je Mandant (`number_ranges`, ersetzt `party_number_seq`), Kundennummer und Feldschlüssel je Mandant eindeutig, CLI `auvo-erp tenant …`. Bestandsdaten liegen im Mandanten `standard`.

## 0.3.0

Eigene Felder für Kunden und Ansprechpartner: Tabelle `field_definitions` (Schlüssel und Typ unveränderlich, Archivieren statt Löschen), 14 Feldtypen von Text bis Mehrfachauswahl, Prüfung im Backend mit deutschen Fehlern an `custom.<schlüssel>`, PATCH je Schlüssel (`null` entfernt), Pflichtfelder gelten beim Anlegen und gegen Leeren, Standardwerte, durchsuchbare Felder in der Kundensuche, Datenschutz-Angaben (Zweck, Rechtsgrundlage, Löschregel als Freitext; Art. 9 gesperrt). Oberfläche: Verwaltung unter `/system/felder`, Karten je Gruppe in Kundenformular und Akte, Ansprechpartner bearbeitbar.

## 0.2.0

Kundenstamm im Kern: Firmen, Einzelunternehmer, Privatpersonen; Rollen Kunde/Lieferant/ Interessent; Ansprechpartner (genau ein Hauptansprechpartner), Adressen (je Art eine Standardadresse); Nummern ab 10001 oder frei (für Dolibarr-Import); Suche, Archivieren; Oberfläche unter `/kunden`. Spalte `custom` (JSONB) für eigene Felder vorbereitet.

## 0.1.0

Modulsystem (Entry Points, Abhängigkeiten, Zyklen, Fehlerisolation), System-Endpunkte, Frontend-Grundgerüst im Leitstand-Design mit Navigation aus `/api/menu`.
