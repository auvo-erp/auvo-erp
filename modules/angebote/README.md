# AuVo ERP – Modul Angebote

Angebote für [AuVo ERP](../../README.md) (GPL-3.0). Braucht das Modul
[Artikel](../artikel/README.md).

> **Stand:** in Entwicklung (0.x). Änderungen ab 0.41:
> [`CHANGELOG.md`](../../CHANGELOG.md) des Repositorys, frühere Versionen des Moduls:
> [`CHANGELOG.md`](CHANGELOG.md).

- **Angebot:** Kunde und Ansprechpartner aus dem Kundenstamm, Angebotsdatum, gültig bis
  (Vorschlag: Datum + Gültigkeit aus Einstellungen → Module → Angebote, Standard 30 Tage), Betreff, Einleitung,
  Schlusstext, Gesamtrabatt in %, interne Notizen, eigene Felder (Objekt „Angebot“).
- **Positionen:** Artikel (Angaben werden kopiert; Preis aus dem Artikel mit Staffel über alle
  Varianten eines Grundartikels oder eigener Preis), freie Positionen, Überschriften, Texte und
  Zwischensummen; Menge, Einheit, Einzelpreis brutto, Rabatt in %, Umsatzsteuer 0/7/19 %.
- **Rechnen** (Regeln des Kerns, gleich für Aufträge und Rechnungen): brutto. Position = Menge × Preis − Rabatt, auf Cent. Gesamtrabatt je
  Steuersatz, Umsatzsteuer je Satz aus dem Bruttobetrag herausgerechnet. Kleinunternehmer
  (Firmendaten im Kern): keine Umsatzsteuer, Hinweis im Beleg.
- **Ohne Umsatzsteuer (seit 0.96):** Karte „Umsatzsteuer“ für EU, Drittland, § 13b UStG und andere
  Befreiungen; Preise netto, Pflichttext im Beleg, der Auftrag übernimmt den Fall.
- **Ablauf:** Entwurf (ohne Nummer, änderbar, PDF-Vorschau) → Freigeben (Nummer aus dem
  Nummernkreis „Angebote“, Standard `A{jahr}{nr:05}`, PDF wird gespeichert, danach gesperrt)
  → Angenommen oder Abgelehnt (zurücknehmbar). Abgelaufen = offen und Gültigkeit vorbei.
  „Neue Version“ kopiert ein freigegebenes Angebot als Entwurf; bei der Freigabe bekommt es die
  Nummer mit `-2`, `-3` … und ersetzt das alte. „Kopieren“ legt ein neues Angebot an, auf
  Wunsch für einen anderen Kunden, mit aktuellen Artikelpreisen.
- **Versand:** per Mail über das Konto „Angebote und Aufträge“ (Rückfall „Allgemein“), PDF als
  Anhang; ein Entwurf wird dabei freigegeben.
- **Online annehmen** (seit 0.86, mit dem Modul [Kundenportal](../portal/README.md)): Die Mail
  enthält einen Link, der Kunde nimmt an oder lehnt ab. Firmenkunden über „Angebot annehmen“,
  Privatkunden über „Zahlungspflichtig bestellen“, sobald die Rechtstexte hinterlegt sind. Der Tab
  „Online“ zeigt Versand und Antworten. Je Position lässt sich „Individuell angefertigt“ ankreuzen
  (nur bei Privatkunden sichtbar): Dafür gibt es dann kein Widerrufsrecht.
  Angemeldete Kunden sehen im Portal alle gesendeten und entschiedenen Angebote (seit 0.87).
- **Beleg:** Belegart „Angebot“ mit mitgelieferter Vorlage (im Code erzeugt), eigene Vorlagen
  unter Einstellungen → Dokumentvorlagen. Platzhalter wie in Dolibarr (`{object_ref}`,
  `{object_date_end}`, `{object_total_ttc_locale}` …), Schleifen `lines` (Positionen),
  `summary` (Zwischensumme und Rabatt, nur mit Gesamtrabatt) und `vats` (Steuer je Satz).
- **Kundenakte:** Karte „Angebote“ mit offenen Angeboten, abgelaufenen, Annahmen und
  Annahmequote der letzten 12 Monate, den letzten Angeboten und „Neues Angebot“.
- **Dashboard (seit 0.5, Kern 0.32):** Widget „Offene Angebote“ mit Summen, Annahmequote und
  den Angeboten, die zuerst ablaufen.
- **Seiten (seit 0.6, Kern 0.39):** Liste mit Suche, Status-Filtern und Seitenblättern;
  Angebotsseite mit stehendem Kopf (Nummer, Status, Brutto, gültig bis, Aktionen, Speichern)
  und Tabs Angaben, Positionen, Verlauf; Unterpunkt „Textbausteine“ in der Sidebar.
- **Textbausteine** für Einleitung, Schluss und Textpositionen.
- **Rechte:** `angebote.read`, `angebote.write`.

## Für andere Module

Aufträge oder Rechnungen nutzen nur `auvo_erp_angebote.public`:

```python
from auvo_erp_angebote import public

info = await public.get_quote(session, quote_id)            # QuoteInfo mit Positionen
quotes = await public.quotes_for_party(session, party_id)   # ohne ersetzte, neueste zuerst
info = await public.accept_quote(session, quote_id)         # angenommen (z. B. Auftrag angelegt)
```

- **Haken** (seit 0.68): `public.register_quote_hook("<id>", hook)` in `register()`; der Haken
  erfährt vom Versand, von der Entscheidung und von neuen Versionen (Ereignisse in `hooks.py`).
- **Tabs** (seit 0.68): Auf der Angebotsseite zeigen andere Module eigene Tabs am Platz
  `angebote.quote` (`slotTabs`); `id` ist das gespeicherte Angebot, auch ein Entwurf.

## Installation und Tests

Das Modul gehört zu [AuVo ERP](../../README.md) und wird mit dem Workspace installiert
(`uv sync` im Wurzelordner, siehe [`docs/entwicklung.md`](../../docs/entwicklung.md)). Danach
unter Einstellungen → Module je Mandant einschalten und den Rollen die Rechte geben.

PDF-Belege brauchen LibreOffice wie der Kern.

```bash
cd backend
uv run pytest ../modules/angebote/tests     # eigener Lauf je Modul, Testdatenbank wie im Kern
```

## Für Entwickler

Es gelten die Regeln aus [`docs/entwicklung.md`](../../docs/entwicklung.md) und [`docs/module.md`](../../docs/module.md) des Repositorys.

- Nur `auvo_erp.core_api`, `auvo_erp.modules`, `auvo_erp_artikel.public` und im Frontend
  `@auvo/core` verwenden (plus die REST-API `/api/parties` für die Kundenauswahl).
- Tabellen mit Präfix `angebote_`, Migrationen in `src/auvo_erp_angebote/migrations`
  (Revisionen `gNNN_…`, Zweig `angebote`). Keine Fremdschlüssel auf Tabellen des Moduls
  Artikel: `item_id` ohne FK, Angaben als Kopie.
- Rechenregeln, Belegzeilen, Vorlage mit Positionen und Positionseditor kommen aus dem Kern
  (`core_api.compute_totals`, `line_values`, `line_document_template`; `@auvo/core`:
  `LinesEditor`, `LineTotals`, `previewTotals`). Nicht im Modul nachbauen.
- `online.py`: Verbindung zum Kundenportal, das optional bleibt. Annahme und neue Version sperren die
  Zeile des Angebots, damit nicht beides zugleich gilt.
- Freigegebene Angebote nie ändern (nur Notizen); das gespeicherte PDF bleibt unverändert.
- Vorlage `template.py` (Kopfangaben für die Kern-Vorlage); neue Platzhalter in `VARIABLES` beschreiben, sonst
  gelten sie beim Hochladen eigener Vorlagen als unbekannt.

- Freitext-Schemas (`_text`): Länge am inneren `str` prüfen, nicht an `str | None` (sonst
  scheitert `null` mit einem Serverfehler).

## Offen

- Karte „Angebote“ in der Kundenakte (braucht einen Erweiterungspunkt im Kern).
- Mailvorlagen für den Versand (Zwecke und Vorlagen aus Modulen im Kern noch offen).
- Dolibarr-Import alter Angebote (`dolibarr_id` steht bereit); Positionen per Ziehen sortieren;
  optionale Positionen/Alternativen; Bedingungen in Vorlagen (`[!-- IF … --]`).

## Lizenz

GPL-3.0-or-later, siehe [`LICENSE`](../../LICENSE).
