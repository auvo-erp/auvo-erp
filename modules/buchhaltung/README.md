# AuVo ERP – Modul Buchhaltung

Buchhaltung für [AuVo ERP](../../README.md): Kontenrahmen SKR03 mit
Zuordnung zur Einnahmenüberschussrechnung (EÜR) und die Anlage EÜR nach dem Zuflussprinzip
(§ 4 Abs. 3, § 11 EStG) aus den Zahlungen der anderen Module.

> **Stand:** in Entwicklung (0.x). Änderungen ab 0.41:
> [`CHANGELOG.md`](../../CHANGELOG.md) des Repositorys, frühere Versionen des Moduls:
> [`CHANGELOG.md`](CHANGELOG.md).

Ersetzt seit 0.1 die Module **Konten** (`auvo-erp-konten` 0.1.1) und **EÜR** (`auvo-erp-eur`
0.2.0). `auvo-erp migrate` zieht alles um: Tabellen, Freischaltung, Einstellungen, Rechte in den
Rollen, Belegart „EÜR-Bericht“ samt Vorlagen, Dashboard-Widget und Favoriten.

## Umfang (0.1)

In der Sidebar unter Finanzen: „EÜR“ und darunter „Konten“ (seit 0.2, Kern 0.39).

### Konten (`/buchhaltung/konten`)

- **Kontenrahmen SKR03, Auswahl für die EÜR:** 123 Konten, jedes mit einem von 47 EÜR-Codes
  (Betriebseinnahmen, Betriebsausgaben, nicht gewinnwirksam, Entnahmen und Einlagen).
  Zuordnung aus dem Dolibarr-Modul AuVo EÜR 1.2, Bezeichnungen aus dem deutschen Kontenplan
  von Dolibarr (`llx_accounting_account_de.sql`), beide GPL-3.0.
- **Je Mandant:** Bezeichnung und EÜR-Code eines Kontos anpassen (zurücksetzbar), Konten
  ausblenden (bestehende Kontierungen bleiben gültig), eigene Konten anlegen. Änderungen im
  Audit-Log.
- **Seite** mit Suchleiste, Filter nach Bereich, angepasste und ausgeblendete Konten.

### EÜR (`/buchhaltung`)

- **Quellen:** Zahlungen zu Rechnungen (Modul Rechnungen ab 0.9), zu Eingangsrechnungen (ab
  0.11) und Bankbuchungen ohne Beleg (Bank ab 0.7). Alle drei sind optional; fehlt eines,
  meldet die Prüfung „Quellen“ es. Dazu kommen Umsatz und Gebühren aus dem Modul Märkte
  (seit 0.81), wenn es aktiv ist. Die EÜR-Codes der Konten bestimmen die Zeilen.
- **Rechenregeln:** Jede Zahlung wird anteilig auf den Beleg verteilt, Netto auf den Code des
  Kontos, Umsatzsteuer in Zeile 17, Vorsteuer in Zeile 58 (auch beim Kauf von
  Anlagevermögen). Skonto, Ausbuchungen, Verrechnungen und Umbuchungen bewegen kein Geld und
  zählen nicht. Bewirtung 70/30, nicht abziehbare Geschenke und Arbeitszimmer brutto.
  Entnahmen und Einlagen in Zeile 107/108.
- **Kleinunternehmer:** Einnahmen nach dem Kennzeichen der Rechnung (brutto in Zeile 12),
  bei übernommenen Altbelegen ohne Umsatzsteuer nach der Einstellung für das Rechnungsjahr,
  Ausgaben und Bankbuchungen nach der Einstellung „Kleinunternehmer in den Jahren“ (brutto,
  ohne Vorsteuer).
- **Ohne Umsatzsteuer (seit 0.96):** Erlöskonto nach dem Fall der Rechnung: EU 8125 (Ware) und 8336
  (Leistung), Drittland 8120 und 8338, § 13b UStG 8337, sonst steuerfrei 8100; alle in Zeile 16.
- **Formular 2026** (Zeilen und Summen bis Zeile 98, Entnahmen und Einlagen). Für ein Jahr
  ohne eigenes Formular gilt das nächstliegende mit Hinweis.
- **Jahreswerte von Hand** (Pauschalen, Korrekturen der Gewinnermittlung), mit Audit-Log;
  sie zählen nur für das ganze Jahr. Ein Zeitraum innerhalb des Jahres zeigt einen
  Zwischenstand.
- **Prüfungen:** Kontenzuordnung (C0), Kassenabstimmung (C1), nicht zugeordnete Beträge (C2),
  offene Bankbuchungen (C4), GWG über 800 € (C6), Anlagenkauf fehlt im Verzeichnis (C7),
  Kleinunternehmer-Einstellung (C9), Formular des Jahres (C11), Quellen (C12), Autokosten
  neben der Kilometerpauschale (C14), Verkäufe der Märkte
  vollständig (C15). Mit Fehlern ist die Auswertung vorläufig.
- **Drill-down** von der Zeile bis zur einzelnen Zahlung mit Link zum Beleg.
- **Ausgabe:** PDF (Belegart „EÜR-Bericht“, Vorlage anpassbar), CSV der Zeilen und der
  Einzelposten.
- **Abschluss:** Das abgegebene Jahr wird mit PDF (Dateiablage) und Stand der Zeilen
  festgehalten; spätere Abweichungen zeigt die Seite an.
- **Dashboard:** Widget „Gewinn im laufenden Jahr“ mit Zwischenstand vom 1.1. bis heute (ohne
  Jahreswerte von Hand), Einnahmen, Ausgaben, Vergleich mit dem Vorjahreszeitraum, Gewinn je
  Monat (Verluste nach unten) und Hinweis, wenn die Auswertung vorläufig ist.

Übertragen aus dem Dolibarr-Modul AuVo EÜR. Das Formular beruht auf der Arbeit von Michael
Plas (Michi91). Quelle 2026: BMF, Vordruck „Anlage EÜR 2026“ (BMF-Schreiben vom 01.09.2026,
IV C 6 - S 2142/00024/010/001) und Anleitung Version 2.5.1.1.

### Anlagenverzeichnis (`/buchhaltung/anlagen`, seit 0.64)

- Anlagegüter mit Kaufdatum, Kosten und Nutzungsdauer (§ 4 Abs. 3 Satz 5 EStG). Kosten im
  Kleinunternehmer-Jahr brutto, sonst netto. Käufe auf Anlagekonten (`N_AV_KAUF`) aus den
  Eingangsrechnungen werden vorgeschlagen.
- **Abschreibung** wird gerechnet, nicht gespeichert: linear (ab dem Monat der Anschaffung),
  degressiv (§ 7 Abs. 2 EStG, höchster Satz, automatischer Wechsel zur linearen AfA), Computer und
  Software im ersten Jahr (BMF 22.02.2022), Sonderabschreibung nach § 7g Abs. 5 EStG von Hand.
- **Ältere Anlagegüter:** Übernahme mit Buchwert zum 1.1. eines Jahres, davor rechnet AuVo nichts.
- **Abgang** (verkauft, entsorgt, entnommen) mit Restbuchwert. Der Verkaufspreis ist eine eigene
  Einnahme (Zeile 19).
- **EÜR:** AfA (Zeilen 33, 34), Sonderabschreibung (35) und Restbuchwerte (39) kommen aus dem
  Verzeichnis, nur für das ganze Jahr. Prüfungen: Kauf fehlt im Verzeichnis (C7), AfA doppelt
  erfasst (C13).
- **Anlage AVEÜR** im PDF der EÜR und in der Ausfüllhilfe, CSV des Verzeichnisses.
- Nicht enthalten: Grundstücke, häusliches Arbeitszimmer, Sammelposten, Finanzanlagen,
  Investitionsabzugsbetrag (von Hand als Jahreswert).

### Fahrtenliste (`/buchhaltung/fahrten`, seit 0.67)

- Betriebliche Fahrten mit dem **privaten** Auto: Datum, Ziel, Zweck, Kilometer (einfache Strecke mit
  Rückweg oder ganze Fahrt), auf Wunsch Kunde oder Lieferant. Bekannte Ziele füllen das Formular aus.
- **0,30 € je gefahrenem Kilometer** (§ 9 Abs. 1 Satz 3 Nr. 4a EStG) auf den Code `A_FREMDFZG`,
  Zeile 72 der EÜR. Jede Fahrt ist ein Einzelposten mit Datum und zählt auch im Zwischenstand.
- Prüfung C14: Mit der Pauschale sind Sprit, Versicherung und Reparaturen abgegolten; stehen daneben
  Autokosten in der EÜR, kommt ein Hinweis. Parkgebühren zählen zusätzlich als Reisekosten.
- Ist die EÜR des Jahres abgeschlossen, verlangt jede Änderung eine Bestätigung
  (`confirm_closed=true`). Alle Änderungen stehen im Audit-Log.
- **Ausgabe:** Jahresliste als PDF (Belegart „Fahrtenliste“, Vorlage anpassbar) und CSV.
- Nicht enthalten: Entfernungspauschale zur eigenen Betriebsstätte, Verpflegungspauschalen, andere
  Fahrzeuge (0,20 €), Fahrtenbuch mit Kilometerständen für Firmenwagen.

### Jahresabschluss (`/buchhaltung/jahresabschluss`, seit 0.69)

- **Liste je Steuerjahr:** jeder Punkt ist erledigt, offen oder ein Hinweis und führt zur passenden
  Seite. Bank, Rechnungen, Eingangsrechnungen und Aufträge fragt AuVo über deren `public` ab, wenn
  die Module aktiv sind. Punkte, die AuVo nicht erkennen kann, hakt man selbst ab.
- **Zehn-Tage-Regel** (§ 11 EStG): regelmäßige Ausgaben vom 22.12. bis 10.1. werden gezeigt. AuVo
  verschiebt nichts; Korrekturen kommen als Jahreswert in beide Jahre.
- **Rechner** schreiben Jahreswerte mit Rechenweg in der Notiz (Spalte `helper`). Erneutes Speichern
  ersetzt sie, von Hand eingetragene Jahreswerte bleiben.
  - Telefon und Internet: Betrag im Monat × Monate × betrieblicher Anteil → `A_TELEKOM`.
  - Räume (BMF-Schreiben vom 15.08.2023): Werkstatt oder Lager nach Fläche → `A_RAUM`; Büro als
    Jahrespauschale oder nach Fläche → `A_ARBZI`, als Tagespauschale → `A_HOMEOFFICE`.
- **Kleinunternehmer:** bezahlter Umsatz des Jahres gegen 25.000 € (§ 19 UStG).
- Nicht enthalten: automatische Buchungen, Prüfung der Voraussetzungen, Steuerberatung.

### Ausfüllhilfe ELSTER (`/buchhaltung/ausfuellhilfe`, seit 0.64)

Alle Zeilen der Anlagen EÜR und AVEÜR in der Reihenfolge des Vordrucks, zum Kopieren und Abhaken
(Haken nur im Browser; ändert sich ein Wert, fällt er weg). AuVo überträgt nichts an ELSTER.

### Umsatzsteuer-Voranmeldung (`/buchhaltung/voranmeldung`, seit 0.94)

- **Festlegungen** je Jahr, gelten weiter bis zur nächsten: Ist- oder Soll-Versteuerung (ohne
  Vorgabe), monatlich, vierteljährlich oder befreit, Dauerfristverlängerung, Sondervorauszahlung
  (Vorschlag: ein Elftel des Vorjahres). Nach der ersten Abgabe eines Jahres stehen Versteuerung und
  Zeitraum fest.
- **Umsätze:** bei Ist am Zahltag, bei Soll am Ende der Leistung, Anzahlungen in beiden Fällen am
  Zahltag. Skonto, Ausfälle (Kennzahl 50), Storno und Rechnungskorrekturen mindern in ihrem Zeitraum.
  Ersetzt eine neue Rechnung die stornierte für dieselbe Leistung, zählt beides am Leistungstag.
  Welche Art gilt, richtet sich nach dem Jahr der Leistung.
- **Ohne Umsatzsteuer (seit 0.96)** nach dem Fall der Rechnung: EU 41 (Ware) und 21 (Leistung), Drittland
  43 und 45, § 13b UStG 60, sonst steuerfrei 48. Umsätze mit Unternehmen in der EU zählen unabhängig von
  Zahlung und Versteuerungsart (§ 18b UStG): Leistungen am Leistungstag, Waren mit der Rechnung,
  spätestens am Ende des Folgemonats; Abschläge erst mit der Schlussrechnung.
- **Vorsteuer** (Kennzahl 66), sobald Leistung und Rechnung vorliegen, unabhängig von der Zahlung;
  nicht für private und nicht abziehbare Ausgaben.
- **Steuerschuld des Betriebs (seit 0.97)** nach der Angabe an der Eingangsrechnung: Waren aus der EU 89
  und 93 (Vorsteuer 61), Leistungen aus der EU 46/47, Leistungen aus dem Drittland und § 13b im Inland
  84/85 (Vorsteuer 67), Einfuhrumsatzsteuer 62. Leistungen aus der EU zählen mit der Leistung, die übrigen
  mit der Rechnung, spätestens am Ende des Folgemonats; Vorauszahlungen auf Leistungen am Zahltag.
- **Bankbuchungen ohne Beleg** nach Konto und Steuersatz, **Märkte** mit den Verkäufen je Tag.
- **Kleinunternehmer:** keine Voranmeldung nötig, außer für Waren aus der EU und
  Leistungen nach § 13b UStG (Steuer ohne Vorsteuer). Umsätze stehen
  dann in Kennzahl 48.
- **Vordruck 2027** (Zeilen 13 bis 52). Grundlagen in vollen Euro, die Steuer zu 19 % und 7 % rechnet
  AuVo wie ELSTER daraus. Andere Jahre nutzen den nächstliegenden Vordruck mit Hinweis.
- **Einträge von Hand** je Zeile, z. B. Entnahmen, steuerfreie Umsätze.
- **Prüfungen:** Umsätze ohne Umsatzsteuer (Grund unbekannt), Rechnungen aus dem Ausland ohne Steuer
  und ohne Angabe dazu, ausländische Umsatzsteuer, Zeilen aus Belegen und von Hand zugleich,
  offene Bankbuchungen (jeweils vorläufig), Entwürfe, Märkte, Quellen, Vordruck, Wechsel aus der
  Kleinunternehmerregelung.
- **Abgabe** festhalten mit PDF (Belegart „Umsatzsteuer-Voranmeldung“) und Stand der Kennzahlen.
  Spätere Abweichungen zeigt die Seite für die berichtigte Voranmeldung.
- Nicht enthalten: Übermittlung an ELSTER, Umsatzsteuer-Jahreserklärung,
  Antrag auf Dauerfristverlängerung, Differenzbesteuerung.

### Zusammenfassende Meldung (seit 0.98, auf der Seite „Voranmeldung“)

- **Umsätze mit Unternehmen in der EU** je USt-IdNr. in vollen Euro, getrennt nach Lieferung (L) und sonstiger
  Leistung (S), zum Übertragen in das Portal des BZSt oder Mein ELSTER. Die Karte erscheint nur, wenn es
  solche Umsätze gibt. Tage wie in der Voranmeldung, USt-IdNr. laut Rechnung.
- **Zeitraum** aus den Belegen: Vierteljahr; liegen die Lieferungen im Vierteljahr oder in einem der vier davor
  über 50.000 €, der Monat. Leistungen stehen dann im letzten Monat des Vierteljahrs. Frist ist der 25. des
  Folgemonats, ohne Dauerfristverlängerung.
- **Abgabe** festhalten wie bei der Voranmeldung, aber ohne PDF. Fehlt eine USt-IdNr. oder passt sie nicht,
  geht das erst nach der Korrektur. Kleinunternehmer melden nicht (§ 18a Abs. 4 UStG).
- Nicht enthalten: Übermittlung, Importdatei für das Portal, Dreiecksgeschäfte.

### Gemeinsam

- **Einstellungen** (Einstellungen → Module → Buchhaltung): Kontenrahmen, Standardkonto Einkauf
  (3400), Erlöskonto (8400), Erlöskonto Kleinunternehmer (8195), Kleinunternehmer in den
  Jahren.
- **Rechte:** `buchhaltung.konten.read`, `buchhaltung.konten.manage`, `buchhaltung.eur.read`,
  `buchhaltung.eur.manage`, `buchhaltung.ustva.read`, `buchhaltung.ustva.manage` (Verwalten jeweils mit Zwei-Faktor). Beim Umzug werden `konten.*`
  und `eur.*` in den Rollen zu diesen Rechten.
- **Für andere Module** (`auvo_erp_buchhaltung.public`): `accounts`, `search_accounts`,
  `get_account`, `validate_account`, `default_account`, `EUR_CODES`. Konten werden dort als
  Kontonummer (Text) gespeichert; das Modul Buchhaltung bleibt für sie optional
  (Eingangsrechnungen ab 0.11, Artikel ab 0.7, Bank ab 0.7).

## Installation und Tests

Das Modul gehört zu [AuVo ERP](../../README.md) und wird mit dem Workspace installiert
(`uv sync` im Wurzelordner, siehe [`docs/entwicklung.md`](../../docs/entwicklung.md)). Danach
unter Einstellungen → Module je Mandant einschalten und den Rollen die Rechte geben.

Wer die früheren Module Konten und EÜR nutzte, hat die Buchhaltung nach `auvo-erp migrate` dort
aktiv, wo eines der beiden aktiv war (`replaces`).

```bash
cd backend
uv run pytest ../modules/buchhaltung/tests     # eigener Lauf je Modul, Testdatenbank wie im Kern
```

## Für Entwickler

Es gelten die Regeln aus [`docs/entwicklung.md`](../../docs/entwicklung.md) und [`docs/module.md`](../../docs/module.md) des Repositorys.

- Nur `auvo_erp.core_api`, `auvo_erp.modules`, die `public`-Schnittstellen der anderen Module
  und im Frontend `@auvo/core` verwenden. Rechnungen, Eingangsrechnungen und Bank sind
  optional (`eur/links.py`: `try: import`, Funktion vorhanden, `core_api.module_active`).
- **Aufbau:** `anlagen/` (Verzeichnis, `calc.py` rechnet ohne Datenbank, Zeilen der AVEÜR je
  Formularjahr in `eur/forms.py`), `konten/` (Kontenrahmen, API `/api/buchhaltung/konten`), `eur/` (Auswertung,
  API `/api/buchhaltung/eur`), gemeinsam `public.py` (Schnittstelle für andere Module),
  `settings.py` (ein Modell für beide Teile), `migrations/`. Frontend: `konten/`, `eur/`,
  Tabs in `tabs.ts`, Routen und Widget in `index.tsx`.
- **Herkunft (0.1):** Zusammengelegt aus Konten 0.1.1 und EÜR 0.2.0 über „Modul ersetzt
  Modul“ (Kern 0.36). Tabellen umbenannt (`kt_accounts` → `bh_accounts`, `eur_*` →
  `bh_eur_*`, Migration b001 mit `adopt_table`). Die Objekttypen im Audit-Log
  (`konten.account`, `eur.manual`, `eur.closing`) bleiben, damit der alte Verlauf sichtbar
  bleibt. Rechte: Standard des Kerns (`buchhaltung.konten.*`, `buchhaltung.eur.*`), Belegart
  und Widget `buchhaltung.bericht` und `buchhaltung.gewinn`, Einstellungen mit gleichen Namen.
- **Kontenrahmen im Code** (`konten/chart.py`): Standardkonten und EÜR-Codes sind Daten im
  Code. Tabelle `bh_accounts` (Modell `LedgerAccount`) enthält nur Abweichungen je Mandant:
  Anpassung eines Standardkontos (`label`/`eur_code` = None heißt wie im Kontenrahmen,
  `hidden`) oder eigenes Konto (`own`, Bezeichnung und Code Pflicht). Eine Anpassung, die
  nichts mehr ändert, wird gelöscht. `chart.py` stammt aus `sql/data_auvoeur.sql`
  (`auvo-erp/dolibarr-auvo-eur`) und Dolibarrs `llx_accounting_account_de.sql`; bei Änderungen
  beide Quellen nennen. SKR04 ist vorbereitet (`CHARTS`, Einstellung `chart`).
- **Andere Module** speichern Kontonummern als Text und nutzen nur `public.py`. Ausgeblendete
  Konten bleiben gültig (`get_account`, `validate_account`), werden aber nicht mehr angeboten
  (`search_accounts`).
- **EÜR speichert nichts außer Jahreswerten und Abschlüssen.** `eur/compute.py` rechnet jedes
  Mal aus `cash_payments` (Rechnungen, Eingangsrechnungen) und `account_bookings` (Bank) neu.
  Beträge je Code stehen in der Richtung des Codes (Ausgaben positiv, `direction`), nicht
  Zugeordnetes auf `NZ_IN`/`NZ_OUT`.
- **Voranmeldung** (`ustva/`, API `/api/buchhaltung/ustva`): speichert nur Festlegungen, Einträge von
  Hand und Abgaben (`bh_vat_*`). Wann ein Betrag zählt, entscheiden `vat_events` in Rechnungen und
  Eingangsrechnungen; `ustva/compute.py` ordnet nur Kennzahlen zu. Was keine hat (`UNCLEAR`), muss als
  Fehler in den Prüfungen stehen, nie still fehlen. Zeiträume wie in ELSTER: 1 bis 12, 41 bis 44.
  Neuer Vordruck: neues `Form` in `ustva/forms.py`.
- **Zusammenfassende Meldung** (`ustva/ec.py`, API `…/ustva/ec`): rechnet aus denselben `vat_events` mit
  `tax_case == "eu"`; gespeichert werden nur Abgaben (`bh_ec_filings`).
- **Formulare je Jahr** in `eur/forms.py` (`FORMS`). Codes behalten ihre Namen über die Jahre.
  Neues Jahr: neues `Form` aus dem amtlichen Vordruck und der Anleitung (Quelle mit
  BMF-Schreiben in `source`), alte Formulare bleiben.
  Summenzeilen werden in Zeilenfolge gerechnet, eine Summe darf nur frühere Zeilen enthalten.
- Abschlüsse (`bh_eur_closings`) sind unveränderbar; ein neuer Abschluss desselben Jahres löst
  den alten ab. Das PDF liegt in der Dateiablage (Zweck „document“).
- Migrationen in `src/auvo_erp_buchhaltung/migrations` (Revisionen `bNNN_…`, Zweig
  `buchhaltung`).
- Tests: Bank wird mit `fake_bank` nachgebildet (`links.bank` ersetzt), das Prüfmodul in
  `tests/conftest.py` ruft `public` über Routen auf.

## Offen

- SKR04; Kontenrahmen wechseln (erst, wenn ein Mandant ihn braucht).
- 10-Tage-Regel für Umsatzsteuer-Zahlungen um den Jahreswechsel (§ 11 Abs. 1 Satz 2 EStG),
  erst für Betriebe, die nicht Kleinunternehmer sind.
- Prüfungen C3, C5, C8, C10 aus der Dolibarr-Vorlage: entfallen derzeit, weil die Quellen das
  ausschließen (nur EUR, ein Code je Konto, nur SKR03).
- Anlagenverzeichnis mit AfA-Berechnung statt Jahreswert von Hand; Formular 2027.
- Später: doppelte Buchführung mit DATEV-Export als eigenes,
  optionales Modul.
- Voranmeldung: Dreiecksgeschäfte, neue Fahrzeuge und Umsatzsteuerlager nur von Hand.

## Lizenz

GPL-3.0-or-later
