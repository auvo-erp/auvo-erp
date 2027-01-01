# Design „C+ Leitstand“

Gewählte Design-Richtung für AuVo ERP: dunkles Navy, Cyan als Akzent (seit 0.60 auch eine helle Ansicht), dazu Orange, Grün
und Violett für Status und Diagramme. Große Kennzahlen, KPI-Karten mit Fortschrittsbalken,
Tabellen mit Status- und Trend-Pillen, Hauptbereiche als Symbolleiste ganz links,
daneben das Untermenü des aktiven Bereichs (seit 0.59).

## Wo was liegt

- **Verbindlich für den Code:** die Design-Tokens in `frontend/src/index.css` (`@theme`).
  Komponenten nutzen nur diese Namen (`bg-card`, `text-muted`, `border-line`, `bg-accent` …),
  keine frei erfundenen Farbwerte.
- **Vorlage:** `leitstand/*.dc.html` sind die Entwürfe aus der Designphase
  (Geschäftsübersicht, Aufträge, Projekte und Zeiten). Sie stammen aus einem Design-Werkzeug
  und laufen hier nicht eigenständig. Der Quelltext zeigt aber Aufbau, Abstände und
  Farbwerte jeder Ansicht und dient als Vorlage für neue Seiten.
- Weitere verworfene Richtungen (A Graphit, B Papier, C Nacht, D Modular) liegen nur im
  Design-Canvas auf claude.ai. Aus D stammen die Ideen für ein anpassbares Dashboard und die
  Personalisierungsseite.

## Farben (Kurzfassung)

| Token | Wert | Verwendung |
| --- | --- | --- |
| `bg` | `#0a1424` | Seitenhintergrund |
| `rail` | `#060d19` | Symbolleiste der Hauptbereiche |
| `panel` | `#0c1729` | Kopfzeile, Untermenü |
| `card` | `#111d31` | Karten |
| `line` | `#1e2d45` | Rahmen |
| `text` / `muted` | `#eaf0f8` / `#8fa0b8` | Text, Nebentext |
| `nav` | `#b4c1d3` | Einträge im Untermenü |
| `accent` | `#1fd5f0` | Akzent, aktive Navigation, Hauptbuttons |
| `good` | `#19c37d` | Positiv, „Aktiv“, LIVE |
| `warn` | `#f7862a` | Warnung, Fehler, überfällig |
| `violet` | `#9b6cf6` | Zweite Datenreihe, Lieferant |

Die Werte gelten für die dunkle Ansicht. Die helle (seit 0.60, `data-theme="light"`) hat dieselben
Namen mit eigenen Werten in `index.css`; Symbolleiste und Untermenü bleiben über `.nav-surface`
dunkel. Text auf getönter Fläche: `good-text` auf `good-bg`, `warn-text` auf `warn-bg`,
`violet-text` auf `violet-bg`, `blue` auf `info-bg`, `accent` auf `accent-bg`; auf `accent` immer
`accent-ink`.

## Regeln

- Gerade Ecken (seit 0.61): Buttons, Karten, Felder, Badges und Dialoge ohne `rounded-*`. Rund sind
  nur das Logo und der Statuspunkt in der Kopfzeile.
- Schrift Inter, lokal über `@fontsource-variable/inter`, nie über Google Fonts (DSGVO).
- Kontrast mindestens 4,5:1 für Text, auch für kleine graue Beschriftungen.
- Echte `<button>`, `<a>` und `<label>`, Icons ohne Text bekommen ein `aria-label`.
- Keine erfundenen Beispielzahlen in der Oberfläche: Was es noch nicht gibt, wird als leer bzw. „folgt“ angezeigt.
