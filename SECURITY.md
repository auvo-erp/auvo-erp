# Sicherheit

AuVo ERP verarbeitet Kunden-, Rechnungs- und Bankdaten. Sicherheitslücken bitte **nicht als
öffentliches Issue** melden, sondern vertraulich über GitHub: im betroffenen Repository unter
„Security“ → „Report a vulnerability“ (Private vulnerability reporting).

Hilfreich sind: betroffenes Repository und Version, Beschreibung, Schritte zum Nachstellen und
die möglichen Folgen. Wir bestätigen den Eingang so bald wie möglich und melden uns mit einer
Einschätzung.

## Unterstützte Versionen

Das Projekt ist in Entwicklung (0.x). Behoben wird jeweils in der neuesten Version auf `main`.

## Betrieb

Die Entwicklungsdienste (automatisches Neuladen, kein HTTPS, kein Reverse-Proxy) sind nicht für
das Internet gehärtet und gehören nur ins eigene Netz. Für den Betrieb gibt es ein eigenes
Setup (Reverse-Proxy, Dienstbenutzer, Sicherung): [`docs/betrieb.md`](docs/betrieb.md).
