# AuVo ERP – Modul Aufgaben

Aufgaben und Wiedervorlagen für [AuVo ERP](../../README.md) (GPL-3.0), seit 0.68. Braucht kein
anderes Modul; [Angebote](../angebote/README.md), [Aufträge](../auftraege/README.md),
[Rechnungen](../rechnungen/README.md) und [Posteingang](../posteingang/README.md) werden genutzt,
wenn sie aktiv sind. Änderungen: [`CHANGELOG.md`](../../CHANGELOG.md).

- **Aufgabe:** Pflicht ist nur der Titel, dazu Fälligkeit, Uhrzeit, Notiz, „wichtig“ und Kunde oder
  Lieferant.
- **Seite „Aufgaben“:** offene nach Überfällig, Heute, Diese Woche (bis Sonntag), Später und Ohne
  Datum; erledigte neueste zuerst. Abhaken und Verschieben mit einem Tipp.
- **Wiederholung:** täglich, wöchentlich, monatlich, jährlich. Der nächste Termin entsteht beim
  Erledigen; verpasste werden übersprungen. Verschieben ändert nur diesen Termin, nicht den
  Rhythmus. Wird das Erledigen zurückgenommen, verschwindet der neue Termin wieder.
- **Bezug:** an Angebot, Auftrag und Rechnung ein Tab „Aufgaben“, an einer Mail und in der
  Kundenakte eine Karte. Aufgaben an einem Beleg stehen auch beim Kunden.
- **Angebote nachfassen:** Nach dem Versand per Mail entsteht „Angebot nachfassen“ (Standard nach
  7 Tagen, Einstellung des Moduls, 0 = aus). Erneuter Versand verlängert die Frist. Angenommen,
  abgelehnt oder ersetzt: Die Aufgabe erledigt sich von selbst.
- **Dashboard und Menü:** Widget „Fällige Aufgaben“ zum Abhaken; im Menü steht, wie viele Aufgaben
  heute fällig oder überfällig sind.
- **Rechte:** `aufgaben.read`, `aufgaben.write`.

## Datenschutz

Aufgaben sieht jeder im Mandanten mit `aufgaben.read`. Bei einer Aufgabe zu einer Mail gilt das auch
für den Betreff; die Mail selbst öffnet nur, wem das Postfach gehört. Alle Tabellen mit
Mandanten-RLS, Änderungen im Audit-Log.

## Installation und Tests

Modul wie alle anderen installieren (Workspace, `uv sync` an der Wurzel), dann je Mandant unter
Einstellungen → Module aktivieren.

```bash
cd backend
uv run pytest ../modules/aufgaben/tests
```

## Für Entwickler

- `refs.py`: Bezüge auf andere Module (`REF_TYPES`), gelesen nur über deren `public` und nur mit dem
  Leserecht des Benutzers. Die Bezeichnung wird beim Anlegen gespeichert.
- `quotes.py`: Haken der Angebote; ändert nur selbst angelegte Aufgaben (`followup`).
- `service.next_due`: nächster Termin. `planned` ist der Termin im Rhythmus, `due` der tatsächliche.

## Offen

- Zuweisung an andere Benutzer, Erinnerung per Mail, Kalender.
