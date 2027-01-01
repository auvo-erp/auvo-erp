# AuVo ERP – Modul Zeiten

Zeiterfassung für [AuVo ERP](../../README.md) (GPL-3.0), seit 0.74. Braucht kein anderes Modul;
[Aufträge](../auftraege/README.md) (Bezug, Auftragswert) und
[Bestellungen](../bestellungen/README.md) (Material) werden genutzt, wenn sie aktiv sind.
Änderungen: [`CHANGELOG.md`](../../CHANGELOG.md).

- **Stoppuhr:** starten am Auftrag, auf der Seite „Zeiten“ oder im Dashboard-Widget. Sie läuft auf
  dem Server, also auch bei geschlossenem Browser, und steht auf jeder Seite in der Kopfzeile. Je
  Benutzer läuft eine; eine neue hält die alte an. Nach über 10 Stunden fragt sie nach der Dauer.
- **Nachtragen:** Tag, Dauer („1:30“, „1,5“, „90 min“), Tätigkeit, auf Wunsch Beginn, Auftrag oder
  Kunde und Notiz. Zeiten zählen minutengenau.
- **Tätigkeiten:** beim ersten Aufruf mit einer üblichen Liste gefüllt; umbenennen, ergänzen,
  ausblenden.
- **Am Auftrag:** Tab „Zeiten“ mit Einträgen, geplanten und gebrauchten Stunden und dem Ergebnis, das
  auch unter dem Material im Tab „Einkauf“ steht.
- **Auswertung:** nach Woche, Monat, Tätigkeit und Kunde, mit und ohne Auftrag, dazu erledigte
  Aufträge im Vergleich; CSV-Export.

## Rechenweg

`Gewinn = Auftragswert − Material − Stunden × Stundensatz`, bei Kleinunternehmern brutto, sonst netto.

- Der Stundensatz steht unter Einstellungen → Module → Zeiten. Jede Zeit behält den Satz, der beim
  Erfassen galt; Zeiten ohne eigenen Satz rechnen mit dem aktuellen.
- Material kommt vom Modul Bestellungen (laut Rechnung, sonst Bestellung oder Einkaufspreis).
- „Je Stunde übrig“ ist der Auftragswert nach Material, geteilt durch die Stunden.
- Das ist Kalkulation, keine Buchhaltung: Eigene Arbeitszeit ist keine Betriebsausgabe.

## Rechte und Datenschutz

`zeiten.read` zeigt alle Zeiten im Mandanten, `zeiten.write` erfasst eigene und ändert nur diese.
Auftragsnummern, Werte und Gewinn braucht zusätzlich `auftraege.read`, Material
`bestellungen.read`. Bei einer Löschung des Kunden verlieren seine Zeiten Kunde, Auftrag und Notiz;
Tag, Dauer und Tätigkeit bleiben für die Auswertung. Alle Tabellen mit Mandanten-RLS, Änderungen im
Audit-Log.

## Installation und Tests

Modul wie alle anderen installieren (Workspace, `uv sync` an der Wurzel), dann je Mandant unter
Einstellungen → Module aktivieren.

```bash
cd backend
uv run pytest ../modules/zeiten/tests
```

## Für Entwickler

- `orders.py`: Anbindung an Aufträge und Bestellungen, nur über deren `public` und mit den Rechten des
  Benutzers; Haken zieht einen geänderten Kunden nach.
- `zeiten_entries.minutes` ist leer, solange die Uhr läuft; ein eindeutiger Teilindex lässt je
  Benutzer nur eine zu.
- Frontend: `timer.ts` (laufende Uhr, vergessene Uhr), `time.ts` (Eingabe der Dauer, Zeiträume).

## Offen

- Zeiten als Rechnungsposition, Zuständigkeiten mehrerer Mitarbeiter, Zeitpläne.
