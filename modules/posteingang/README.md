# AuVo ERP – Modul Posteingang

Persönlicher Mail-Client für [AuVo ERP](../../README.md) (GPL-3.0): Jeder Benutzer richtet in
„Mein Konto“ seinen eigenen Postfach-Zugang ein (JMAP, z. B. Stalwart, oder IMAP) und liest seine
Mails im ERP. Der Server bleibt führend für Ordner und Flags; AuVo hält einen Spiegel für
Anzeige, Suche und die Zuordnung zu Kunden und Lieferanten in der Kundenakte.

> **Stand:** in Entwicklung (0.x). Änderungen ab 0.46:
> [`CHANGELOG.md`](../../CHANGELOG.md) des Repositorys.

- **Einrichtung je Benutzer:** Unter „Mein Konto“ → „E-Mail-Postfach“: E-Mail-Adresse (wird aus
  der Login-Adresse vorbefüllt), Benutzername, Server (bei Stalwart z. B. `mail.<domain>`),
  Protokoll (automatisch = erst JMAP, dann IMAP), Ports und das Passwort — empfohlen ein
  **App-Passwort** nur fürs ERP (in Stalwart unter Account → Credentials → App Passwords;
  einzeln widerrufbar, Hauptpasswort bleibt draußen). Das Passwort wird verschlüsselt gespeichert
  und nie angezeigt. „Verbindung testen“ prüft den Zugang, „Jetzt abholen“ holt sofort ab;
  sonst holt der Worker alle fünf Minuten ab.
- **Ordner:** Baumansicht links mit Ungelesen-Zählung; neue Ordner anlegen (auch als Unterordner,
  Plus am Ordner), umbenennen und leere Ordner löschen — wirkt auf dem Server (JMAP `Mailbox/set`
  bzw. IMAP `CREATE`/`RENAME`/`DELETE`). Mails lassen sich per Drag & Drop auf einen Ordner ziehen.
- **Lesen:** Posteingang mit Suche, Status-Filtern und Anzeige aus dem Spiegel. Die Detailseite zeigt Textkörper, HTML in einer gesperrten
  Vorschau (keine Skripte; `cid`-Inline-Bilder werden über die eigene Inline-Route eingebettet,
  externe Bilder bleiben aus Datenschutzgründen aus und lassen sich per Schalter pro Mail
  freischalten), Anhänge nur als Download und die Rohmail (`.eml`).
- **Zwei-Wege:** Gelesen/Wichtig setzen, in einen Ordner verschieben und Löschen (in den
  Papierkorb des Servers) wirken auf dem Server und umgekehrt; Änderungen aus anderen
  Mailprogrammen kommen beim nächsten Abgleich an.
- **Schreiben:** Eine Maske für neue Mails („Neue Mail“ im Posteingang oder in der Kundenakte, dort
  mit der Adresse vorbefüllt), Antworten, „Allen antworten“, Weiterleiten und Entwürfe. Mit Kopie
  und Blindkopie, eigenen Dateien und, wenn die Mail einem Kunden zugeordnet ist, Textvorlagen
  (System → E-Mail) und seinen Belegen als Anhang: Angebot, Auftragsbestätigung, Lieferschein,
  Rechnung, Brief. Die Blindkopie steht nie in der verschickten Mail. Beim Weiterleiten sind die
  Anhänge schon dabei und einzeln abwählbar, z. B. für das Postfach des Rechnungsimports (Adresse
  aus den Moduleinstellungen). Die Signatur („Mein Konto“) steht im Text und ist änderbar.
- **Versand:** Über JMAP-`EmailSubmission` (Rohmail als Blob hochladen, als Entwurf importieren,
  absenden; die Kopie landet serverseitig im Gesendet-Ordner), bei IMAP über SMTP mit Kopie per
  `APPEND`. Die gesendete Mail ist sofort im Spiegel und gehört zum selben Kunden wie die
  beantwortete.
- **Entwürfe** liegen im Ordner „Entwürfe“ des Servers und lassen sich mit „Weiterschreiben“
  öffnen. Jedes Speichern ersetzt den alten Entwurf.
- **Unterhaltung:** Unter einer Mail stehen alle zusammengehörigen Mails, auch die eigenen Antworten
  und eine aus dem ERP verschickte Mail (z. B. die Rechnung), auf die geantwortet wurde.
- **Am Auftrag ablegen:** Eine Mail, z. B. eine Freigabe, lässt sich an einem Auftrag des Kunden
  ablegen (Modul Aufträge) und erscheint dort. Antworten kommen von selbst dazu.
- **Rechnungen übernehmen** (seit 0.77, Modul Eingangsrechnungen): An empfangenen Mails mit PDF oder
  XML legt ein Klick den Entwurf der Eingangsrechnung an. Die Mail bleibt liegen, gilt als gelesen
  und wird dem erkannten Lieferanten zugeordnet, wenn sie noch niemandem gehört.
- **Erkennung:** Absender und Empfänger werden gegen Kunden und Lieferanten (Partei,
  Rechnungsadresse, Ansprechpartner) geprüft. Genau ein Treffer wird automatisch zugeordnet,
  bei mehreren Vorschlägen entscheidet ein Klick. Zugeordnete Mails erscheinen in der
  Kundenakte unter „Schriftverkehr“ — immer nur im eigenen Postfach, auch in der Akte sieht jeder nur seine Mails.
- **Rechte:** `posteingang.read` (eigenes Postfach lesen), `posteingang.write` (Zugangsdaten und
  Aktionen); Zuordnen in der Akte braucht zusätzlich `parties.write`.
- **Aufbewahrung:** Zugeordnete Mails 6 Jahre, übrige 1 Jahr ab Jahresende (Moduleinstellungen);
  der Löschlauf (`auvo-erp purge`) löscht dann Spiegel, Anhänge und Rohmail lokal. Auf dem Server
  wird nichts endgültig gelöscht.

## Datenschutz

Zweck: Zuordnung der Geschäftskorrespondenz zu Kunden und Lieferanten (Art. 6 Abs. 1 lit. b
DSGVO). Gespeichert werden Kopfzeilen, Textkörper, Anhänge und Rohmail — verschlüsselt in der
Dateiablage bzw. Datenbank des Mandanten. Zugangsdaten liegen je Benutzer verschlüsselt vor;
fremde Postfächer sind auch für die Verwaltung nicht einsehbar. Löschung über die Fristen oben
bzw. mit dem Konto.

## Installation und Tests

Modul wie alle anderen installieren (Workspace, `uv sync` an der Wurzel), dann je Mandant unter
System → Module aktivieren. Tests je Modul in einem eigenen Lauf:

```bash
cd backend
uv run pytest ../modules/posteingang/tests
```

Ruff im Modulordner: `../../.venv/bin/ruff check src tests` (und `format`).

## Für Entwickler

- **Zugang:** `posteingang_accounts` je (Mandant, Benutzer); Passwort mit
  `core_api.encrypt_text(settings, "posteingang-password", …)` verschlüsselt, nie auslesen
  außer zum Verbinden. `connected_protocol` merkt, ob JMAP oder IMAP zuletzt lief.
- **Abgleich:** Hintergrundaufgabe `posteingang.postfach` (5 Minuten). JMAP: Session über
  `/.well-known/jmap`, `Email/query` beim Erstabgleich, danach `Email/changes` mit
  `jmap_state` am Konto; Anhänge sind Blobs (`downloadUrl`). IMAP: `UID`-Abgleich je Ordner
  mit `UIDVALIDITY`, `BODY.PEEK[]`, Flags-Auffrischung bekannter UIDs. `BODY.PEEK`/JMAP
  verändern den Server beim Lesen nicht; Gelesen wird nur auf ausdrückliche Aktion gesetzt.
- **Zwei Stellen:** `clients.py` (Protokolle) und `service.py` (Spiegel, Erkennung, Senden).
  Fremde Server-Verhalten: JMAP ohne Mail-Fähigkeit oder IMAP-Fehler fallen bei `auto` auf das
  andere Protokoll zurück, Fehler stehen am Konto (`last_error`).
- **Dubletten:** Message-ID-Header, sonst SHA-256 der Rohmail (`dedupe_key` je Konto eindeutig).
- **Frontend-Plätze:** `accountCards` (Karte in „Mein Konto“), `partyActions` („Neue Mail“),
  `slotCards` (Mails am Auftrag), `dashboardWidgets` (ungelesene Mails).
- **Ablage am Beleg:** `posteingang_links` mit Belegart und ID wie im Belegfluss, ohne
  Fremdschlüssel; Antworten erben die Ablage ihrer Vorgängerin (`service._inherit`).
- **Für andere Module** (seit 0.68): `auvo_erp_posteingang.public.get_message(session, user_id, id)`
  liest eine Mail aus dem Postfach dieses Benutzers, `get_mail` auch ihre Anhänge, `mark_done`
  kennzeichnet sie als erledigt (seit 0.77); auf der Seite einer Mail gibt es den Platz
  `posteingang.message` für Karten (`slotCards`).

## Offen

- Push statt Abruf (JMAP EventSource), OAuth2 für Microsoft/Google.
- Formatierte Mails (fett, Farben).

## Lizenz

GPL-3.0-or-later, siehe [`LICENSE`](../../LICENSE).
