"""Probelauf der Beispieldaten: compose.demo.yaml starten, anmelden, nachsehen, neu starten.

    python3 deploy/docker/rauchtest_demo.py

Erwartet beide Images lokal wie rauchtest.py und räumt am Ende alles auf.
"""

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
PORT = "18085"
cookies: dict[str, str] = {}


def compose(*args: str, ok: bool = True) -> str:
    cmd = ["docker", "compose", "-p", "auvo-demotest", "-f", "compose.demo.yaml", *args]
    env = os.environ | {"AUVO_DEMO_PORT": PORT}
    r = subprocess.run(cmd, cwd=HERE, env=env, capture_output=True, text=True, timeout=900)
    if ok and r.returncode:
        raise RuntimeError(f"{' '.join(args)}: {r.stdout[-3000:]}{r.stderr[-3000:]}")
    return r.stdout + r.stderr


def call(method: str, path: str, data=None) -> tuple[int, bytes]:
    headers = {"X-Requested-With": "AuvoERP", "Content-Type": "application/json"}
    headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in cookies.items())
    body = None if data is None else json.dumps(data).encode()
    url = f"http://127.0.0.1:{PORT}{path}"
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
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


def health() -> dict:
    for _ in range(60):
        status, body = call("GET", "/api/health")
        if status == 200:
            return json.loads(body)
        time.sleep(2)
    raise RuntimeError(f"AuVo antwortet nicht: {status} {body!r}")


def numbers() -> set[str]:
    status, body = call("GET", "/api/rechnungen/invoices?limit=100")
    check("Rechnungen", status == 200, body)
    return {i["number"] for i in json.loads(body)["items"]}


def run() -> None:
    start = time.monotonic()
    compose("up", "-d")
    login = health()["demo"]
    print(f"    bereit nach {time.monotonic() - start:.0f} Sekunden")
    check("Hinweis auf die Beispieldaten", bool(login))
    status, body = call("POST", "/api/auth/login", login)
    check("Anmeldung ohne zweiten Faktor", status == 200, body)
    check("Zugriff ohne Zwei-Faktor-Pflicht", call("GET", "/api/modules")[0] == 200)
    before = numbers()
    check("Beispielrechnungen", len(before) > 10, before)
    status, body = call("GET", "/api/rechnungen/einvoice/status")
    check("Prüfdienst für E-Rechnungen", bool(json.loads(body)["validator"]), body)

    out = compose(
        "exec", "-T", "api", "curl", "-sS", "--max-time", "10", "https://example.com", ok=False
    )
    check("kein Weg ins Internet", "curl:" in out, out)

    compose("down")
    compose("up", "-d")
    health()
    check("zweiter Start lässt alles, wie es ist", numbers() == before)
    log = compose("logs", "demo")
    check("zweiter Start legt nichts an", "schon da" in log, log)


try:
    run()
    print("Alles in Ordnung.")
except Exception as exc:  # noqa: BLE001 – mit den Meldungen der Container beenden
    print(f"FEHLER {exc}\n\n{compose('ps', '-a', ok=False)}")
    print(compose("logs", "--tail", "60", ok=False))
    sys.exit(1)
finally:
    compose("down", "-v", ok=False)
