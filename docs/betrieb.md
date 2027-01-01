# Betrieb

Der einfachere Weg für die meisten ist [Docker](docker.md). Diese Seite beschreibt den Betrieb ohne
Docker auf einem Server mit Debian 13, auf dem auch entwickelt wird:

```
Browser ──HTTPS──▶ öffentlicher Webserver ──Tunnel (z. B. WireGuard)──▶ nginx, Port 80 ──▶ API
```

HTTPS endet auf dem öffentlichen Webserver. Im eigenen Netz ist dieselbe HTTPS-Adresse zu benutzen:
nginx leitet alle Anfragen, die nicht vom Proxy kommen, dorthin um. Die Anmeldung funktioniert nur
über HTTPS (Cookie mit `Secure`).

| Ort | Inhalt |
| --- | --- |
| `/opt/auvo-erp/releases/<version>-<commit>` | gebaute Versionen, gehören root; `current` zeigt auf die laufende |
| `/etc/auvo-erp/auvo-erp.env` | Zugang der App (`auvo_app`), `AUVO_SECRET_KEY`, `AUVO_PUBLIC_URL` |
| `/etc/auvo-erp/owner.env` | Zugang der Eigentümerin `auvo`, nur für Migration und Aufräumen |
| `/var/backups/auvo-erp` | tägliche Sicherungen, 14 Tage |

Dienste: `auvo-erp-api`, `auvo-erp-worker`, `auvo-erp-portal` und `auvo-erp-kosit` (falls eingerichtet), Timer
`auvo-erp-backup` (02:30) und `auvo-erp-purge` (03:15). Die API läuft bewusst als ein einziger
Prozess (Drossel der Anmeldung, laufende FinTS-Abrufe und Überweisungen).

## Einrichten

Voraussetzung ist eine funktionierende [Entwicklungsumgebung](entwicklung.md) auf demselben Rechner.

```bash
sudo deploy/production/install.sh --domain erp.example.com --proxy 10.0.0.1
```

`--proxy` ist die Adresse, mit der die Anfragen des öffentlichen Webservers **hier ankommen** (je
nach Tunnel dessen Tunnel-Adresse oder die der Firewall, wenn sie Adressen umsetzt). Mehrere sind
möglich. Nur diesen Absendern glaubt nginx die Client-IP. Nie ein ganzes Netz mit normalen Geräten
eintragen.

Das Skript baut die Version, sichert die Datenbank und übernimmt sie dann:

- `auvo_erp` wird die Datenbank des Betriebs, mit denselben Daten und neuen Passwörtern. Der geheime
  Schlüssel zieht nach `/etc/auvo-erp` um.
- Die Entwicklung bekommt die leere Datenbank `auvo_erp_dev` und einen eigenen Schlüssel. Dort einmal
  mit `uv run auvo-erp user create-admin` einen Zugang anlegen.

Es ist wiederholbar, z. B. um Domain oder Proxy zu ändern. Weggelassene Angaben behalten ihren Wert.

### Vor dem Freischalten testen

```bash
ssh -N -L 5180:127.0.0.1:80 <benutzer>@<server>     # dann http://localhost:5180
```

Anmelden, einen Beleg als PDF erzeugen und eine Testmail senden.

## Öffentlicher Webserver

Beispiel für Apache (`proxy`, `proxy_http`, `headers`, `ssl`), Zertifikat wie gewohnt einrichten:

```apache
<VirtualHost *:443>
    ServerName erp.example.com
    # SSLEngine, SSLCertificateFile …

    ProxyRequests Off
    ProxyPreserveHost On
    ProxyPass /.well-known !
    ProxyPass / http://192.0.2.10/
    ProxyPassReverse / http://192.0.2.10/
    RequestHeader set X-Forwarded-Proto "https"

    LimitRequestBody 62914560
    ProxyTimeout 300
</VirtualHost>
```

Port 80 leitet dort auf HTTPS um. `X-Forwarded-For` hängt Apache selbst an; AuVo ERP wertet nur den
letzten Eintrag aus. Der Tunnel und die Firewall müssen den Weg zu Port 80 dieses Servers erlauben,
sonst nichts.

Vor dem Freischalten: Zwei-Faktor für alle Benutzer einrichten, nicht mehr benötigte Konten sperren,
eine externe Sicherung einrichten.

## Kundenportal

Freiwillig: Kunden öffnen einzelne Vorgänge (z. B. eine Freigabe) über einen Link. Das Portal hat
eine eigene Adresse und einen eigenen Dienst `auvo-erp-portal`. Über diese Adresse sind Anmeldung und
API des ERP nicht erreichbar.

1. Eigene Subdomain im DNS auf den öffentlichen Webserver zeigen lassen, Zertifikat einrichten.
2. Dort einen zweiten `VirtualHost` anlegen, wie oben, mit demselben Ziel. `ProxyPreserveHost On` ist
   Pflicht: nginx unterscheidet ERP und Portal am Namen.

   ```apache
   <VirtualHost *:443>
       ServerName kunden.example.com
       # SSLEngine, SSLCertificateFile …

       ProxyRequests Off
       ProxyPreserveHost On
       ProxyPass /.well-known !
       ProxyPass / http://192.0.2.10/
       ProxyPassReverse / http://192.0.2.10/
       RequestHeader set X-Forwarded-Proto "https"

       LimitRequestBody 65536
   </VirtualHost>
   ```

3. Auf dem Server des ERP einmal aus dem Repository (Domain und Proxy bleiben, wie sie sind):

   ```bash
   sudo deploy/production/install.sh --portal-domain kunden.example.com
   ```

4. Unter Einstellungen → Module „Kundenportal“ aktivieren und die Adressen von Impressum und
   Datenschutzerklärung eintragen. Die Datenschutzerklärung sollte das Portal nennen.
   Kunden für die Übersicht freischalten: Kundenakte, Tab „Belege“.
   Privatkunden können Angebote erst annehmen, wenn die Rechtstexte hinterlegt sind, siehe
   [Modul Kundenportal](../modules/portal/README.md#vor-der-freischaltung-für-privatkunden).

Prüfen: `https://kunden.example.com/` zeigt „Bitte öffnen Sie den Link aus unserer E-Mail“,
`https://kunden.example.com/api/auth/me` antwortet mit 404. Updates laufen danach wie gewohnt mit
`auvo-erp-update`. Abschalten: in `/etc/auvo-erp/proxy.conf` `PORTAL_DOMAIN` leeren,
`sudo systemctl disable --now auvo-erp-portal` und `install.sh` ohne Angaben starten.

## Aktualisieren

```bash
sudo auvo-erp-update              # neuestes Release
sudo auvo-erp-update v0.101.0     # ein bestimmtes Release (oder ein Commit)
sudo auvo-erp-update main         # aktueller Stand von main auf GitHub
```

Ohne Angabe geht das Skript nie auf eine ältere Version zurück. Was sich ändert, steht in den
[Releases](https://github.com/auvo-erp/auvo-erp/releases).

Gebaut wird bei laufendem Betrieb. Danach hält das Skript die Dienste kurz an, sichert, migriert,
schaltet um und prüft die Antwort. Scheitert Sicherung oder Migration, läuft die alte Version weiter.

### Zurück zur alten Version

Ohne Datenbankänderung im Update genügt es, umzuschalten:

```bash
sudo ln -sfn /opt/auvo-erp/releases/<alte Version> /opt/auvo-erp/current
sudo systemctl restart auvo-erp-api auvo-erp-worker    # und auvo-erp-portal, falls eingerichtet
```

Hat das Update die Datenbank geändert, zusätzlich die Sicherung von direkt davor zurückspielen
(Eingaben seit dem Update gehen verloren).

## Sicherung

Täglich Datenbank (mit allen Dateien) und `/etc/auvo-erp`. Jeder Lauf spielt die Sicherung probeweise
in eine eigene Datenbank ein. Von Hand:

```bash
sudo systemctl start auvo-erp-backup && journalctl -u auvo-erp-backup -n 5
```

Die Sicherungen liegen auf demselben Rechner und sind nicht verschlüsselt (nur root kann sie lesen):
zusätzlich verschlüsselt an einen anderen Ort kopieren.

Wiederherstellen:

```bash
sudo systemctl stop auvo-erp-api auvo-erp-worker
sudo -u postgres dropdb --force auvo_erp
sudo -u postgres createdb -O auvo -T template0 auvo_erp
sudo cat /var/backups/auvo-erp/<Zeitpunkt>/auvo_erp.dump | sudo -u postgres pg_restore --exit-on-error -d auvo_erp
sudo -u postgres psql -c 'REVOKE CONNECT, TEMPORARY ON DATABASE auvo_erp FROM PUBLIC' \
  -c 'GRANT CONNECT ON DATABASE auvo_erp TO auvo, auvo_app'
sudo systemctl start auvo-erp-api auvo-erp-worker
```

Auf einem neuen Server vorher die Rollen aus `rollen.sql` anlegen, `/etc/auvo-erp` aus `etc.tar.gz`
zurückholen und die Passwörter der Rollen auf die Werte daraus setzen.

## Verwaltung

```bash
sudo auvo-erp user list                                   # Kommandozeile im Betrieb
systemctl status auvo-erp-api auvo-erp-worker nginx
journalctl -u auvo-erp-api -f
```
