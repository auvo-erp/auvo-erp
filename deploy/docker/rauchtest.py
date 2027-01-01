"""Probelauf der Docker-Images: starten, anmelden, PDF, E-Rechnung, Portal, Sicherung, Update.

    python3 deploy/docker/rauchtest.py

Erwartet beide Images lokal unter dem Namen aus compose.yaml in der aktuellen Version (baut
.github/workflows/docker.yml). Arbeitet in einem eigenen Ordner und räumt am Ende alles auf.
"""

import base64
import hmac
import json
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
VERSION = re.search(r'^version = "(.+)"', (HERE.parents[1] / "pyproject.toml").read_text(), re.M)[1]
URL = "http://127.0.0.1:18080"
PORTAL = "http://127.0.0.1:18090"
PASSWORD = "Rauchtest-nur-in-der-CI-2027"
cookies: dict[str, str] = {}


def compose(*args: str, text: str | None = None, ok: bool = True) -> str:
    cmd = ["docker", "compose", "-p", "auvo-rauchtest", *args]
    r = subprocess.run(cmd, cwd=work, input=text, capture_output=True, text=True, timeout=600)
    if ok and r.returncode:
        raise RuntimeError(f"{' '.join(args)}: {r.stdout[-3000:]}{r.stderr[-3000:]}")
    return r.stdout + r.stderr


def call(method: str, path: str, data=None, base: str = URL) -> tuple[int, bytes]:
    headers = {"X-Requested-With": "AuvoERP", "Content-Type": "application/json"}
    headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in cookies.items())
    body = None if data is None else json.dumps(data).encode()
    req = urllib.request.Request(base + path, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            for line in r.headers.get_all("Set-Cookie") or []:
                name, _, value = line.partition(";")[0].partition("=")
                cookies[name] = value
            return r.status, r.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()
    except OSError as exc:
        return 0, str(exc).encode()


def check(name: str, good: bool, detail: object = "") -> None:
    if not good:
        raise RuntimeError(f"{name}: {detail}")
    print(f"ok  {name}", flush=True)


def wait_ready() -> None:
    for _ in range(90):
        status, body = call("GET", "/api/health")
        if status == 200:
            data = json.loads(body)
            check(f"antwortet mit Version {VERSION}", data["version"] == VERSION, data)
            return
        time.sleep(2)
    raise RuntimeError(f"AuVo antwortet nicht: {status} {body!r}")


def totp(secret: str) -> str:
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    digest = hmac.digest(key, struct.pack(">Q", int(time.time()) // 30), "sha1")
    i = digest[-1] & 15
    return f"{(struct.unpack('>I', digest[i : i + 4])[0] & 0x7FFFFFFF) % 1_000_000:06}"


def sql(statement: str) -> str:
    return compose(
        "exec", "-T", "db", "psql", "-U", "postgres", "-d", "auvo_erp", "-Atc", statement
    )


def backups() -> list[str]:
    out = compose("exec", "-T", "maintenance", "ls", "/sicherungen")
    return sorted(x for x in out.split() if x.startswith("20"))


def run() -> None:
    shutil.copy(HERE / "compose.yaml", work)
    env = (HERE / "beispiel.env").read_text()
    for key, value in {
        "AUVO_PUBLIC_URL": URL,
        "AUVO_PORT": "18080",
        "AUVO_PORTAL_PORT": "18090",
        "AUVO_PORTAL_URL": PORTAL,
        "COMPOSE_PROFILES": "erechnung,portal",
    }.items():
        env, n = re.subn(rf"^{key}=.*$", f"{key}={value}", env, flags=re.M)
        assert n == 1, key
    (work / ".env").write_text(env)

    compose("up", "-d")
    wait_ready()
    status, page = call("GET", "/")
    check("Oberfläche", status == 200 and b'<div id="root">' in page, status)
    asset = re.search(rb'src="(/assets/[^"]+)"', page)[1].decode()
    check("Skript der Oberfläche", call("GET", asset)[0] == 200, asset)
    check(
        "Beschreibung der Schnittstelle gesperrt", b"openapi" not in call("GET", "/openapi.json")[1]
    )

    admin = ("auvo-erp", "user", "create-admin", "erika@example.com", "Test", "--password-stdin")
    compose("exec", "-T", "api", *admin, text=PASSWORD + "\n")
    login = {"email": "erika@example.com", "password": PASSWORD}
    status, body = call("POST", "/api/auth/login", login)
    check("Anmeldung", status == 200, body)
    secret = json.loads(call("POST", "/api/auth/mfa/setup")[1])["secret"]
    status, body = call("POST", "/api/auth/mfa/confirm", {"code": totp(secret)})
    check("Zwei-Faktor", status == 200, body)

    listed = compose("exec", "-T", "api", "auvo-erp", "modules", "list")
    active = {line.split()[0] for line in listed.splitlines() if "aktiv in: standard" in line}
    want = "angebote artikel auftraege bank buchhaltung eingangsrechnungen lager rechnungen"
    check("Module am Anfang", active == set(want.split()), listed)

    company = {
        "company_name": "Testbetrieb",
        "street": "Beispielweg 1",
        "postal_code": "10115",
        "city": "Berlin",
        "email": "erika@example.com",
        "phone": "030 1234567",
        "managers": "Erika Muster",
        "tax_number": "21/815/08150",
        "vat_id": "DE123456789",
        "iban": "DE02120300000000202051",
    }
    status, body = call("PUT", "/api/company", company)
    check("Firmendaten speichern", status == 200, body)
    status, pdf = call("POST", "/api/document-kinds/rechnungen.rechnung/preview")
    check("Rechnung als PDF", status == 200 and pdf.startswith(b"%PDF"), pdf[:300])
    contact = {"values": {"einvoice_contact_name": "Erika Muster"}}
    status, body = call("PUT", "/api/modules/rechnungen/settings", contact)
    check("Einstellung eines Moduls speichern", status == 200, body)
    for fmt in ("zugferd", "xrechnung"):
        status, body = call("POST", "/api/rechnungen/einvoice/sample", {"format": fmt})
        good = status == 200 and not json.loads(body)["errors"] and json.loads(body)["xml_base64"]
        check(f"E-Rechnung {fmt} geprüft", bool(good), body[:600])

    check("Portal antwortet", call("GET", "/api/health", base=PORTAL)[0] == 200)
    check("Portal ohne Weg ins ERP", call("GET", "/api/auth/me", base=PORTAL)[0] == 404)

    who = compose(
        "exec", "-T", "api", "sh", "-c", "id -u; ls /schluessel; touch /opt/x 2>&1 || true"
    )
    check("App nicht als root", who.startswith("10001\n"), who)
    check("App sieht nur ihre Schlüssel", "verwaltung" not in who and "datenbank" not in who, who)
    check("Dateisystem schreibgeschützt", "Read-only" in who, who)

    # Zwei zugleich, dazu vielleicht noch die nächtliche: sie warten aufeinander
    both = "auvo-start backup & auvo-start backup & wait -n && wait -n"
    compose("exec", "-T", "maintenance", "bash", "-c", both)
    dumps = compose("exec", "-T", "maintenance", "sh", "-c", "ls /sicherungen/20*/auvo_erp.dump")
    good = len(dumps.split()) == len(backups()) >= 2
    check("gleichzeitige Sicherungen bleiben getrennt", good, dumps)
    saved = backups()[-1]
    compose("exec", "-T", "maintenance", "auvo-erp", "purge")
    check("Sicherung und Aufräumen", True)
    company["company_name"] = "Nach der Sicherung"
    call("PUT", "/api/company", company)
    out = compose(
        "run", "--rm", "--no-deps", "-T", "maintenance", "restore", saved, "--ja", ok=False
    )
    check("Wiederherstellen nur bei angehaltener App", "läuft noch" in out, out)
    compose("stop", "web", "api", "worker", "portal", "maintenance")
    compose("run", "--rm", "--no-deps", "-T", "maintenance", "restore", saved, "--ja")
    compose("up", "-d")
    wait_ready()
    status, body = call("GET", "/api/company")
    name = json.loads(body).get("company_name") if status == 200 else body
    check("Stand der Sicherung, Anmeldung gilt weiter", name == "Testbetrieb", name)

    # Update: eine ältere Version in der Datenbank löst eine Sicherung aus, eine neuere stoppt
    before = set(backups())
    sql("UPDATE auvo_docker.stand SET version = '0.0.1'")
    compose("down")
    compose("up", "-d")
    wait_ready()
    # Die Meldung zählt, nicht die Anzahl: die nächtliche Sicherung kann dazukommen
    log = compose("logs", "migrate")
    good = "Sichern vor dem Update von 0.0.1" in log and "Sicherung geprüft" in log
    check("Sicherung vor dem Update", good and set(backups()) > before, log)
    check("Version vermerkt", sql("SELECT version FROM auvo_docker.stand").strip() == VERSION)
    sql("UPDATE auvo_docker.stand SET version = '999.0.0'")
    compose("down")
    out = compose("up", "-d", ok=False) + compose("logs", "migrate")
    check("ältere Version startet nicht", "dieses Image ist älter" in out, out)
    check("App bleibt aus", call("GET", "/api/health")[0] == 0)

    # Nach einem gescheiterten Update führt die Sicherung zurück zum alten Stand
    compose("run", "--rm", "--no-deps", "-T", "maintenance", "restore", saved, "--ja")
    compose("up", "-d")
    wait_ready()
    check("Zurück nach gescheitertem Update", call("GET", "/api/company")[0] == 200)

    # Fehlen die Schlüssel zu einer vorhandenen Datenbank, entstehen keine neuen
    compose("down")
    subprocess.run(["docker", "volume", "rm", "auvo-rauchtest_app-keys"], check=True)
    out = compose("up", "-d", ok=False) + compose("logs", "setup")
    check("fehlende Schlüssel fallen auf", "ihre Schlüssel fehlen" in out, out)


with tempfile.TemporaryDirectory(prefix="auvo-rauchtest-", ignore_cleanup_errors=True) as tmp:
    work = Path(tmp)
    try:
        run()
        print("Alles in Ordnung.")
    except Exception as exc:  # noqa: BLE001 – mit den Meldungen der Container beenden
        print(f"FEHLER {exc}\n\n{compose('ps', '-a', ok=False)}")
        print(compose("logs", "--tail", "60", ok=False))
        sys.exit(1)
    finally:
        compose("down", "-v", ok=False)
        # Die Sicherungen gehören dem Benutzer im Container, nur root darf sie löschen
        clean = ["docker", "run", "--rm", "-u", "0:0", "-v", f"{work}:/probelauf"]
        image = f"ghcr.io/auvo-erp/auvo-erp:{VERSION}"
        rm = ["--entrypoint", "rm", image, "-rf", "/probelauf/sicherungen"]
        subprocess.run([*clean, *rm], check=False)
