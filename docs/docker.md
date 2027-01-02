# Betrieb mit Docker

AuVo ERP läuft mit Docker Compose auf jedem Rechner mit Linux (amd64 oder arm64), zum Ausprobieren auch mit
Docker Desktop. Ohne Docker: [`betrieb.md`](betrieb.md).

Voraussetzungen: Docker mit Compose ab Version 2.24, mindestens 4 GB Arbeitsspeicher empfohlen.

## Mit Beispieldaten ausprobieren

Eine erfundene Tischlerei mit Kunden, Artikeln, Lager, Angeboten, Aufträgen, Rechnungen, Eingangsrechnungen und
Kontoauszug, mit Daten passend zum heutigen Tag:

```bash
curl -fsSLO https://github.com/auvo-erp/auvo-erp/releases/latest/download/compose.demo.yaml
docker compose -f compose.demo.yaml up -d
```

Der erste Start dauert einige Minuten. Danach <http://localhost:8085> öffnen, der Zugang steht auf der Anmeldeseite.
Einige Bankbuchungen sind noch offen, eine Rechnung ist überfällig und ein Artikel unter dem Mindestbestand.

**Nicht für echte Daten:** Das Passwort ist öffentlich bekannt, und Zwei-Faktor ist hier keine Pflicht. Deshalb ist die
Seite nur auf diesem Rechner erreichbar. Mails werden nicht versendet, und die Container haben keinen Weg ins Internet,
also auch nicht zu Bank, Shop oder Versand. Ein echter Betrieb auf demselben Rechner bleibt unberührt, die
Beispieldaten haben eine eigene Datenbank.

Alles wieder entfernen:

```bash
docker compose -f compose.demo.yaml down -v
```

Belegt schon etwas anderes den Port 8085, vor beide Befehle `AUVO_DEMO_PORT=8095` setzen.

## Starten

```bash
mkdir auvo-erp && cd auvo-erp
curl -fsSLO https://github.com/auvo-erp/auvo-erp/releases/latest/download/compose.yaml
curl -fsSL -o .env https://github.com/auvo-erp/auvo-erp/releases/latest/download/beispiel.env
docker compose up -d
docker compose exec api auvo-erp user create-admin ich@example.com "Mein Name"
```

Der letzte Befehl fragt nach einem Passwort. Danach <http://localhost:8080> öffnen, anmelden und die
Zwei-Faktor-Anmeldung einrichten. Zuerst unter **Einstellungen** die Firmendaten ausfüllen.

Eingeschaltet sind am Anfang Artikel, Angebote, Aufträge, Rechnungen, Eingangsrechnungen, Bank, Buchhaltung und
Lager. Weitere Module schaltest du unter **Einstellungen → Module** ein.

Auf einem Server ohne Bildschirm zum Ausprobieren einen SSH-Tunnel öffnen, dann geht ebenfalls `localhost`:

```bash
ssh -N -L 8080:127.0.0.1:8080 benutzer@server
```

## HTTPS

**Ohne HTTPS klappt die Anmeldung nur über `http://localhost`.** Über eine andere Adresse verwirft der Browser das
Anmelde-Cookie. Für den echten Betrieb gehört deshalb ein Proxy mit Zertifikat davor. In der `.env`:

```bash
AUVO_PUBLIC_URL=https://erp.example.com
```

Der Proxy leitet an `127.0.0.1:8080` weiter und muss `X-Forwarded-For` und `X-Forwarded-Proto` setzen.

**Caddy** setzt beides von selbst und holt auch das Zertifikat:

```
erp.example.com {
    reverse_proxy 127.0.0.1:8080
}
```

**nginx** (im `server`-Block mit Zertifikat):

```nginx
client_max_body_size 60m;
location / {
    proxy_pass http://127.0.0.1:8080;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto https;
    proxy_read_timeout 300s;
}
```

**Apache** (Module `proxy_http` und `headers`, im `VirtualHost` mit Zertifikat):

```apache
ProxyPreserveHost On
ProxyPass / http://127.0.0.1:8080/ timeout=300
ProxyPassReverse / http://127.0.0.1:8080/
RequestHeader set X-Forwarded-Proto "https"
```

**Proxy in Docker** (z. B. Traefik oder Nginx Proxy Manager): In einer `compose.override.yaml` neben `compose.yaml`
kommt `web` in das Netz des Proxys, das Ziel ist dann `auvo-web:8080`. Die Zeilen unter `labels` braucht nur Traefik;
die Namen von Netz und `certresolver` an die eigene Einrichtung anpassen.

```yaml
services:
  web:
    networks:
      proxy:
        aliases: [auvo-web]
    labels:
      traefik.enable: "true"
      traefik.docker.network: proxy
      traefik.http.routers.auvo.rule: Host(`erp.example.com`)
      traefik.http.routers.auvo.tls.certresolver: letsencrypt
      traefik.http.services.auvo.loadbalancer.server.port: "8080"
networks:
  proxy:
    external: true
```

Dazu in der `.env` das Netz des Proxys eintragen, damit AuVo ERP dessen Angabe zur Adresse des Besuchers glaubt.
Sonst zählen alle Anmeldeversuche für dieselbe Adresse:

```bash
# zeigt das Netz: docker network inspect proxy --format '{{(index .IPAM.Config 0).Subnet}}'
AUVO_PROXY=172.20.0.0/16
```

**Proxy auf einem anderen Rechner:** `AUVO_BIND` auf die Adresse dieses Rechners im eigenen Netz setzen, `AUVO_PROXY`
auf die Adresse des Proxys. Der Weg dazwischen ist unverschlüsselt und gehört in ein vertrauenswürdiges Netz oder
einen Tunnel. Docker öffnet den Port an einer Firewall wie `ufw` vorbei. Der Port gehört nie offen ins Internet.

Nach jeder Änderung an der `.env`: `docker compose up -d`.

## Aktualisieren

In der `.env` die neue Version eintragen (siehe [Releases](https://github.com/auvo-erp/auvo-erp/releases)), dann:

```bash
docker compose pull
docker compose down
docker compose up -d
```

`down` hält die alte Version an, bevor sich die Datenbank ändert; die Daten bleiben erhalten. **Nie
`docker compose down -v` verwenden, das löscht alle Daten** (nur bei den Beispieldaten ist das gewollt). Vor dem Update sichert AuVo ERP von selbst. Scheitert es,
startet die App nicht; warum, zeigt `docker compose logs migrate`.

Steht in den Hinweisen zum Release, dass sich `compose.yaml` geändert hat, auch diese neu herunterladen.

**Zurück zur alten Version:** die Sicherung von direkt vor dem Update zurückspielen (siehe unten), und zwar noch mit
der neuen Version. Danach die alte Version in die `.env` eintragen und `docker compose up -d`. Eingaben seit dem
Update gehen verloren.

## Sicherung

Jede Nacht ab 2:30 Uhr entsteht im Ordner `sicherungen` eine Sicherung mit allen Daten, Dateien und dem geheimen
Schlüssel. Jede wird zur Probe zurückgespielt. Nach 14 Tagen werden alte gelöscht.

```bash
docker compose exec maintenance auvo-start backup    # jetzt sichern
docker compose logs maintenance                      # Ergebnis der letzten Läufe
sudo ls sicherungen
```

Die Sicherungen liegen auf demselben Rechner und sind **nicht verschlüsselt**: zusätzlich verschlüsselt an einen
anderen Ort kopieren. Die `.env` mitsichern.

Zurückspielen, auch auf einem neuen Rechner. Dort zuerst wie oben starten, ohne Zugang anzulegen, und den Ordner der
Sicherung nach `sicherungen` kopieren (`sudo chown -R 10001:10001 sicherungen`):

```bash
docker compose stop web api worker portal maintenance
docker compose run --rm --no-deps maintenance restore 2027-01-31_023000
docker compose up -d
```

Ohne Kundenportal `portal` weglassen. Ohne Angabe zeigt `restore` die vorhandenen Sicherungen.

## Zusätze

- **Prüfdienst für E-Rechnungen** (`erechnung` in `COMPOSE_PROFILES`): ist eingeschaltet und braucht etwa 1 GB
  Arbeitsspeicher. Ohne ihn lassen sich E-Rechnungen nur festschreiben, wenn in den
  Einstellungen des Moduls Rechnungen die strenge Prüfung ausgeschaltet ist.
- **Kundenportal:** braucht eine eigene Adresse, z. B. `kunden.example.com`. Der Proxy leitet sie an
  `127.0.0.1:8090` weiter (in Docker: `auvo-web:8081`). In der `.env`:

  ```bash
  COMPOSE_PROFILES=erechnung,portal
  AUVO_PORTAL_URL=https://kunden.example.com
  ```

  Danach das Modul „Kundenportal“ einschalten. Was vorher zu prüfen ist, steht beim
  [Modul Kundenportal](../modules/portal/README.md#vor-der-freischaltung-für-privatkunden).

## Verwaltung

```bash
docker compose ps                                      # laufen alle Dienste?
docker compose logs -f api                             # Meldungen der App
docker compose exec api auvo-erp user list             # Kommandozeile
docker compose exec api auvo-erp user set-password ich@example.com
```

`setup` und `migrate` beenden sich nach dem Start, das ist richtig so.

## Aufbau

Alle Dienste laufen ohne Administratorrechte und mit schreibgeschütztem Dateisystem, Ausnahmen sind die Datenbank und der
kurze erste Schritt `setup`. Die Datenbank ist nur im internen Netz erreichbar. Die App kennt nur ihren
eingeschränkten Zugang; den der Eigentümerin sehen nur `migrate` und `maintenance`. Die Schlüssel liegen in den Volumes
`app-keys`, `admin-keys` und `db-keys`, die Daten im Volume `db`.

## Eigene Module

Module von Dritten sind nicht enthalten und lassen sich im laufenden Container nicht installieren. Dafür im Repository
das Modul unter `modules/` ablegen, in `pyproject.toml` eintragen, `uv lock` ausführen und ein eigenes Image bauen:

```bash
docker build -f deploy/docker/Dockerfile -t mein-auvo-erp .
```

In einer `compose.override.yaml` dann für `setup`, `migrate`, `api`, `worker`, `web`, `maintenance` und `portal`
`image: mein-auvo-erp` setzen.
