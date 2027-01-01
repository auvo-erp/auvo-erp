# Änderungen – Modul dolibarr-import

Neueste Version oben. **Bis hier war das Modul ein eigenes Repository mit eigener Version.** Ab 0.41 haben Kern und Module eine gemeinsame Version; Änderungen stehen in [`CHANGELOG.md`](../../CHANGELOG.md) im Wurzelordner.

## 0.2.2 – braucht Kern 0.35

Rückfrage vor dem Übernehmen über `useDialog` statt `window.confirm`. CI nur für Pull Requests (und von Hand), testet gegen gleichnamige Branches.

## 0.2.1 – braucht Kern 0.31

Menüeintrag im Bereich „System“ der Sidebar.

## 0.2.0 – braucht Kern 0.22

Bankverbindungen aus `llx_societe_rib` (`m.bank_account()`: nur `type = 'ban'` oder ohne Spalte, IBAN aus `iban_prefix`, BIC geprüft und sonst weggelassen, Inhaber `proprio`, Notiz „Bezeichnung · Bank“, Standardkonto zuerst). Im Schritt Kunden über `import_party(..., bank_accounts=…)` (Warnungen des Kerns in den Bericht), dazu eigener Schritt `/bank-accounts` für schon übernommene Kunden über `add_party_bank_account` (ändert keine Stammdaten, legt nichts doppelt an, ändert vorhandene nicht). Anzahl in der Übersicht (`bank_accounts`).

## 0.1.0

Seite „Dolibarr-Import“ mit Verbindungsprüfung, Anzahlen und Auswahl der Zusatzfelder; Schritte Kunden/Lieferanten (mit Ansprechpartnern, Anschrift, Zahlungsziel, Zusatzfeldern, Lieferantennummer, Kundennummern behalten und Kreis anpassen), Artikel (mit Varianten zu festen Preisen, Warengruppe), Rechnungen in Paketen (Original-PDF, Zahlungen, Gutschriften als Rechnungskorrektur mit Verrechnung, aufgegebene als storniert, Entwürfe nur gemeldet) und Nummernkreis der Rechnungen nach der Dolibarr-Maske; jeweils Probelauf und Übernahme mit Bericht. Recht `dolibarr.import` (Zwei-Faktor). Nach dem ersten echten Probelauf (6.12.2026): Kundennummern auslassen (`skip`, zählen nicht für den Nummernkreis), Felder aus den Dolibarr-Modulen `dolibarr-auvo-*` zugeordnet (`MASTER_DATA_FIELDS`, `RENAMED_FIELDS`, `SKIPPED_FIELDS` in `mapping.py`; Leitweg-ID und Rechnungsformat in die Stammdaten, „auto“ wird je nach Leitweg-ID fest XRechnung oder ZUGFeRD, die Syntax UBL geht verloren und wird gemeldet). Lieferanten (auch zugleich Kunden) ohne Nummer, der Kern vergibt sie aus dem Kreis `supplier` (braucht Kern 0.18); alte Kundennummer in die Notizen. Interne Dolibarr-Barcodes (12 Ziffern, Präfix 02, auch mit zufällig gültiger Prüfziffer) werden weggelassen und im Bericht nur gezählt (`internal_barcode()`). Grundartikel bleiben aktiv, solange eine Variante verkäuflich oder einkaufbar ist (in Dolibarr ist der Grundartikel oft selbst „nicht verkäuflich“). Rechnungen auslassen (`skip` bei `/invoices` und `/invoices/finish`, z. B. Testbelege 000001/000002); Zahlungen alter Rechnungen, die in Dolibarr fehlen, werden in AuVo von Hand nachgetragen. Rechnungsmaske: `const` auch mit entity 0 (Mandant geht vor), Masken mit Versatz/Rücksetzmonat, sonst `infer_mask()` aus den Nummern; der Bericht nennt das Nummernmodul (`invoice_numbering()`).
