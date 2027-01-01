# AuVo ERP – Dolibarr-Import

Modul für [AuVo ERP](../../README.md): übernimmt Kunden, Lieferanten,
Ansprechpartner, Zusatzfelder, Artikel mit Varianten und Kundenrechnungen aus einer
Dolibarr-Datenbank (getestet für Dolibarr 24 mit MariaDB). Lizenz: GPL-3.0-or-later.

> **Stand:** in Entwicklung (0.x). Änderungen ab 0.41:
> [`CHANGELOG.md`](../../CHANGELOG.md) des Repositorys, frühere Versionen des Moduls:
> [`CHANGELOG.md`](CHANGELOG.md).

Braucht Kern ≥ 0.18, Artikel ≥ 0.2 und Rechnungen ≥ 0.3.

## Einrichten

1. In MariaDB einen Benutzer nur zum Lesen anlegen, der sich nur vom AuVo-Server anmelden darf:

   ```sql
   CREATE USER 'auvo_import'@'<IP des AuVo-Servers>' IDENTIFIED BY '<neues Passwort>';
   GRANT SELECT ON <dolibarr-datenbank>.* TO 'auvo_import'@'<IP des AuVo-Servers>';
   ```

2. Den Ordner `documents/facture` von Dolibarr auf den AuVo-Server kopieren (Original-PDFs).
3. In `~/.auvo-db.env` (nie ins Repository):

   ```
   AUVO_DOLIBARR_URL=mysql://auvo_import:<passwort>@<host>:3306/<datenbank>
   AUVO_DOLIBARR_DOCUMENTS=/pfad/zur/kopie/documents
   # optional: AUVO_DOLIBARR_PREFIX=llx_  AUVO_DOLIBARR_ENTITY=1
   ```

   Im Betrieb (`deploy/production`) stehen die Zeilen in `/etc/auvo-erp/auvo-erp.env`. Der Dienst
   läuft als `auvo-erp` und sieht nichts unter `/home`: die Kopie z. B. nach
   `/var/lib/auvo-erp/dolibarr` legen und für diesen Benutzer lesbar machen.

4. Modul installieren, API neu starten, Frontend-Teile kopieren (`auvo-erp modules frontend`).

## Ablauf

Seite **Dolibarr-Import** (Recht `dolibarr.import`, Zwei-Faktor-Pflicht). Jeder Schritt erst als
Probelauf (alles wird zurückgerollt, Bericht mit neu/geändert/abgelehnt und Gründen), dann
übernehmen. Wiederholbar: Datensätze tragen ihre Dolibarr-ID, ein zweiter Lauf aktualisiert.

1. **Kunden und Lieferanten**: Kundennummer bleibt (Kreis „party“ läuft danach weiter, bei rein
   numerischen Nummern mit gleicher Stellenzahl); Lieferanten, auch wenn sie zugleich Kunde sind,
   bekommen eine neue Nummer aus dem Kreis „Lieferantennummern“ (ab 100001, alte Kundennummer in
   den Notizen),
   Lieferantennummer als eigenes Feld; Ansprechpartner, Rechnungsanschrift, Zahlungsziel,
   ausgewählte Zusatzfelder als eigene Felder (Gruppe „Aus Dolibarr“); inaktive archiviert.
   Ungültige E-Mail-Adressen und unvollständige Anschriften landen als Hinweis bzw. in den Notizen.
   Kundennummern unter „Nicht übernehmen“ (z. B. Testkunden) werden ausgelassen und zählen nicht
   für den Nummernkreis. Felder der Dolibarr-Module AuvoERechnung/AuvoRechnungsimport:
   `lfxleitwegid` → Leitweg-ID, `lfxeformat` → Rechnungsformat (leer/0/auto: XRechnung mit
   Leitweg-ID, sonst ZUGFeRD; `zugferd`; `xrechnung`, `xrechnung_cii`, `xrechnung_ubl` →
   XRechnung), `lfxsupplierno` → eigenes Feld „Unsere Lieferantennummer beim Kunden“,
   `auvori_customer_no` entfällt. Bankverbindungen (`llx_societe_rib`, nur Bankkonten, keine Karten
   oder Zahlungsdienste) kommen mit: IBAN, BIC, Kontoinhaber, Bezeichnung und Bankname als Notiz;
   Konten nur mit Kontonummer/BLZ und ungültige IBAN/BIC als Hinweis. SEPA-Mandate nicht.
2. **Artikel**: Grundartikel mit Varianten (Merkmale und Ausprägungen nach Namen, Preis jeder
   Variante fest aus Dolibarr), Warengruppe aus der ersten Kategorie, ohne Bestände; weder Ver-
   noch Einkauf → archiviert (Grundartikel nur, wenn auch keine Variante verkäuflich oder
   einkaufbar ist). Steuersätze außer 0/7/19 % werden abgelehnt. Von Dolibarr selbst
   vergebene Barcodes (12 Ziffern, Präfix 02) entfallen mit einem Sammelhinweis, echte EANs
   werden geprüft übernommen.
3. **Rechnungen**: festgeschriebene Rechnungen, Anzahlungs-, Ersatz- und Situationsrechnungen
   (als Rechnung) und Gutschriften (als Rechnungskorrektur mit Bezug) mit Original-PDF, Positionen
   (brutto aus Netto und Steuersatz, Summen aus Dolibarr), Zahlungen mit Datum und Art und
   Verrechnungen von Gutschriften; aufgegebene Rechnungen als storniert. Entwürfe und Proforma
   werden nur aufgelistet. Rechnungsnummern unter „Nicht übernehmen“ (z. B. Testbelege) werden
   ausgelassen und zählen nicht für den Nummernkreis. Zum Schluss legt der Import den Rechnungsnummernkreis hinter den
   höchsten alten Zählerstand (Maske des Dolibarr-Moduls „Mercure“, auch global eingestellt; sonst
   aus den Nummern selbst erkannt, z. B. R202600196 → R{yyyy}{00000}).

4. **Bankverbindungen (nachträglich)**: ergänzt nur die Bankverbindungen bei schon übernommenen
   Kunden, ohne Stammdaten aus Dolibarr neu zu schreiben (in AuVo Geändertes bleibt). Vorhandene
   IBANs bleiben, wie sie sind; gelöscht wird nichts. Kunden, die noch nicht übernommen sind,
   werden nur gemeldet.

Lieferantenrechnungen werden nicht übernommen.

## Installation und Tests

Das Modul gehört zu [AuVo ERP](../../README.md) und wird mit dem Workspace installiert
(`uv sync` im Wurzelordner, siehe [`docs/entwicklung.md`](../../docs/entwicklung.md)). Danach
unter Einstellungen → Module je Mandant einschalten und den Rollen die Rechte geben.

Die Tests bilden Dolibarr mit `MemorySource` nach (erfundene Daten); eine MariaDB ist nicht nötig.

```bash
cd backend
uv run pytest ../modules/dolibarr-import/tests     # eigener Lauf je Modul, Testdatenbank wie im Kern
```

## Für Entwickler

Es gelten die Regeln aus [`docs/entwicklung.md`](../../docs/entwicklung.md) und [`docs/module.md`](../../docs/module.md) des Repositorys.

- Schreiben nur über `auvo_erp.core_api` (`import_party`, `ensure_field_definition`,
  `reserve_numbers`), `auvo_erp_artikel.public` (`import_item`) und
  `auvo_erp_rechnungen.public` (`import_legacy`, `import_offset`). Keine eigenen Tabellen.
- **Zugang zu Dolibarr:** `AUVO_DOLIBARR_URL` steht in `~/.auvo-db.env` und enthält ein Passwort:
  nie lesen, ausgeben oder in Meldungen übernehmen (`SourceError` nennt nur Fehlercode und Text
  von MariaDB). Verbindung nur lesend (`SET SESSION TRANSACTION READ ONLY`, Benutzer mit SELECT).
- Nie echte Dolibarr-Daten oder PDFs ins Repository; Testdaten sind erfunden (`tests/conftest.py`).
- Aufbau: `source.py` liest Tabellen roh (`Source.rows(table, where)`, nur Tabellen aus
  `TABLES`), `mapping.py` wandelt ohne Datenbank um (reine Funktionen, dort testen),
  `runner.py` führt die Schritte aus (je Datensatz ein Savepoint, Bericht nur mit einfachen
  Werten, weil nach dem Zurückrollen Objekte ablaufen), `api.py` entscheidet Probelauf
  (rollback) oder Übernahme (commit).
- Tests ersetzen `api._open` und `api.load_settings` (Fixture `dolibarr`), `MemorySource` mit
  Tabellen aus `dolibarr_tables`; neue Dolibarr-Spalten dort ergänzen.
- Spalten aus Dolibarr immer mit `.get` lesen: je nach Version fehlen manche.
- Freitext an Artikel nicht als `null` senden (Artikel 0.2.0 lehnt das mit Serverfehler ab),
  deshalb lässt `mapping.items` leere Angaben weg.
## Offen

- SEPA-Lastschriftmandate (`rum`, `date_rum`, `frstrecur` in `llx_societe_rib`) erst mit einem
  Modul für Lastschriften.
- Zusatzfelder von Artikeln und Rechnungen; Liefer- und Postanschriften (Dolibarr-Kontakte mit
  Anschrift); Dokumente außer Rechnungen (Angebote, Aufträge); Mehrere Dolibarr-Mandanten.
- Erst nach dem ersten echten Probelauf: Zuordnungen (Einheiten, Zahlungsarten, Rechtsformen),
  die echte Daten brauchen.

## Lizenz

GPL-3.0-or-later, siehe [`LICENSE`](../../LICENSE).
