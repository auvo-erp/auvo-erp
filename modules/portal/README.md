# AuVo ERP – Modul Kundenportal

Kundenportal für [AuVo ERP](../../README.md) (GPL-3.0), seit 0.85. Kunden öffnen einen einzelnen
Vorgang über einen Link aus der Mail und antworten dort. Braucht kein anderes Modul; die Vorgänge
liefern andere Module: [Aufträge](../auftraege/README.md) die Freigabe von Dateien,
[Angebote](../angebote/README.md) die Annahme, [Rechnungen](../rechnungen/README.md) ihre PDFs. Änderungen: [`CHANGELOG.md`](../../CHANGELOG.md).

- **Ein Link, ein Vorgang:** kein Konto, kein Passwort. Der Link zeigt nur diesen Vorgang, sonst
  nichts vom Kunden. Er läuft ab (Standard 60 Tage) und lässt sich zurückziehen.
- **Übersicht** (seit 0.87): Freigeschaltete Personen melden sich mit E-Mail-Adresse und Einmalcode an
  und sehen alle Vorgänge ihres Kunden. Freigeschaltet wird in der Kundenakte, Tab „Belege“, je
  Ansprechpartner oder für die allgemeine Adresse. Wer freigeschaltet ist, sieht auch die Rechnungen.
- **Eigene Adresse, eigener Prozess:** Anmeldung, API und Oberfläche des ERP sind über die Adresse
  des Portals nicht erreichbar. Einrichten: [`docs/betrieb.md`](../../docs/betrieb.md#kundenportal).
- **Rechtstexte** (seit 0.86, Verkauf → Kundenportal): AGB, Widerrufsbelehrung und Mitteilung zur
  Gewährleistung. Eine neue Datei ersetzt die alte; ersetzte bleiben gespeichert.
- **Widerruf** (seit 0.86): Der Knopf „Vertrag widerrufen“ steht auf jeder Seite des Portals, sobald
  eine Widerrufsbelehrung hinterlegt ist. Unter `https://<Portal>/#widerruf` öffnet sich das Formular
  direkt, auch ohne Link aus einer Mail. Nach „Widerruf bestätigen“ geht sofort eine
  Eingangsbestätigung mit Datum und Uhrzeit hinaus. Das ERP nimmt jeden Widerruf an und prüft nicht,
  ob er wirksam ist; das entscheidet der Betrieb.
- **Rechte:** `portal.read` und `portal.write` für Rechtstexte und Widerrufe.
- **Einstellungen:** Gültigkeit der Links, Freischaltung für Privatkunden, Text zu Zahlung und
  Lieferung, Empfänger der Widerrufe, Adressen von Impressum und Datenschutzerklärung. Die Adressen
  stehen unten auf jeder Portalseite und sollten vor dem Freischalten eingetragen sein.

## Vor der Freischaltung für Privatkunden

Das ERP liefert keine Rechtstexte und ersetzt keine Beratung. Es bietet Privatkunden die Bestellung
erst an, wenn alle Texte hinterlegt sind und die Freischaltung gesetzt ist. Bitte vorher prüfen lassen:

- AGB, Widerrufsbelehrung mit Muster-Formular und die EU-einheitliche Mitteilung zur Gewährleistung
- den Text zu Zahlung und Lieferung (Zahlungsmittel, Liefergebiet, Lieferzeit, Versandkosten)
- welche Leistungen als „individuell angefertigt“ gelten
- den ganzen Ablauf mit einem Testangebot an die eigene Adresse

## Datenschutz und Sicherheit

- Gespeichert wird nur die SHA-256-Prüfsumme des Links, dazu Empfänger, Ablauf und wann er zuerst
  und zuletzt geöffnet wurde. 90 Tage nach Ablauf wird der Eintrag gelöscht. Auskunft und Löschung
  laufen über das Datenschutz-Center.
- Der Link selbst steht im Text der gesendeten Mail, also auch im Postausgang des ERP. Wer die Mail
  hat, kann antworten, auch nach einer Weiterleitung. Die Antwort enthält deshalb einen Namen, das
  Audit-Log die IP-Adresse.
- Das Geheimnis steht in der Adresse hinter dem `#`. Der Browser sendet diesen Teil nicht mit, er
  erscheint in keinem Webserver-Log.
- Falsche, abgelaufene und zurückgezogene Links geben dieselbe Meldung. Nach 30 Fehlversuchen in
  10 Minuten ist die Absender-Adresse vorübergehend gesperrt.

- Übersicht: Der Code gilt 10 Minuten, einmal und nur in dem Browser, der ihn angefordert hat; nach
  5 Fehlversuchen ist er verbraucht. Die Anmeldung endet nach 12 Stunden. Gespeichert sind nur
  Prüfsummen. Ob eine Adresse Zugang hat, verrät die Seite nicht. Wer Zugriff auf das Postfach hat,
  kann sich anmelden: Sammeladressen nur freischalten, wenn alle dort alles sehen dürfen.
- Zugang entzogen, Ansprechpartner gelöscht, Adresse geändert oder Kunde archiviert: Der Zugriff endet
  sofort, auch bei offener Anmeldung.
- Widerrufe bleiben 6 Jahre. Das Formular verrät nicht, ob es einen Vertrag gibt, nimmt keine
  Internetadressen an und sendet höchstens 3 Bestätigungen am Tag an dieselbe E-Mail-Adresse.

## Für Entwickler

Es gelten [`docs/entwicklung.md`](../../docs/entwicklung.md) und
[`docs/module.md`](../../docs/module.md), dort auch „Vorgänge im Kundenportal“.

- `public.py`: Schnittstelle für andere Module (`register_kind`, `create_link`, `revoke_links`,
  `delete_links`, `legal_documents`, `consumer_gaps`). Das Portal bleibt für sie optional.
- `accounts.py`: Freischaltung, Codes, Anmeldungen und Einträge der Übersicht; `account_api.py`: ihre
  Routen. Öffnen lässt sich nur, was `overview` des Moduls für diese Kunden liefert.
- `admin.py`: Routen im ERP. `withdrawals.py`: Eingang, Meldung und Fristen der Widerrufe.
- Ohne Link kennt das Portal den Mandanten nur, wenn genau einer das Modul nutzt.
- `api.py`: öffentliche Routen, angemeldet mit `ctx.add_portal_router`. `open` tauscht das Geheimnis
  gegen ein Cookie, das nur für den Pfad dieses Vorgangs gilt. Jede Anfrage prüft den Link neu.
- Dateien gehen nur als PDF, PNG oder JPEG hinaus, alles andere könnte im Browser Skripte ausführen.
- Oberfläche: `frontend/portal/` im Kern, ohne Code des ERP, gebaut nach `frontend/dist-portal/`.

```bash
cd backend
uv run pytest ../modules/portal/tests
```

## Offen

- Logo und Farben des Betriebs.
