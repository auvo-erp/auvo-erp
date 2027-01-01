# Änderungen – Modul bank

Neueste Version oben. **Bis hier war das Modul ein eigenes Repository mit eigener Version.** Ab 0.41 haben Kern und Module eine gemeinsame Version; Änderungen stehen in [`CHANGELOG.md`](../../CHANGELOG.md) im Wurzelordner.

## 0.8.0 – braucht Kern 0.39

Neuer Seitenaufbau. „Bank“ zeigt die offenen Buchungen, Erledigt, Konten und Regeln sind Unterpunkte in der Sidebar (statt Tabs; `tabs.ts` entfällt). Offene und erledigte Buchungen mit `SearchBar`, Seitenblättern (`LINES_PAGE`, 50 je Seite, vorher bis zu 200 ohne Blättern) und Zustand in der Adresse (`useListParams`: `q`, `zeige`, `ab`); Erledigt filtert über `FilterChips`. Rückfragen (privat markieren, rückgängig machen, Regel löschen) über `useDialog`. CI gegen gleichnamige Branches.

## 0.7.0 – Buchhaltung 0.1 statt Konten

Konten für Buchungen ohne Beleg und Regeln über `auvo_erp_buchhaltung.public` und nur, wo das Modul `buchhaltung` aktiv ist (vorher Modul Konten, jetzt Teil der Buchhaltung). CI holt `auvo-erp-buchhaltung` statt `auvo-erp-konten` und läuft nur für Pull Requests. Testkunden mit Rechnungsformat „Nur PDF“ (Rechnungen ab 0.11 erzeugen sonst ZUGFeRD und brauchen den KoSIT-Prüfdienst), Firmendaten mit USt-IdNr.

## 0.6.0 – braucht Kern 0.32

Widget „Bankbuchungen“ für das Dashboard (`GET /api/bank/dashboard?limit&only_open&stale_days`, `DashboardWidgets.tsx`): letzte Buchungen der Firma mit Zustand (offen, Rechnungsnummern, Konto, Umbuchung), Zahl der offenen und der nicht kontierten (nur mit Modul Konten) und Konten, deren letzter Auszug älter als 7 Tage ist. Bewusst ohne Kontostände (entschieden 11.12.2026): Auf den Konten liegen auch private Buchungen, der Saldo ist für die Firma nicht aussagekräftig. Erledigt öffnet mit `?zeige=unassigned` den Filter „Nicht kontiert“.

## 0.5.1 – braucht Kern 0.31

Menüeintrag im Bereich „Finanzen“ der Sidebar.

## 0.5.0 – entschieden 10.12.2026

PayPal-Konten (`kind = 'paypal'`, E-Mail statt IBAN, CHECK `ck_bank_accounts_ident`) und rein geschäftliche Konten (`business_only`: nichts privat). PayPal-CSV (`paypal.py`, ohne Datenbank): abgeschlossene Zeilen mit Wirkung auf das Guthaben, Brutto und Gebühr als zwei Buchungen, Prüfsumme aus dem Transaktionscode (`row_hash`, Gebühr mit `:fee`). Gebühren beim Einlesen erledigt (`other`, Konto aus der Einstellung `paypal_fee_account`, Standard 4970, ohne Steuer; ohne Modul Konten Notiz). `counterparty_email` (Inhaltsspalte), Regeln nach E-Mail (`kind = 'email'`, mit Kunde erlaubt; `learn_partner` lernt sie beim Zuordnen, `ensure_counterparty_rule` beim Merken). Umbuchung PayPal ↔ Bank: PayPal-Seite ohne E-Mail und keine Gebühr, Bankseite nennt „PayPal“; solche Bankbuchungen sind geschäftlich, sobald es ein PayPal-Konto gibt (Grund `paypal`). `POST /imports` mit optionalem `account_id` (bei mehreren PayPal-Konten). Migration `b003_paypal`.

## 0.4.0 – entschieden 10.12.2026

Ausgänge einlesen und einordnen (privat nur als Prüfsumme wie Eingänge); Ausgänge bezahlen Eingangsrechnungen, Eingänge erstatten Lieferanten-Gutschriften (`POST /lines/{id}/purchases`, Skonto als Zahlung `skonto`, Gegenkonto beim Lieferanten gelernt), erfasste Zahlungen beider Module (`module` in `bank_line_payments`); ohne Beleg mit Konto aus dem Modul Konten und wählbarem Steuersatz (`account`, `tax_rate`, ohne Modul Konten Notiz Pflicht), Regeln mit Konto und Steuersatz („Für dieses Gegenkonto merken“); Umbuchung zwischen eigenen Konten (`result = 'transfer'`, `transfer_line_id`, Rückgängig öffnet beide); Filter Eingang/Ausgang und „Nicht kontiert“; Schnittstelle `auvo_erp_bank.public` (`account_bookings`, `unsettled_count`) für die EÜR. Eingangsrechnungen und Konten optional (`links.py`). Migration `b002_ausgaenge`.

## 0.3.0 – braucht Kern 0.24

Löschlauf nach Aufbewahrungsfrist (`service.purge`, über `ctx.add_purge("lines", …)`, läuft mit `auvo-erp purge`): Buchungen 8 Jahre nach Ende des Buchungsjahres (private nach dem Einlesedatum, sie haben keinen Buchungstag), Verknüpfungen zu Zahlungen gehen mit, die Zahlungen an den Rechnungen bleiben. Frist als Einstellung `retention_years` (mindestens 8, höchstens 30).

## 0.2.0 – braucht Kern 0.23

Kunden über ihre Bankverbindungen im Kundenstamm erkennen (`core_api.parties_by_iban`, je Lauf zwischengespeichert, archivierte nicht); gehört das Konto mehreren Kunden, werden deren offene Rechnungen angeboten, aber keine vorausgewählt und kein Kunde über den Namen geraten (`shared_iban`, Grund `iban_shared`). Beim Zuordnen wird das Gegenkonto als Bankverbindung beim Kunden gespeichert statt als Regel (Inhaber = Gegenseite, Notiz „aus Kontoauszug vom …“), nur mit `parties.write` (`core_api.has_permission`; ohne Recht still nicht gelernt, Haken ausgeblendet). `POST /api/bank/rules/migrate` (Knopf unter Regeln, braucht zusätzlich `parties.write`) übernimmt geschäftliche IBAN-Regeln mit Kunde und löscht sie; ungültige bleiben und werden gemeldet; wiederholbar. Neue IBAN-Regeln mit Kunde lehnt die API ab (Textregeln mit Kunde gehen weiter). Alte Regeln mit Kunde gelten bis zur Übernahme.

## 0.1.0 – braucht Kern 0.21, Rechnungen 0.5

Konten mit IBAN, CAMT.052/053 einlesen (nur Eingänge, gebucht, EUR), Prüfsumme gegen doppelte Buchungen, Einordnung geschäftlich/privat mit Regeln (IBAN, Text), gelernten Kundenkonten und Namen, Vorschläge (Rechnungsnummer im Text, Kunde, Betrag, Skonto, erfasste Zahlungen), Zuordnung zu einer oder mehreren Rechnungen mit Ausbuchen des Rests, erfasste Zahlungen zuordnen, ohne Rechnung, privat (Inhalt gelöscht), private doch übernehmen (signiert), Rückgängig, Kontostand laut Auszug, Einstellung Datumsabweichung. Oberfläche: Bank → Offene Buchungen, Erledigt, Konten, Regeln.
