"""Grenzen für Anfragen und Anmeldung: Größe des Inhalts, Aussperren, Internetadressen."""

import pytest
from conftest import ADMIN_EMAIL, ADMIN_PASSWORD, TOTP_SECRET, login
from pyotp import TOTP

from auvo_erp import core_api
from auvo_erp.auth.service import DEVICE_COOKIE
from auvo_erp.body_limit import NORMAL, SMALL
from auvo_erp.fields.validation import web_address

GOOD = {"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD}
BAD = GOOD | {"password": "falsch"}
JSON = {"content-type": "application/json"}


def _chunks(size: int):
    for _ in range(size // 65536 + 1):
        yield b" " * 65536


def test_grosse_anfragen_ohne_anmeldung(anon):
    for path in ("/api/parties", "/api/auth/login"):
        assert anon.post(path, content=b" " * (SMALL + 1), headers=JSON).status_code == 413
        # ohne Längenangabe, stückweise gesendet
        assert anon.post(path, content=_chunks(SMALL), headers=JSON).status_code in (400, 413)
    # Upload ohne Sitzung
    r = anon.post("/api/documents/templates", files={"file": ("x.odt", b"x" * SMALL * 2)})
    assert r.status_code == 413


def test_grosse_anfragen_angemeldet(api):
    r = api.post("/api/parties", content=b" " * (NORMAL + 1), headers=JSON)
    assert r.status_code == 413 and r.json()["detail"] == "Anfrage ist zu groß"
    assert api.post("/api/parties", content=_chunks(NORMAL), headers=JSON).status_code in (400, 413)
    # unter der Grenze und Uploads kommen bei der Route an
    body = {"kind": "company", "company_name": "Muster", "notes": "x" * 200_000}
    assert api.post("/api/parties", json=body).status_code == 201


def _attack(client, n: int = 6) -> None:
    """Fehlversuche von einem fremden Gerät."""
    kept = client.cookies.get(DEVICE_COOKIE)
    client.cookies.clear()
    for _ in range(n):
        client.post("/api/auth/login", json=BAD)
    assert client.post("/api/auth/login", json=GOOD).status_code == 401
    if kept:
        client.cookies.set(DEVICE_COOKIE, kept)


def _full_login(client) -> None:
    assert client.post("/api/auth/login", json=GOOD).json()["status"] == "mfa_required"
    assert DEVICE_COOKIE not in client.cookies  # erst nach dem zweiten Faktor
    r = client.post("/api/auth/mfa/verify", json={"code": TOTP(TOTP_SECRET).now()})
    assert r.status_code == 200, r.text
    assert "path=/api/auth;" in r.headers["set-cookie"].lower()


def test_bekanntes_geraet_nicht_aussperrbar(anon, admin_id):
    _full_login(anon)
    _attack(anon)
    assert anon.post("/api/auth/login", json=GOOD).status_code == 200
    # die Sperre für andere Geräte läuft weiter
    _attack(anon, 0)


def test_bekanntes_geraet_hat_eigene_grenze(anon, admin_id):
    _full_login(anon)
    for _ in range(5):
        assert anon.post("/api/auth/login", json=BAD).status_code == 401
    assert anon.post("/api/auth/login", json=GOOD).status_code == 401
    anon.cookies.clear()  # das Konto selbst ist nicht gesperrt
    assert anon.post("/api/auth/login", json=GOOD).status_code == 200


def test_gefaelschtes_kennzeichen_hilft_nicht(anon, admin_id):
    _attack(anon)
    anon.cookies.set(DEVICE_COOKIE, f"{admin_id}:abc")
    assert anon.post("/api/auth/login", json=GOOD).status_code == 401


def test_kennzeichen_gilt_nur_fuer_eigenes_konto(anon, db_url, tenant_id, admin_id):
    from conftest import add_user

    add_user(db_url, tenant_id, "user@example.com", password="Ein-Passwort-fuer-User-1")
    login(anon, "user@example.com", "Ein-Passwort-fuer-User-1")
    assert DEVICE_COOKIE in anon.cookies
    kept = anon.cookies.get(DEVICE_COOKIE)
    _attack(anon)
    anon.cookies.set(DEVICE_COOKIE, kept)
    assert anon.post("/api/auth/login", json=GOOD).status_code == 401


@pytest.mark.parametrize(
    "bad", ["javascript:alert(1)", "javascript://x.de/%0aalert(1)", "data:text/html,x", "http://["]
)
def test_website_nur_http(api, bad):
    with pytest.raises(ValueError):
        web_address(bad)
    body = {"kind": "company", "company_name": "Muster", "website": bad}
    assert api.post("/api/parties", json=body).status_code == 422
    ok = api.post("/api/parties", json=body | {"website": " www.example.com "}).json()
    assert ok["website"] == "https://www.example.com"
    r = api.patch(f"/api/parties/{ok['id']}", json={"website": bad})
    assert r.status_code == 422
    assert api.patch(f"/api/parties/{ok['id']}", json={"website": ""}).json()["website"] is None


def test_csv_text():
    assert core_api.csv_text(None) == "" and core_api.csv_text("Vinyl - weiß") == "Vinyl - weiß"
    for value in ("=1+1", "+49", "-1", "@x", "\t=1"):
        assert core_api.csv_text(value) == "'" + value
