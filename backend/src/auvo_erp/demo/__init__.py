"""Beispieldaten zum Ausprobieren (seit 0.103): eine erfundene Tischlerei mit Umsatzsteuer.

`auvo-erp demo-data` füllt eine leere Datenbank, deren Name auf `_demo` endet; gestartet mit
`AUVO_DEMO=1` (deploy/docker/compose.demo.yaml). Die Daten entstehen über dieselbe API wie in der
Oberfläche (`story`), mit Daten passend zum heutigen Tag. In dieser Betriebsart gibt es keine
Zwei-Faktor-Pflicht, Mails werden nicht versendet und jede Seite trägt den Hinweis „Beispieldaten“.
"""

# Öffentlich bekannter Zugang, nur für die Beispieldaten; die Anmeldeseite zeigt ihn an
EMAIL = "demo@example.com"
PASSWORD = "Beispiel-Tischlerei"
NAME = "Jona Erlenbach"
# Steht im Audit-Log, sobald alles vollständig angelegt ist
DONE = "demo.created"
