# AuVo ERP – Lager

Modul `auvo-erp-lager` für [AuVo ERP](../../README.md): Bestand je
Artikel und Variante, Wareneingang, Umbuchungen, Mindestbestand, Inventur, Bestellvorschlag.

> **Stand:** in Entwicklung (0.x). Änderungen ab 0.41:
> [`CHANGELOG.md`](../../CHANGELOG.md) des Repositorys, frühere Versionen des Moduls:
> [`CHANGELOG.md`](CHANGELOG.md).

Lizenz: GPL-3.0-or-later (siehe [`LICENSE`](../../LICENSE)).

## Funktionen

- **Menü** unter Warenwirtschaft: Lager (Bestand) mit den Unterpunkten Wareneingang,
  Umbuchungen, Bestellvorschlag und Inventur (seit 0.6, Kern ab 0.39; vorher Tabs).
- **Bestand** aus Lagerbewegungen (Wareneingang, Umbuchung, Inventur), nur anfügbar; negativer
  Bestand ist erlaubt und wird gemeldet. Ein Lager je Mandant.
- **Lagerangaben** je Artikel oder Variante: Bestand führen ja/nein, Mindestbestand, Lagerplatz.
- **Wareneingang** mit Lieferant, Lieferscheinnummer, Scan (PDF, PNG, JPEG), Positionen;
  Buchen vergibt die Nummer (Nummernkreis „Wareneingänge“, Standard `WE{jahr}{nr:05}`),
  Storno bucht zurück.
- **Inventur** über alle Artikel oder eine Warengruppe: Zählliste als PDF oder CSV, Zählen am
  Bildschirm, Abschluss bucht die Differenzen.
- **Umbuchungen** (seit 0.6): Zu- und Abgänge von Hand über alle Artikel mit festem Grund
  (Eigenverbrauch, Bruch/Schwund, Muster, Korrektur, Sonstiges; bei „Sonstiges“ Notiz Pflicht),
  Datum und Notiz; Liste mit Zeitraum, Grund, Suche und „gebucht von“; Stornieren legt eine
  Gegenbuchung mit Verweis an (je Umbuchung einmal). Bisherige Korrekturen haben den Grund
  „Korrektur“. Recht `lager.write`.
- **Bestellvorschlag:** Artikel unter Mindestbestand oder mit mehr Reservierungen als Bestand (seit
  0.72), gruppiert nach Lieferant, mit Fehlmenge und letztem Einkaufspreis.
- **Lagerwert** zu Einkaufspreisen netto.
- Tab „Lager“ auf der Artikelseite (Bestand, Reservierungen, Bewegungen, Umbuchen mit Grund; bei Artikeln
  mit Varianten je Variante), Bestand und Verfügbar als Kennzahlen im Kopf des Artikels, Widget
  „Lager“ für das Dashboard.
- **Mit dem Modul Aufträge (ab 0.5, optional):** Bestätigte und laufende Aufträge
  reservieren ihre Artikel (verfügbar = Bestand − reserviert, Mindestbestand und
  Bestellvorschlag danach). Jeder Lieferschein bucht seine Mengen ab, der Rest bleibt reserviert
  (seit 0.84); ohne Lieferschein geht alles beim Abschluss ab. Ein Storno bucht zurück. Tab „Lager“ am Auftrag.
- **Mit dem Modul Eingangsrechnungen (ab 0.8, optional):** Wareneingang mit einer gebuchten
  Rechnung desselben Lieferanten verknüpfen (auch nach dem Buchen, auch mehrere Wareneingänge
  je Rechnung), „Positionen übernehmen“ mit den offenen Mengen, Hinweise bei Mengen über der
  Rechnung. Tab „Lager“ an der Rechnung (seit 0.5, Eingangsrechnungen ab 0.10) mit
  berechnet, eingegangen und offen je Artikel, „Wareneingang anlegen“ und „Wareneingang
  zuordnen“. Das Buchen der Rechnung bucht nichts ein;
  ein Storno der Rechnung löst die Verknüpfung.

## Für andere Module

```python
from auvo_erp_lager import public

found = await public.stock(session, [item_id])
found[item_id].stock, found[item_id].min_stock, found[item_id].tracked
found[item_id].reserved, found[item_id].available   # seit 0.2 (offene Aufträge)
```

Wird ein Auftrag über `auvo_erp_auftraege.public.remove_order` endgültig entfernt (seit 0.52,
Testbestellungen), löscht der Haken seine Bewegungen und seinen Stand, als hätte es ihn nie
gegeben. Das braucht die Rolle der Tabelleneigentümerin, weil die App Bewegungen nicht löschen
darf; wurde eine Bewegung von Hand storniert, bricht er ab.

## Installation und Tests

Das Modul gehört zu [AuVo ERP](../../README.md) und wird mit dem Workspace installiert
(`uv sync` im Wurzelordner, siehe [`docs/entwicklung.md`](../../docs/entwicklung.md)). Danach
unter Einstellungen → Module je Mandant einschalten und den Rollen die Rechte geben.

Rechte für die Rollen: `lager.read` (ansehen), `lager.write` (Wareneingang, Korrekturen,
Lagerangaben, zählen), `lager.inventory` (Inventur abschließen oder verwerfen). Die Zählliste als
PDF braucht LibreOffice wie der Kern.

```bash
cd backend
uv run pytest ../modules/lager/tests     # eigener Lauf je Modul, Testdatenbank wie im Kern
```

## Für Entwickler

Es gelten die Regeln aus [`docs/entwicklung.md`](../../docs/entwicklung.md) und [`docs/module.md`](../../docs/module.md) des Repositorys.

- Nur `auvo_erp.core_api`, `auvo_erp.modules`, `auvo_erp_artikel.public` und im Frontend
  `@auvo/core` verwenden. Artikel ist Pflicht (`depends`); Artikel werden nur über ihre ID
  angesprochen (kein Fremdschlüssel), Belege halten Nummer und Bezeichnung als Kopie fest.
- **Ein Lager je Mandant**. **Der Bestand wird nie gespeichert**,
  sondern aus `lager_movements` summiert (`service.stock_of`). Bewegungen sind nur anfügbar:
  Die Migration entzieht `auvo_app` UPDATE, DELETE und TRUNCATE; Fehler werden mit einer
  Gegenbuchung berichtigt (Storno, Korrektur). Neue Bewegungsarten in `MOVEMENT_KINDS` und im
  CHECK der Migration.
- **Lagerfähig** sind Produkte ohne Varianten und einzelne Varianten (`artikel.list_products`);
  bei Artikeln mit Varianten führen die Varianten den Bestand. Leistungen haben keinen Bestand.
  Ohne Zeile in `lager_stock_items` gilt: geführt, ohne Mindestbestand und Lagerplatz.
- **Negativer Bestand ist erlaubt**, Antworten liefern dann
  `warnings`.
- **Wareneingang:** Entwurf → gebucht (Nummer `lager.wareneingang`, Zugänge) → storniert
  (Gegenbuchungen). Gebucht ist unveränderbar; den Scan des Lieferscheins (PDF/PNG/JPEG,
  20 MB, Dateiablage „document“, Prüfsumme) darf man nach dem Buchen nur noch anhängen, wenn
  keiner da ist. Keine Texterkennung.
- **Inventur:** höchstens eine offen (Index `uq_lager_inventories_open`). Start hält den
  Sollbestand fest; der Abschluss bucht je gezählter Position die Differenz zum Bestand **zum
  Zeitpunkt des Abschlusses** (Bewegungen während der Inventur bleiben erhalten), nicht
  Gezähltes bleibt unverändert. Zählliste als PDF (Belegart `lager.zaehlliste`, Vorlage im
  Code: `counting.py`) und CSV, ohne Soll (Blindzählung) oder mit.
- Lagerwert = positiver Bestand × Einkaufspreis netto aus Artikel (Varianten erben ihn);
  Artikel ohne Preis werden gezählt, nicht bewertet.
- Karte „Lager“ auf der Artikelseite über `slotCards["artikel.item"]` (Kern 0.34, Artikel 0.5).
- Spalten „Bestand“ und „Verfügbar“ in der Artikelliste über `listColumns["artikel.items"]` (seit 0.51, `GET /stock/items?ids=…`, eine Anfrage für beide Spalten; Grundartikel: Summe der Varianten).
- **Aufträge (seit 0.2, `orders.py`):** optional (`try: import`,
  `orders.installed` verlangt Aufträge ab 0.5 mit `register_order_hook`); `register`
  meldet `orders.OrderHook` an, Aufträge ruft ihn nur auf, wo das Lager aktiv ist, in der
  eigenen Transaktion. Regel: Soll je Auftrag = `orders.target`: das Gelieferte, bei „erledigt“
  alles, was nicht entfällt, bei Storno 0 (Lieferschein von vor 0.84: ganzer Auftrag); gebucht wird die Differenz
  zu den Bewegungen mit `source="auftraege.order"` (also mehrfach aufrufbar, jede Änderung
  gleicht sofort ab). Ohne Lieferschein erledigt und wieder geöffnet bleibt ausgebucht. Stand je Auftrag in `lager_orders`
  (`issued_at`, `exempt`): Ein Lieferschein, den das Lager nicht mitbekommen hat (vor 0.2 oder
  Lager abgeschaltet), wird nie nachträglich ausgebucht. Reserviert = Artikelmengen
  bestätigter/laufender Aufträge, soweit noch nicht geliefert (`orders.reservations`,
  aus `auftraege.public.open_order_items`), nur geführte Artikel. **Verfügbar = Bestand −
  reserviert**; Mindestbestand, Nachbestellen, Filter und Widget messen am verfügbaren
  Bestand. Tab am Auftrag über `slotTabs["auftraege.order"]` (bis 0.6 Karte) (`GET /orders/{id}`).
- **Bestellungen (seit 0.72):** `public.register_purchase_source` meldet bestellte, noch nicht
  gelieferte Mengen; der Bestellvorschlag (`public.needs`) zieht sie ab. `public.create_receipt`
  legt einen Wareneingang zur Bestellung an.
- **Reservierungen anderer Module (seit 0.48):** `public.register_reservation_source(modul_id,
  fn)` meldet eine Quelle an; `fn(session, item_ids)` liefert `(item_id, Reservation)` mit
  `kind` und `link` für die Artikelseite. Gezählt wird nur, wo das Modul aktiv ist; die Mengen
  mindern den verfügbaren Bestand wie Aufträge (Produktion meldet ihr offenes Material an).
- **Eingangsrechnungen (seit 0.3, `invoices.py`):** optional
  (`invoices.installed` verlangt Eingangsrechnungen ab 0.8 mit `register_invoice_hook`).
  `lager_receipts.invoice_id` (ohne Fremdschlüssel) und `invoice_number` (Kopie); verknüpft
  werden nur gebuchte, nicht stornierte Rechnungen (keine Gutschriften) desselben
  Lieferanten, auch nach dem Buchen des Wareneingangs (`PUT /receipts/{id}/invoice`, ändert
  keinen Bestand, Audit-Log). Mehrere Wareneingänge je Rechnung. Abgleich je Artikel:
  berechnet = Positionen mit Artikel in der Einheit des Artikels (lagerfähig, geführt; andere
  Einheit nur als Hinweis), eingegangen = gebuchte verknüpfte Wareneingänge, offen = Rest.
  Das Buchen der Rechnung bucht **nichts** ein (nur Hinweis); der Haken löst beim Storno der
  Rechnung die Verknüpfung. Abweichungen (mehr als berechnet, nicht in der Rechnung) sind nur
  Hinweise (`ReceiptOut.invoice_hints`). Gutschriften und Rücksendungen nicht (Korrektur).
  Karte an der Rechnung über `slotCards["eingangsrechnungen.invoice"]` (`GET /invoices/{id}`,
  `POST /invoices/{id}/receipt` legt einen Entwurf mit den offenen Mengen an).
- Tests mit Aufträgen (`tests/test_auftraege.py`) laden Angebote und Aufträge und
  überspringen sich ohne Aufträge 0.5; Tests mit Eingangsrechnungen
  (`tests/test_eingangsrechnungen.py`) überspringen sich ohne Eingangsrechnungen 0.8.
- Migrationen in `src/auvo_erp_lager/migrations` (Revisionen `lNNN_…`, Zweig `lager`).
## Offen

- Mit Eingangsrechnungen: Packungseinheiten umrechnen (bisher nur gleiche Einheit),
  Rücksendungen über Gutschriften.
- Bewegungen nach Frist aufräumen (`ctx.add_purge`, als Eigentümerin), erst mit dem
  Löschkonzept.
- Mehrere Lager, Chargen und Seriennummern: bewusst nicht.

## Lizenz

GPL-3.0-or-later, siehe [`LICENSE`](../../LICENSE).
