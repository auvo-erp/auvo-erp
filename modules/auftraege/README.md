# AuVo ERP – Modul Aufträge

Aufträge für [AuVo ERP](../../README.md) (GPL-3.0). Braucht die Module
[Artikel](../artikel/README.md) und
[Angebote](../angebote/README.md).

> **Stand:** in Entwicklung (0.x). Änderungen ab 0.41:
> [`CHANGELOG.md`](../../CHANGELOG.md) des Repositorys, frühere Versionen des Moduls:
> [`CHANGELOG.md`](CHANGELOG.md).

- **Auftrag:** Kunde und Ansprechpartner aus dem Kundenstamm, Auftragsdatum, Liefertermin,
  Bestellnummer des Kunden, Lieferanschrift (frei oder aus den Adressen des Kunden; leer =
  Rechnungsadresse), Betreff, Einleitung, Schlusstext, Gesamtrabatt, interne Notizen, eigene
  Felder (Objekt „Auftrag“, z. B. für Produktionsangaben).
- **Positionen und Rechnen** wie bei Angeboten (Positionseditor und Rechenregeln des Kerns):
  Artikel mit Staffelpreis oder eigenem Preis, freie Positionen, Überschriften, Texte,
  Zwischensummen; brutto, Steuer je Satz herausgerechnet, Kleinunternehmer ohne Steuer. Seit 0.96
  auch ohne Umsatzsteuer (EU, Drittland, § 13b UStG, andere Befreiung).
- **Aus Angebot:** „Auftrag anlegen“ im Angebot oder „Aus Angebot übernehmen“ beim neuen
  Auftrag. Übernimmt Kunde, Texte, Rabatt und Positionen mit den Preisen des Angebots und
  setzt das Angebot auf „Angenommen“. Je Angebot ein Auftrag (stornierte zählen nicht).
- **Ablauf:** Entwurf (ohne Nummer, löschbar) → Bestätigt (Nummer aus dem Nummernkreis
  „Aufträge“, Standard `AT{jahr}{nr:05}`, Auftragsbestätigung als PDF aufbewahrt) → In Arbeit →
  Erledigt; Storniert ab der Bestätigung. Bis „Erledigt“ bzw. „Storniert“ bleibt der Auftrag
  änderbar (Kunde nur im Entwurf), danach nur Notizen und Dateien. Erledigte lassen sich wieder öffnen,
  solange sie nicht abgerechnet sind.
- **Belege:** Auftragsbestätigung (mit Preisen) und Lieferschein (ohne Preise, an die
  Lieferanschrift), mitgelieferte Vorlagen im Code, eigene unter Einstellungen → Dokumentvorlagen.
  Jeder Beleg wird als eigene Fassung aufbewahrt; eine neue Fassung entsteht nur, wenn sich
  der Inhalt geändert hat (Prüfsumme). Ab Fassung 2 heißt die Bestätigung „Geänderte
  Auftragsbestätigung“ (`{object_title}`). Vorschau jederzeit, ohne etwas zu speichern.
- **Teillieferungen (seit 0.84):** Karte „Lieferung“ im Tab „Belege“ mit bestellt, geliefert und
  offen je Position. Jeder Lieferschein hat seine Mengen, ein Lieferdatum und eine eigene Nummer
  (`AT202600012-1`), nennt den offenen Rest und lässt sich einzeln stornieren. Gelieferte Positionen
  sind gegen Löschen und Kürzen unter die gelieferte Menge geschützt. „Erledigt“ mit offenem Rest
  fragt, ob er auch geliefert ist oder entfällt; wieder geöffnet ist er wieder offen. Berechnet
  wird der ganze Auftrag oder, wenn in Rechnungen eingeschaltet (seit 0.100), jede Lieferung für sich. Aufträge mit einem Lieferschein von vor 0.84
  behalten die alte Regel: Er steht für den ganzen Auftrag, Änderungen geben eine neue Fassung.
- **Dateien (seit 0.83):** Vorlagen, Freigaben, Fotos und Sonstiges im Tab „Dateien“, je Datei bis
  25 MB, mit Bemerkung und Vorschau (PDF, PNG, JPEG), in jedem Status. Mailanhänge kommen über die
  Karte „Dateien zum Auftrag“ im Posteingang dazu (nur Aufträge des Kunden der Mail, als Kopie).
  Große Originale bleiben auf dem Netzlaufwerk, dafür gibt es das Feld „Ordner“.
- **Freigabe (seit 0.85; Bezeichnung einstellbar, z. B. „Druckfreigabe“, unter System → Module):** im Tab „Dateien“ gewählte PDF, PNG und JPEG über das
  [Kundenportal](../portal/README.md) zur Freigabe senden. Der Kunde gibt mit Namen frei oder
  beschreibt die Änderung; wer gesendet hat, bekommt eine Mail. Jede Vorlage ist eine Fassung mit
  Dateinamen und Prüfsummen, gültig ist nur die neueste. Freigegebene Dateien bleiben, solange es den
  Auftrag gibt. Antworten per Telefon oder Mail lassen sich eintragen, auch ohne Portal. „In Arbeit“
  ohne Freigabe warnt nur.
- **Versand:** Auftragsbestätigung per Mail über das Konto „Angebote und Aufträge“ (Rückfall
  „Allgemein“). Ein Entwurf wird dabei bestätigt; nach Änderungen geht die neue Fassung hinaus.
- **Seiten (seit 0.6, Kern 0.39):** Liste mit Suche, Status-Filtern und Seitenblättern;
  Auftragsseite mit stehendem Kopf (Nummer, Status, Brutto, Liefertermin, Aktionen, Speichern)
  und Tabs Angaben, Positionen, Belege, Dateien, Verlauf; Unterpunkt „Textbausteine“ in der Sidebar.
- **Textbausteine** für Einleitung, Schluss und Textpositionen.
- **Liste** mit Suche (Nummer, Betreff, Bestellnummer, Angebotsnummer, Kunde, durchsuchbare
  eigene Felder), Filter nach Status und Liefertermin, Sortierung nach Liefertermin.
- **Kundenakte:** Karte „Aufträge“ mit laufenden Aufträgen, überschrittenen Lieferterminen,
  erledigten ohne Rechnung, den letzten Aufträgen und „Neuer Auftrag“. In der Liste der Filter
  „Nicht abgerechnet“.
- **Kundenportal (seit 0.87):** Freigeschaltete Kunden sehen bestätigte Aufträge mit gelieferten
  Mengen, gesendeter Auftragsbestätigung und Lieferscheinen (`portal.py`, Modul
  [Kundenportal](../portal/README.md), optional).
- **Dashboard (seit 0.4, Kern 0.32):** Widget „Aufträge“ mit laufenden, verspäteten und nicht
  abgerechneten Aufträgen, Liste wählbar (nicht abgerechnet oder nächste Liefertermine).
- **Rechte:** `auftraege.read`, `auftraege.write`; „Aus Angebot“ braucht zusätzlich
  `angebote.read`.

- **Versand (seit 0.89):** Karte „Versand“ im Tab „Belege“, sobald es einen Lieferschein gibt. Je
  Paket Versandart, Datum, Sendungsnummer, Gewicht, Porto, Notiz und das gekaufte Label als PDF
  (nur intern). Die Lieferanschrift lässt sich zeilenweise kopieren. Das Label kauft man selbst
  beim Paketdienst, das ERP übermittelt dorthin nichts. Die Versandmail geht nur auf Knopfdruck
  hinaus, eine für alle Pakete des Lieferscheins. Im Kundenportal stehen Datum, Dienst und Link
  zur Verfolgung. Unter Verkauf → Versand: alle Sendungen, Pakete und Porto je Monat (nur zur
  Übersicht, nicht gebucht) und die Versandarten, vorbelegt mit den Onlinepreisen von Deutsche
  Post und DHL ab Januar 2027.

- **Labels über Sendcloud (seit 0.90, freiwillig):** Unter Verkauf → Versand → Sendcloud ein Konto
  verbinden und Versandarten übernehmen (DHL, DPD, GLS und was dort freigeschaltet ist, auch mit
  eigenen Verträgen). Am Lieferschein dann Empfänger und Gewicht prüfen, Preis abfragen, bestätigen:
  Label, Sendungsnummer und Porto stehen an der Sendung. Preise zeigt Sendcloud ohne Umsatzsteuer;
  als Porto steht bei Kleinunternehmern der Bruttobetrag. Stornieren geht am Label. Antwortet
  Sendcloud auf einen Kauf nicht, kauft AuVo nie von selbst noch einmal, sondern bietet „Bei
  Sendcloud nachsehen“ an. Übermittelt werden Absender, Empfänger, Gewicht, Maße und
  Auftragsnummer, E-Mail und Telefon nur, wenn die Versandart sie verlangt. Nötig ist ein Vertrag zur
  Auftragsverarbeitung mit Sendcloud. Zum Ausprobieren gibt es dort das kostenlose Testlabel
  „Unstamped letter“.

## Für andere Module

Rechnungen nutzen nur `auvo_erp_auftraege.public`:

```python
from auvo_erp_auftraege import public

info = await public.get_order(session, order_id)              # OrderInfo mit Positionen
offen = await public.list_orders(session, q="Muster", statuses=("confirmed",))   # seit 0.74
orders = await public.orders_for_party(session, party_id)     # bestätigte, neueste zuerst
await public.set_invoiced(session, order_id)                  # abgerechnet (False: zurücknehmen)
```

Seit 0.5 für das Lager: Haken bei Änderungen und offene Artikelmengen.

```python
public.register_order_hook("lager", hook)   # hook.order_changed(session, info, event=…, new_delivery_note=…)
items = await public.open_order_items(session, [item_id])   # bestätigte und laufende Aufträge
```

Seit 0.49 für den Shop: Aufträge aus anderen Modulen anlegen und bestätigen (ohne Commit;
`ValueError` bzw. Prüffehler wie bei der API).

```python
info = await public.create_order(session, settings, party_id=pid, lines=[{"kind": "item",
    "item_id": iid, "quantity": 2, "unit_price_gross": "11.90"}], customer_reference="10042")
info = await public.confirm_order(session, settings, info.id)   # Nummer, Bestätigung, Haken
```

Seit 0.52 (Testbestellungen aus dem Shop): Auftrag endgültig entfernen, auch bestätigt, mit
Positionen und aufbewahrten Belegen. Vorher bekommen die Haken `event="deleted"` und entfernen
ihre eigenen Daten (oder brechen mit `ValueError` ab). Abgerechnete Aufträge nie; ob
Rechnungen auf den Auftrag verweisen, prüft der Aufrufer. Die Nummer bleibt verbraucht.

```python
nummer = await public.remove_order(session, order_id)   # ohne Commit
```

Seit 0.84 mit Teillieferungen: Ist `info.by_quantity` gesetzt, zählt je Position `delivered`,
`info.rest` sagt bei erledigten Aufträgen, ob der Rest geliefert ist (`delivered`) oder entfällt
(`dropped`); `open_order_items` liefert den Rest je Artikel in `open_items`. Das Storno eines
Lieferscheins meldet der Haken als `event="delivery_cancelled"`.

Der Haken greift nur, wo das Modul aktiv ist, läuft in der Transaktion des Auftrags und
liefert Hinweise (`warnings` in der Antwort). Auf der Auftragsseite zeigen andere Module
am Platz `auftraege.order` Karten (`slotCards`, im Tab „Positionen“) oder seit 0.6 eigene Tabs
(`slotTabs`); beides nicht bei Entwürfen.

`set_invoiced` speichert nicht selbst. Abgerechnete Aufträge lassen sich nicht stornieren
und nach „Erledigt“ nicht wieder öffnen. Abschlagsrechnungen regelt das Rechnungsmodul.

Für Teilrechnungen (seit 0.100): `set_invoiced_quantities(session, order_id, {line_id: menge})` setzt die
berechneten Mengen aller Positionen und daraus `invoiced_at`; `OrderLineInfo.id` und `.invoiced`,
`order_deliveries` (Lieferscheine mit Datum und Mengen) und `get_order(…, lock=True)`. Was noch offen ist,
rechnet `invoicing.py`.

## Installation und Tests

Das Modul gehört zu [AuVo ERP](../../README.md) und wird mit dem Workspace installiert
(`uv sync` im Wurzelordner, siehe [`docs/entwicklung.md`](../../docs/entwicklung.md)). Danach
unter Einstellungen → Module je Mandant einschalten und den Rollen die Rechte geben.

PDF-Belege brauchen LibreOffice wie der Kern.

```bash
cd backend
uv run pytest ../modules/auftraege/tests     # eigener Lauf je Modul, Testdatenbank wie im Kern
```

## Für Entwickler

Es gelten die Regeln aus [`docs/entwicklung.md`](../../docs/entwicklung.md) und [`docs/module.md`](../../docs/module.md) des Repositorys.

- Nur `auvo_erp.core_api`, `auvo_erp.modules`, `auvo_erp_artikel.public`,
  `auvo_erp_angebote.public` und im Frontend `@auvo/core` verwenden (plus die REST-API
  `/api/parties` für Kundenauswahl und Adressen).
- Tabellen mit Präfix `auftraege_`, Migrationen in `src/auvo_erp_auftraege/migrations`
  (Revisionen `oNNN_…`, Zweig `auftraege`). Keine Fremdschlüssel auf Tabellen anderer Module:
  `item_id` und `quote_id` ohne FK, Angaben als Kopie (`quote_number`).
- Rechenregeln, Belegzeilen, Vorlage mit Positionen und Positionseditor kommen aus dem Kern
  (`core_api.compute_totals`, `line_values`, `line_document_template`; `@auvo/core`:
  `LinesEditor`, `LineTotals`, `previewTotals`). Nicht im Modul nachbauen.
- Belege (`auftraege_documents`) nie ändern oder löschen; neue Fassung über
  `service.store_document`, die nur bei geänderter Prüfsumme (`content_hash`) eine anlegt.
  Neue Werte auf dem Beleg gehören in `document_values`, sonst erkennt die Prüfsumme die
  Änderung nicht.
- Lieferstand (`deliveries.py`): Geliefert ist immer die Summe der nicht stornierten Lieferscheine
  (`auftraege_delivery_lines`), nie ein eigenes Feld. Ein Lieferschein ohne `number` stammt von vor
  0.84. Positionen beim Speichern mit ihrer `id` zurückschicken, sonst verlieren sie ihren Bezug.
- Dateien (`auftraege_files`, `files.py`) sind keine Belege und dürfen gelöscht werden. Wer einen
  Auftrag löscht, ruft vorher `files.remove_all` auf, sonst bleibt der Inhalt in der Ablage. Die Art
  (`content_type`) kommt aus dem Inhalt, nie vom Browser: Sie bestimmt, was die Vorschau anzeigt.
- Freigabe (`approvals.py`): „Überholt“ ist jede Fassung außer der neuesten, das steht nirgends
  gespeichert. Senden, Antworten und Löschen einer Datei sperren zuerst die Zeile des Auftrags. Das
  Portal ist optional: nur innerhalb von Funktionen importieren, nach `portal_installed()`.
- Versand (`shipping.py`): Name und Dienst der Versandart stehen als Kopie an der Sendung, die
  Adresse zur Verfolgung kommt immer aus der Versandart. Sendungen eines stornierten Lieferscheins
  bleiben stehen, zählen aber nicht und fehlen im Portal. Die üblichen Versandarten legt der erste
  Abruf an (`methods()`); Preise pflegt danach der Benutzer.
- Sendcloud (`sendcloud.py` ohne Datenbank, `labels.py` mit Ablauf): Vor dem Kauf wird die Sendung mit
  `label_state="pending"` gespeichert, ihre ID ist die `external_reference_id`. Damit kauft Sendcloud
  nicht doppelt, und `check` findet einen Kauf ohne Antwort wieder. `Uncertain` heißt „vielleicht
  gekauft“ und darf nie zum Löschen oder Wiederholen führen. Ein weiterer Anbieter braucht
  `options`, `quote`, `buy`, `find`, `label` und `cancel`. In Tests `sendcloud._request` ersetzen.
- Vorlagen `template.py`; neue Platzhalter in `_COMMON` beschreiben, sonst gelten sie beim
  Hochladen eigener Vorlagen als unbekannt.
- Tests: `tests/conftest.py` lädt ein Prüfmodul `pruef`, das `public` über Routen aufruft.
  Die Tests nicht zusammen mit denen der Angebote in einem pytest-Lauf starten (beide haben
  eine `conftest.py`, pytest nimmt dann die falsche).

- Freitext-Schemas (`_text`): Länge am inneren `str` prüfen, nicht an `str | None` (sonst
  scheitert `null` mit einem Serverfehler).

## Offen

- Versand: Sendungsnummer an den Shop melden, Retouren, Ausland, Lieferung an Packstation oder
  Filiale, Zustellstatus, weitere Anbieter (z. B. DHL direkt).
- Dateien am Auftrag: Vorschau für weitere Formate (HEIC, TIFF, SVG), Dateien an Mails anhängen.
- Mailvorlagen für den Versand (Zwecke aus Modulen im Kern offen).
- Lieferschein per Mail aus dem Auftrag, Produktionsplanung/Kalender,
  Dolibarr-Import alter Aufträge (`dolibarr_id` steht bereit).

## Lizenz

GPL-3.0-or-later, siehe [`LICENSE`](../../LICENSE).
