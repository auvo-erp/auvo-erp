# AuVo ERP – Modul Rechnungen

Rechnungen für [AuVo ERP](../../README.md) (GPL-3.0). Braucht die Module
[Artikel](../artikel/README.md) und
[Aufträge](../auftraege/README.md) (und damit Angebote).

> **Stand:** in Entwicklung (0.x). Änderungen ab 0.41:
> [`CHANGELOG.md`](../../CHANGELOG.md) des Repositorys, frühere Versionen des Moduls:
> [`CHANGELOG.md`](CHANGELOG.md).

- **Arten:** Rechnung, Abschlagsrechnung, Schlussrechnung (zieht festgeschriebene Abschläge
  mit Brutto, Netto und Steuer ab, § 14 Abs. 5 UStG) und Stornorechnung. Ein Nummernkreis
  „Rechnungen“ für alle Arten, Standard `R{jahr}{nr:05}`.
- **Rechnung:** Kunde und Ansprechpartner aus dem Kundenstamm, Rechnungsdatum,
  Leistungsdatum oder -zeitraum (Pflicht, leer = Rechnungsdatum), Zahlungsziel aus dem Kunden
  (änderbar), Fälligkeit (folgt Datum und Zahlungsziel, von Hand änderbar), Bestellnummer des
  Kunden, Betreff, Einleitung, Schlusstext, Gesamtrabatt, interne Notizen, eigene Felder
  (Objekt „Rechnung“). Positionen und Rechenregeln wie bei Angeboten und Aufträgen (Kern).
- **Ohne Umsatzsteuer (seit 0.96):** Karte „Umsatzsteuer“ mit den Fällen Unternehmen in der EU,
  Drittland, Kunde schuldet die Steuer (§ 13b UStG) und steuerfrei aus anderem Grund. Der Kunde zahlt
  den Nettopreis, Pflichttext und USt-IdNrn. stehen auf der Rechnung. Fehlende Pflichtangaben sperren
  das Festschreiben. Storno, Rechnungskorrektur und Schlussrechnung behalten den Fall. Eigene Vorlagen
  brauchen den Platzhalter `{mycompany_vat_note}`.
- **Nachweise (seit 0.98):** Steuerfreie Lieferungen in die EU oder ins Drittland brauchen einen Gelangens- bzw.
  Ausfuhrnachweis. Er liegt als Datei (bis 20 MB) im Tab „E-Rechnung & Dateien“ der festgeschriebenen Rechnung.
  Der Filter „Nachweis fehlt“ zeigt Rechnungen mit Waren, denen er fehlt.
- **E-Rechnung (seit 0.11, vorher Modul `auvo-erp-erechnung`):** beim Festschreiben
  **ZUGFeRD 2.5** (Profil EN 16931, XML im PDF/A-3 als `factur-x.xml`) oder **XRechnung 3.0.2**
  (CII, XML als eigene Datei, geht beim Versand mit; das PDF bleibt eine Ansicht), geprüft mit
  dem KoSIT-Validator. Format: Angabe an der Rechnung (auch „Nur PDF“), sonst am Kunden, sonst
  bei Kunden mit „Standard“ (Kern 0.37) die Einstellung „Rechnungsformat (Standard)“, voreingestellt
  ZUGFeRD. Fehler in der E-Rechnung stoppen das Festschreiben immer; wo keine E-Rechnung nötig
  ist (Privatkunden, Kleinbetrag bis 250 €, Kleinunternehmer), die Rechnung auf „Nur PDF“
  stellen. Unterpunkt „E-Rechnung“ mit Stand des Prüfdienstes und Beispielrechnung. Einzelheiten unten.
- **Rechnungsseite (seit 0.12):** Kopf mit Nummer, Status, Format, Mahnstufe, Kennzahlen
  (Brutto, Offen, Fällig) und allen Aktionen; Tabs Angaben, Positionen, Zahlungen, Mahnungen,
  E-Rechnung & Dateien und Verlauf. Gespeichert wird im Kopf; ungespeicherte Änderungen
  werden vor dem Verlassen erfragt.
- **Navigation (seit 0.13, Kern 0.39):** Mahnungen, Mahnstufen, Textbausteine und E-Rechnung
  sind Unterpunkte von „Rechnungen“ in der Sidebar (statt Tabs). Mahnungsseite mit Kopf
  (Nummer, Stufe, Status, Kennzahlen Gesamt, Frist, Rechnungen; Aktionen; Speichern im Kopf)
  und Tabs Rechnungen, Angaben und Texte, Verlauf.
- **Kundenakte:** Karte „Rechnungen“ mit offenen und überfälligen Beträgen, Umsatz netto
  dieses und letztes Jahr, Mahnsperren, den letzten Belegen und „Neue Rechnung“.
- **Kundenportal (seit 0.87):** Freigeschaltete Kunden sehen ihre festgeschriebenen Rechnungen mit
  Stand und PDF (`portal.py`, Modul [Kundenportal](../portal/README.md), optional).
- **Dashboard (seit 0.10, Kern 0.32):** Widgets „Offene Rechnungen“, „Umsatz“ (Zeitraum
  wählbar, Vergleich zum Vorjahr, Monate) und „Mahnvorschläge“.
- **Aus Aufträgen:** „Rechnung anlegen …“ im Auftrag oder „Auftrag abrechnen“ bei einer neuen
  Rechnung: ganze Rechnung, Abschlag in Prozent (je Steuersatz eine Position) oder
  Schlussrechnung. Leistungsdatum ist der Liefertermin. Festschreiben einer Rechnung oder
  Schlussrechnung markiert den Auftrag als abgerechnet, ein Storno nimmt das zurück.
- **Teilrechnungen (seit 0.100, abschaltbar, ab Werk aus):** Auftrag in mehreren Rechnungen abrechnen.
  Vorgeschlagen wird je Position, was geliefert und noch nicht berechnet ist; möglich ist alles bis zur
  bestellten Menge. Das Leistungsdatum kommt aus den abgerechneten Lieferscheinen. Entwürfe zählen mit,
  damit nichts doppelt berechnet wird. Der Auftrag ist abgerechnet, wenn nichts mehr offen ist. Nicht
  zusammen mit Abschlägen und nicht bei Lieferscheinen von vor 0.84. Der Rabatt des Auftrags gilt je
  Rechnung; durch Runden kann die Summe um Cent vom Auftrag abweichen.
- **Festschreiben (GoBD):** Nummer erst beim Festschreiben (scheitert etwas, bleibt sie frei:
  lückenlos), PDF einmal erzeugt und mit SHA-256 aufbewahrt, danach unveränderbar: in der API
  und zusätzlich per Trigger in der Datenbank (nur Zahlungsstand, Versand, Storno-Zeitpunkt und
  Notizen ändern sich). Rechnungsdaten müssen mit den Nummern aufsteigen. Nur Entwürfe lassen
  sich löschen. Alles steht im Protokoll.
- **Storno:** Stornorechnung mit eigener Nummer, die alle Positionen (und Abzüge) mit
  negativer Menge spiegelt und auf das Original verweist; danach eine neue Rechnung anlegen.
  Nur ohne erfasste Zahlungen; Abschläge erst nach Storno der Schlussrechnung. Recht
  `rechnungen.cancel` mit Zwei-Faktor-Pflicht.
- **Beleg:** mitgelieferte Vorlage (Pflichtangaben nach § 14 Abs. 4 UStG, Zahlungshinweis,
  GiroCode bei IBAN in den Firmendaten), eigene Vorlagen unter Einstellungen → Dokumentvorlagen mit
  Platzhaltern wie in Dolibarr (`object_date_lim_reglement`, `object_payment_term`, Bank aus
  den Firmendaten). Vorschau für Entwürfe.
- **Versand** per Mail über das Konto „Rechnungen“ (Rückfall „Allgemein“) mit dem aufbewahrten
  PDF; ein Entwurf wird dabei festgeschrieben.
- **Zahlungen** von Hand (Datum, Betrag, Art, Notiz); Status offen, teilweise bezahlt, bezahlt;
  „überfällig“ nach der Fälligkeit.
- **Skonto (seit 0.4):** Satz und Frist je Rechnung, vorbelegt aus dem Kunden (Kundenstamm)
  oder dem Standard unter Einstellungen → Module → Rechnungen → Einstellungen; die Frist muss kürzer
  sein als das Zahlungsziel. Auf der Rechnung: „Bei Zahlung bis zum … gewähren wir 2 % Skonto
  (…), Sie überweisen dann …“ (Platzhalter `object_skonto_percent`, `_date`, `_amount`,
  `_total`). Kommt eine Zahlung in der Frist, schlägt die Zahlungskarte vor, den Rest als
  Skonto auszubuchen.
- **Rest ausbuchen (seit 0.4):** offener Rest als Skonto, Forderungsausfall oder Sonstiges
  (mit Grund); die Rechnung gilt dann als bezahlt, die Ausbuchung steht bei den Zahlungen und
  lässt sich wieder entfernen.
- **Zahlungen aus dem Kontoauszug (seit 0.5):** Das Modul Bank trägt Zahlungen ein oder ordnet
  von Hand erfasste zu; sie sind in der Zahlungskarte als „Kontoauszug“ gekennzeichnet. Wird
  eine solche Zahlung hier entfernt, ist die Buchung im Modul Bank wieder offen.
- **Liste** mit Suche (Nummer, Betreff, Bestellnummer, Auftragsnummer, Kunde, durchsuchbare
  eigene Felder), Filtern (offen, überfällig, Entwürfe, bezahlt, storniert, Art, Kunde) und der
  Summe der offenen Beträge.
- **Mahnwesen (seit 0.2):** Mahnstufen je Mandant (Standard: Zahlungserinnerung 7 Tage nach
  Fälligkeit, 1. Mahnung und Letzte Mahnung je 14 Tage später; Frist, Gebühr, Zinsen,
  Pauschale und Texte je Stufe änderbar). Mahnlauf unter Rechnungen → Mahnungen: fällige
  Rechnungen je Kunde und Stufe mit Vorschau, daraus Entwürfe (eine Sammelmahnung je Kunde und
  Stufe), Vorschau, Ausstellen (Nummer `M{jahr}{nr:05}`, PDF mit SHA-256, danach unveränderbar,
  auch per Trigger) oder Senden mit den PDFs der Rechnungen; Storno setzt die Rechnungen auf
  die vorige Stufe zurück. Verzugszinsen ab dem Tag nach der ersten Mahnung, 5 bzw. 9
  Prozentpunkte über dem Basiszinssatz (Privatkunden bzw. Firmen, § 288 BGB), taggenau je
  Zeitraum des Basiszinssatzes (Einstellung unter Mahnstufen, § 247 BGB); Pauschale 40 € nur
  bei Firmen (§ 288 Abs. 5 BGB). Gebühren, Zinsen und Pauschale stehen nur auf der Mahnung.
  Mahnsperre je Rechnung mit Grund, je Kunde über ein eigenes Feld `mahnsperre` (Ja/Nein).
  Rechnungen an Privatkunden tragen den Hinweis nach § 286 Abs. 3 BGB.
- **Rechnungskorrektur (seit 0.3):** zu einer festgeschriebenen Rechnung (Knopf
  „Rechnungskorrektur“: alle Positionen negativ, streichen oder anpassen) oder frei. Beim
  Festschreiben wird sie mit dem offenen Betrag der Rechnung verrechnet (Zahlungsart
  „Verrechnung“ an beiden Belegen), der Rest wird erstattet. Mehr als der noch nicht korrigierte
  Betrag geht nicht.
- **Rechte:** `rechnungen.read`, `rechnungen.write` (Entwürfe, Festschreiben, Versand,
  Textbausteine), `rechnungen.payments`, `rechnungen.cancel` (Zwei-Faktor),
  `rechnungen.dunning` (Mahnlauf, Mahnungen, Mahnsperre, Stufen, Basiszinssatz); „aus Auftrag“
  braucht zusätzlich `auftraege.read`.

Noch nicht: Teilrechnung mit Abzug von Abschlägen, Skonto-Staffeln, Reverse Charge und
innergemeinschaftliche Lieferung, E-Rechnung (eigenes Modul).

## E-Rechnung

XML-Erzeugung übertragen aus dem Dolibarr-Modul AuVo E-Rechnung (`auvo-erp/dolibarr-auvo-erechnung`,
GPL-3.0). `factur-x` (BSD) bettet nur ein und prüft das Schema; das XML erzeugt das Modul
selbst, weil keine Python-Bibliothek ZUGFeRD 2.5 unterstützt. Bis 0.10 war das ein eigenes
Modul; beim Umstieg auf 0.11 ziehen Freischaltung, Einstellungen (strenge Prüfung,
Ansprechpartner), das Recht `erechnung.read` (jetzt `rechnungen.erechnung.read`) und Favoriten
(`/erechnung` → `/rechnungen/erechnung`) mit `auvo-erp migrate` um (Kern 0.36). Das Paket
`auvo-erp-erechnung` danach deinstallieren.

Voraussetzungen: Java ab 11 und der KoSIT-Validator als Dienst auf 127.0.0.1:

```bash
scripts/kosit-install.sh                 # Validator 1.6.3 + Konfiguration XRechnung 3.0.2
cp deploy/auvo-erp-kosit.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now auvo-erp-kosit
```

Eine andere Adresse oder ein anderer Port wird für die API mit `AUVO_ERECHNUNG_KOSIT_URL` gesetzt
(Standard `http://127.0.0.1:8081/`). Das ist Serverkonfiguration, keine Einstellung je
Mandant.

### Prüfregeln

Was geprüft wird und was das Festschreiben verhindert:

| Befund | Strenge Prüfung an (Standard) | aus |
|---|---|---|
| Pflichtangaben fehlen (Firmendaten, Anschrift, Leitweg-ID …) | verhindert | verhindert |
| Formatfehler (Schema, kein Prüfszenario) | verhindert | verhindert |
| Geschäftsregel verletzt (KoSIT-Schematron) | verhindert | Hinweis, Bericht „mit Verstößen“ |
| Prüfdienst nicht erreichbar | verhindert | ungeprüft, ohne Bericht |

Nach dem dritten BMF-Schreiben vom 15.10.2026 ist eine Datei mit Verstoß gegen
Geschäftsregeln umsatzsteuerlich noch eine E-Rechnung, eine mit Formatfehler nicht.

Im Entwurf zeigt „E-Rechnung prüfen“ an der Rechnung das Ergebnis, ohne etwas zu speichern.
Die Seite **E-Rechnung** zeigt den Stand des Prüfdienstes und prüft eine Beispielrechnung mit
den eigenen Firmendaten.

### Abbildung

| EN 16931 | AuVo |
|---|---|
| BT-3 Art | Rechnung 380, Abschlag 386 (XRechnung 326), Schlussrechnung 380, Storno und Korrektur 381 |
| BT-10 Käuferreferenz | Leitweg-ID (Rechnung, sonst Kunde; nur Kunden in Deutschland), sonst „Ihr Zeichen“ |
| BT-13 Bestellnummer | „Ihr Zeichen“, wenn BT-10 die Leitweg-ID ist |
| BT-20 Zahlungsbedingungen | Zahlungsziel, Skonto als `#SKONTO#TAGE=7#PROZENT=2.00#` (nicht bei Gutschriften) |
| BT-22 Bemerkung | Schlussrechnung: Teilentgelte mit Netto, Satz und Steuer (BMF 15.10.2026 Rn. 3) |
| BG-3 Vorherige Rechnung | Storno/Korrektur: die Rechnung; Schlussrechnung mit genau einem Abschlag: dieser (CII erlaubt nur einen Verweis) |
| BG-6 Ansprechpartner | Einstellungen der Rechnungen, Telefon und E-Mail sonst aus den Firmendaten |
| BT-29/30/31/32 Verkäufer | Steuernummer als Kennung ohne USt-IdNr. und Register (BR-CO-26), Handelsregister, USt-IdNr. (nur mit Länderkennung), Steuernummer |
| BT-34/49 Elektronische Adresse | E-Mail (`EM`); beim Kunden mit Leitweg-ID in XRechnung `0204` |
| BT-72, BG-14 | Leistungsdatum, Leistungszeitraum |
| BT-81 Zahlungsart | 58 (SEPA-Überweisung) mit IBAN, BIC und Kontoinhaber der Firmendaten |
| BT-113 Vorauszahlung | abgezogene Abschläge brutto |
| Steuerkategorie | S; E bei Kleinunternehmern (§ 19 UStG, Hinweistext der Firmendaten); ohne Umsatzsteuer nach dem Fall der Rechnung: K (EU, Ware), AE (EU, Leistung; § 13b), G (Drittland, Ware), O (Drittland, Leistung; ohne USt-IdNrn., nicht mit anderen Kategorien), E mit dem eingetragenen Grund. Rechnungen von vor 0.96 mit 0 %: nach Land, USt-IdNr. und Artikel |
| Einheiten | gespeichert als UN/ECE-Code (C62, HUR, …) |

AuVo rechnet brutto, die E-Rechnung netto. Brutto, Steuer und Netto je Steuersatz stimmen mit
dem PDF überein. Positionen werden auf Netto umgerechnet; den Rundungsrest bekommt die größte
Position des Satzes. Negative Positionen und der Gesamtrabatt werden Nachlässe auf Belegebene
(BG-20). Der Docstring von `model.py` beschreibt das genauer.

Nicht unterstützt: Fremdwährung, Gutschriftsverfahren (389), UBL, Anhänge (BG-24), Lieferantennummer beim Kunden (BT-29).

## Für andere Module

E-Rechnung, Bank und der Dolibarr-Import nutzen nur `auvo_erp_rechnungen.public`:

```python
from auvo_erp_rechnungen import public

info = await public.get_invoice(session, invoice_id)          # InvoiceInfo mit Positionen und
                                                              # Mahnstand (dunning_level, …)
open_ = await public.invoices_for_party(session, party_id, only_open=True)
alle = await public.invoices_for_order(session, order_id)    # seit 0.52, auch Entwürfe
pdf = await public.read_pdf(session, settings, invoice_id)   # aufbewahrtes PDF, Prüfsumme geprüft
invoice_id = await public.import_legacy(                      # Altbeleg, festgeschrieben
    session, settings, number="RE-2025-0042", party_id=…, invoice_date=…,
    lines=[public.LegacyLine("Folierung", Decimal(1), Decimal("238.00"), Decimal(19))],
    pdf=original_pdf, paid_amount=…, dolibarr_id=42,
)
# Zahlungen mit Herkunft (seit 0.5)
offen = await public.open_invoices(session)                   # alle offenen, älteste zuerst
await public.record_payment(session, invoice_id, paid_on=…, amount=Decimal("116.62"),
    source="bank", source_ref=str(line_id), write_off_rest="skonto")  # PaymentError
erfasst = await public.find_payments(session, amount=…, around=buchungstag, days=3)
await public.set_payment_source(session, payment_id, "bank", str(line_id))  # None: lösen
noch_da = await public.payments_by_ids(session, ids)          # entfernte fehlen
await public.delete_payment(session, payment_id)
# Zahlungen mit Geldfluss für die EÜR (seit 0.9): Netto und Umsatzsteuer anteilig
umsatz = await public.vat_events(session, von, bis, lambda jahr: True)   # USt nach Zeitpunkt,
                                                             # seit 0.94 (True: Ist-Versteuerung)
for p in await public.cash_payments(session, date(2026, 1, 1), date(2026, 12, 31)):
    p.amount, p.net, p.vat, p.small_business

# Haken beim Festschreiben (seit 0.8), z. B. E-Rechnung; nur wo das Modul aktiv ist
class Haken:
    async def check(self, session, settings, invoice, *, full) -> public.CheckResult:
        ...  # vor der Nummer; full=True: „E-Rechnung prüfen“ im Entwurf (number None)
    async def seal(self, session, settings, invoice, pdf) -> public.SealOutcome:
        ...  # nach Nummer und PDF; public.SealRefused bricht ab
        return public.SealOutcome(pdf=neues_pdf, files=(public.SealFile(
            "einvoice", "XRechnung (XML)", "R2026000042.xml", "application/xml", xml, send=True),))

public.register_seal_hook("erechnung", Haken)               # in register des Moduls
```

Auf der Rechnungsseite zeigen andere Module eigene Tabs am Platz `rechnungen.invoice`
(`slotTabs`, seit 0.68); `id` ist die gespeicherte Rechnung, auch ein Entwurf.

Funktionen, die etwas ändern, speichern nicht selbst. `import_legacy` ist wiederholbar (gleiche
`dolibarr_id` liefert die vorhandene Rechnung) und verbraucht keine Nummer; den Startwert des
Nummernkreises stellt der Mandant danach unter Einstellungen → Nummernkreise passend ein.

## Rechtsgrundlagen

Stand der Prüfung: Dezember 2026. Rechtliche Angaben ändern sich; vor Änderungen am Modul neu
prüfen.

- Mahnung, Verzug und Zinsen: [§ 286 BGB](https://www.gesetze-im-internet.de/bgb/__286.html),
  [§ 288 BGB](https://www.gesetze-im-internet.de/bgb/__288.html) (Zinssatz, Pauschale 40 €),
  [§ 247 BGB](https://www.gesetze-im-internet.de/bgb/__247.html) (Basiszinssatz)
- Pflichtangaben einer Rechnung: [§ 14 UStG](https://www.gesetze-im-internet.de/ustg_1980/__14.html)
- Aufbewahrung: [§ 147 AO](https://www.gesetze-im-internet.de/ao_1977/__147.html),
  [§ 257 HGB](https://www.gesetze-im-internet.de/hgb/__257.html)
- E-Rechnung: [IHK Stuttgart: E-Rechnungen](https://www.ihk.de/stuttgart/fuer-unternehmen/recht-und-steuern/steuerrecht/steuermeldungen/e-rechnungen),
  [FeRD: ZUGFeRD 2.5](https://www.ferd-net.de/en/downloads/publications/details/zugferd-25-english),
  [FeRD: ZUGFeRD 2.6](https://www.ferd-net.de/publikationen-produkte/publikationen/detailseite/zugferd-26-deutsch),
  [KoSIT-Validator für XRechnung](https://github.com/itplr-kosit/validator-configuration-xrechnung)

## Installation und Tests

Das Modul gehört zu [AuVo ERP](../../README.md) und wird mit dem Workspace installiert
(`uv sync` im Wurzelordner, siehe [`docs/entwicklung.md`](../../docs/entwicklung.md)). Danach
unter Einstellungen → Module je Mandant einschalten und den Rollen die Rechte geben.

PDF-Belege brauchen LibreOffice wie der Kern. Für die Tests der E-Rechnung einmal
`scripts/kosit-install.sh .kosit` im Ordner `modules/rechnungen` ausführen (Ordner ist ignoriert);
die Tests starten einen eigenen Validator auf einem freien Port. Ohne Validator oder Java werden
sie übersprungen, in der CI (`AUVO_ERECHNUNG_REQUIRE_KOSIT=1`) schlagen sie fehl. Die übrigen
Tests laufen im Testmandanten mit „Nur PDF“ (`only_pdf` in `tests/conftest.py`).

```bash
cd backend
uv run pytest ../modules/rechnungen/tests     # eigener Lauf je Modul, Testdatenbank wie im Kern
```

## Für Entwickler

Es gelten die Regeln aus [`docs/entwicklung.md`](../../docs/entwicklung.md) und [`docs/module.md`](../../docs/module.md) des Repositorys.

- Nur `auvo_erp.core_api`, `auvo_erp.modules`, `auvo_erp_artikel.public`,
  `auvo_erp_auftraege.public` und im Frontend `@auvo/core` verwenden (plus die REST-API
  `/api/parties` für Kundenauswahl).
- Tabellen mit Präfix `rechnungen_`, Migrationen in `src/auvo_erp_rechnungen/migrations`
  (Revisionen `rNNN_…`, Zweig `rechnungen`). Keine Fremdschlüssel auf Tabellen anderer Module:
  `item_id` und `order_id` ohne FK, Angaben als Kopie (`order_number`).
- **Teilrechnungen** (`partial.py`, seit 0.100): Art `invoice` mit `partial`; Bezeichnung immer über
  `service.title(inv)`. `order_line_id` zeigt auf die Position des Auftrags, `deliveries` hält die Mengen je
  Lieferschein. Berechnet ist die Summe der nicht stornierten Teilrechnungen; `sync_order` überträgt sie nach
  Festschreiben und Storno an den Auftrag, nie eine Differenz.
- **GoBD:** Festgeschriebene Rechnungen (`finalized_at`) nie ändern oder löschen. Der Trigger
  `rechnungen_guard_invoice` (Migration r001, ersetzt in r002) erlaubt nur `status`,
  `paid_amount`, `sent_at`, `cancelled_at`, `notes`, `updated_at` und den Mahnstand
  (`dunning_level`, `last_dunned_at`, `dunning_block`); Positionen und Abzüge sind ganz gesperrt. Neue
  Spalten, die sich nach dem Festschreiben ändern dürfen, dort in `MUTABLE` aufnehmen (neue
  Migration ersetzt die Funktion). Korrekturen nur per Storno.
- Festschreiben nur über `service.finalize` bzw. `service._seal`: Positionen und Abzüge
  müssen vorher gespeichert sein (`flush`), sonst sperrt der Trigger ihr INSERT, weil SQLAlchemy
  die Rechnung vor ihren Positionen schreibt. Die Nummer erst nach allen Prüfungen holen; Fehler
  danach rollen zurück (Nummer wird wieder frei).
- Nachweise (`proofs.py`, Tabelle `rechnungen_proofs`) kommen nach dem Festschreiben dazu und gehören nicht zur
  gesperrten Fassung; `needed` (Rechnung) und `missing` (Liste) müssen dieselbe Regel prüfen.
- Rechenregeln, Belegzeilen, Vorlage mit Positionen und Positionseditor kommen aus dem Kern
  (`core_api.compute_totals`, `line_values`, `line_document_template` mit `after_sums` und
  `girocode`; `@auvo/core`: `LinesEditor`, `LineTotals`, `previewTotals`). Storno = gespiegelte
  Mengen, keine eigene Rechenlogik.
- Vorlage `template.py`; neue Platzhalter in `VARIABLES` beschreiben, sonst gelten sie beim
  Hochladen eigener Vorlagen als unbekannt. Namen wie in Dolibarr, wo es sie gibt.
- Tests: `tests/conftest.py` lädt ein Prüfmodul `pruef`, das `public` über Routen aufruft.
  Die Tests nicht zusammen mit denen anderer Module in einem pytest-Lauf starten.
- **Mahnwesen** (`dunning.py`, `dunning_api.py`): Ausgestellte Mahnungen (`issued_at`) sperrt
  der Trigger `rechnungen_guard_dunning` (nur Status, Versand, Storno, Notizen), ihre Positionen
  ganz. Positionen eines Entwurfs beim Neuaufbau erst löschen und `flush`en, dann neu anlegen
  (sonst Konflikt mit `uq_rechnungen_dunning_items_invoice`). Zinsen nur über
  `dunning.interest` (Zeiträume des Basiszinssatzes); Rechtsgrundlagen im Docstring und unter
  „Rechtsgrundlagen“ oben. Mahnbrief über `core_api.table_document_template`.
- Freitext-Schemas (`_text`): Länge am inneren `str` prüfen, nicht an `str | None` (sonst
  scheitert `null` mit einem Serverfehler).
- **E-Rechnung** (`einvoice/`, seit 0.11; bis 0.10 Modul `auvo-erp-erechnung`): `model.py`
  (Eingaben → EN-16931-Modell, alle fachlichen Entscheidungen, ohne Datenbank), `cii.py`
  (Modell → XML, Reihenfolge wie im XSD D16B), `validate.py` (Schema über factur-x, KoSIT über
  HTTP), `service.py` (Daten lesen, Haken `ERechnungHaken`, angemeldet als „rechnungen“),
  `api.py` (`/api/rechnungen/einvoice/status|sample`). Format: Rechnung, sonst Kunde, sonst bei
  „standard“ die Einstellung `einvoice_default` (`model.resolve_format`). Fehler stoppen das
  Festschreiben immer, auch ohne Pflicht.
  - **Rechenweg nicht ändern, ohne die Zufallstests laufen zu lassen**
    (`test_rundung_viele_rechnungen`): Brutto, Steuer und Netto je Steuersatz müssen dem PDF
    entsprechen (`core_api.compute_totals`), sonst bricht `model.build` mit „Summen weichen ab“ ab.
  - CII D16B erlaubt nur ein `InvoiceReferencedDocument` (BG-3) und verlangt die Reihenfolge des
    XSD; jede Änderung an `cii.py` gegen KoSIT testen.
  - **KoSIT:** Adresse nur aus `AUVO_ERECHNUNG_KOSIT_URL` (Server), nie aus Einstellungen je
    Mandant. Neue Versionen von Validator oder Konfiguration in `scripts/kosit-install.sh` mit
    SHA-256 aus dem GitHub-Release eintragen; die Version prüft `test_pruefdienst_stand`.
  - Tests: `tests/conftest.py` stellt den Testmandanten auf „Nur PDF“ (`only_pdf`), die Tests
    `test_einvoice_*` stellen das Format selbst ein; `test_erechnung_haken.py` (Haken für andere
    Module) nimmt den eigenen Haken heraus. Validator für die Tests: `scripts/kosit-install.sh
    .kosit`. `pkill -f` mit einem Muster aus der eigenen Befehlszeile beendet die eigene Shell.
  - Testdaten nur erfunden (`tests/einvoice_beispiele.py`); echte Rechnungen, XML oder PDFs nie
    ins Repository (`.gitignore` sperrt `*.xml` und `*.pdf`).
  - Rechtliche Angaben (Version XRechnung/ZUGFeRD, BMF-Schreiben, Pflicht und Ausnahmen) vor
    Änderungen neu prüfen und die Quelle unter „Rechtsgrundlagen“ nachtragen.
    XRechnung 4.0 ist für 2027 angekündigt; ZUGFeRD 2.6 ist geprüft, Umstellung Frühjahr 2027
    (Texte, `factur-x` mit Factur-X 1.10, neue KoSIT-Konfiguration; Vorgehen beim Prüfen wie
    am 10.12.2026: XML aus den Testfällen gegen XSD und Schematron-XSLT des Infopakets, Saxon
    aus `.kosit/validator.jar`; Infopaket nie ins Repository).
## Offen

- Teilrechnung mit Abzug von Abschlägen, Sammelrechnung über mehrere Aufträge; Zahlungen mehreren Rechnungen zuordnen bzw. bei Storno umbuchen.
- Skonto, offen: mehrere Staffeln (2 % in 10, 1 % in 20 Tagen), Skonto auf Angeboten und
  Aufträgen, Umsatzsteuer der Ausbuchungen je Steuersatz im späteren Buchhaltungsexport
  (anteilig aus der Rechnung), XRechnung-Angabe `#SKONTO#…` im Modul E-Rechnung.
- Mahnwesen, offen: Verzug ohne Mahnung (§ 286 Abs. 2/3 BGB, Zinsen ab Fälligkeit bzw. 30
  Tagen) als Einstellung; Mahnkosten als eigene Forderung buchen; Mahnvorlagen für die Mail;
  automatischer Mahnlauf (Timer); Übergabe ans gerichtliche Mahnverfahren/Inkasso.
- Rechnungen in Fremdwährung; Verkauf an Privatkunden in der EU (OSS), Dreiecksgeschäfte, Abfrage der
  USt-IdNr. beim Bundeszentralamt für Steuern.
- E-Rechnung, offen: UBL (nur CII), Anhänge (BG-24), Lieferantennummer beim Kunden (BT-29),
  Leitweg-ID-Prüfung schon im Kundenformular, XRechnung 4.0 und ZUGFeRD 2.6, `#SKONTO#` bei Gutschriften.
- Mahnungsseite und Mahnstufen im neuen Aufbau (Kopf, Tabs).
- Karte „Rechnungen“ in der Kundenakte (Erweiterungspunkt im Kern fehlt), Mailvorlagen für
  den Versand (Zwecke aus Modulen im Kern offen). Bankabgleich im Modul `auvo-erp-bank`.

## Lizenz

GPL-3.0-or-later, siehe [`LICENSE`](../../LICENSE).
