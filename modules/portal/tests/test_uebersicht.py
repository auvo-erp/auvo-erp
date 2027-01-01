"""Übersicht (0.87): Freischaltung, Anmeldung mit Einmalcode, nur eigene Vorgänge."""

import re
import uuid

import pytest
from auvo_erp.testing import CSRF, add_user, assign_role, login, make_app
from conftest import CANDIDATES, KIND, OWNERS, PDF, URL
from fastapi.testclient import TestClient
from test_widerruf import mail_account, sql

from auvo_erp_portal import account_api

ACCOUNT = "/api/portal/account"
MAIL = "kim@example.com"


@pytest.fixture(autouse=True)
def frei():
    for throttle in (account_api.REQUESTS, account_api.ADDRESSES, account_api.GUESSES):
        throttle.clear()


def firma(api, name="Brandt GmbH", mail=MAIL) -> dict:
    contacts = [{"first_name": "Kim", "last_name": "Brandt", "email": mail}]
    data = {"kind": "company", "company_name": name, "email": "info@example.com"}
    r = api.post("/api/parties", json=data | {"contacts": contacts})
    assert r.status_code == 201, r.text
    return r.json()


def grant(api, p: dict, enabled=True, contact=True, code=200) -> dict:
    contact_id = p["contacts"][0]["id"] if contact else None
    body = {"contact_id": contact_id, "enabled": enabled}
    r = api.put(f"/api/portal/parties/{p['id']}/access", json=body)
    assert r.status_code == code, r.text
    return r.json()


def target(p: dict) -> str:
    """Vorgang des Prüfmoduls, der diesem Kunden gehört."""
    found = uuid.uuid4()
    OWNERS[found] = uuid.UUID(p["id"])
    return str(found)


def codes(db_url) -> list[str]:
    rows = sql(db_url, "SELECT subject FROM mail_outbox WHERE subject LIKE '%Ihr Code%'")
    return [r.subject[:6] for r in rows]


def request_code(portal, mail=MAIL, code=202):
    r = portal.post(f"{ACCOUNT}/code", json={"email": mail})
    assert r.status_code == code, r.text
    return r


def sign_in(portal, db_url, mail=MAIL) -> None:
    request_code(portal, mail)
    r = portal.post(f"{ACCOUNT}/login", json={"code": codes(db_url)[-1]})
    assert r.status_code == 204, r.text


def test_anmelden_und_uebersicht(api, portal, db_url):
    mail_account(api)
    assert portal.get("/api/portal/info").json()["login"] is False
    p, other = firma(api), firma(api, "Fremd GmbH", "fremd@example.com")
    mine, foreign = target(p), target(other)
    grant(api, p)
    assert portal.get("/api/portal/info").json()["login"] is True
    assert portal.get(ACCOUNT).status_code == 401

    # Groß- und Kleinschreibung egal
    sign_in(portal, db_url, "Kim@Example.com")
    data = portal.get(ACCOUNT).json()
    assert data["person"] == "Brandt GmbH"
    assert [(e["kind"], e["id"], e["party"]) for e in data["entries"]] == [(KIND, mine, None)]

    view = portal.get(f"{ACCOUNT}/{KIND}/{mine}").json()
    assert view["base"] == f"{ACCOUNT}/{KIND}/{mine}"
    assert portal.get(f"{view['base']}/files/{PDF.id}").content.startswith(b"%PDF")
    r = portal.post(f"{view['base']}/answer", json={"action": "ja", "name": "Kim Brandt"})
    assert r.status_code == 200 and r.json()["result"]["name"] == "Kim Brandt"
    seen = sql(db_url, "SELECT summary FROM audit_log WHERE action = 'portal.account.answer'")
    assert MAIL in seen[0].summary

    # fremde Vorgänge gibt es nicht, auch nicht mit bekannter Nummer
    for path in ("", f"/files/{PDF.id}"):
        assert portal.get(f"{ACCOUNT}/{KIND}/{foreign}{path}").status_code == 404
    r = portal.post(f"{ACCOUNT}/{KIND}/{foreign}/answer", json={"action": "ja", "name": "Kim"})
    assert r.status_code == 404
    assert portal.get(f"{ACCOUNT}/gibt.es-nicht/{mine}").status_code == 404

    assert portal.post(f"{ACCOUNT}/logout").status_code == 204
    assert portal.get(ACCOUNT).status_code == 401


def test_code_verraet_nichts_und_laeuft_ab(api, portal, db_url):
    mail_account(api)
    grant(api, firma(api))
    known = request_code(portal)
    unknown = request_code(portal, "niemand@example.com")
    assert known.json() == unknown.json()
    # freigeschaltet ist der Ansprechpartner, nicht die allgemeine Adresse
    request_code(portal, "info@example.com")
    assert len(codes(db_url)) == 1
    # der Code gilt nur für die Anfrage aus diesem Browser, sie ist inzwischen ersetzt
    r = portal.post(f"{ACCOUNT}/login", json={"code": codes(db_url)[0]})
    assert r.status_code == 400

    request_code(portal)
    good = codes(db_url)[-1]
    sql(db_url, "UPDATE portal_codes SET expires_at = now() - interval '1 minute'")
    assert portal.post(f"{ACCOUNT}/login", json={"code": good}).status_code == 400
    request_code(portal)
    good = codes(db_url)[-1]
    wrong = "000000" if good != "000000" else "111111"
    for _ in range(5):
        assert portal.post(f"{ACCOUNT}/login", json={"code": wrong}).status_code == 400
    assert portal.post(f"{ACCOUNT}/login", json={"code": good}).status_code == 400


def test_code_nur_einmal(api, portal, db_url):
    mail_account(api)
    grant(api, firma(api))
    request_code(portal)
    cookie = portal.cookies.get("auvo_portal_login")
    body = {"code": codes(db_url)[-1]}
    assert portal.post(f"{ACCOUNT}/login", json=body).status_code == 204
    portal.cookies.set("auvo_portal_login", cookie, path=ACCOUNT)
    assert portal.post(f"{ACCOUNT}/login", json=body).status_code == 400


def test_gespeichert_sind_nur_pruefsummen(api, portal, db_url):
    mail_account(api)
    grant(api, firma(api))
    request_code(portal)
    code, request = codes(db_url)[-1], portal.cookies.get("auvo_portal_login").strip('"')
    row = str(sql(db_url, "SELECT * FROM portal_codes")[0])
    assert request not in row and not re.search(rf"\b{code}\b", row)


def test_drossel(api, portal):
    grant(api, firma(api))
    for _ in range(5):
        request_code(portal, "niemand@example.com")
    request_code(portal, "Niemand@example.com", code=429)


@pytest.mark.parametrize("how", ["sperren", "adresse", "loeschen", "archivieren"])
def test_zugriff_endet_sofort(api, portal, db_url, how):
    mail_account(api)
    p = firma(api)
    contact = f"/api/parties/{p['id']}/contacts/{p['contacts'][0]['id']}"
    grant(api, p)
    sign_in(portal, db_url)
    assert portal.get(ACCOUNT).status_code == 200
    if how == "sperren":
        grant(api, p, enabled=False)
    elif how == "adresse":
        r = api.patch(contact, json={"email": "neu@example.com"})
        assert r.status_code == 200, r.text
    elif how == "loeschen":
        r = api.delete(contact)
        assert r.status_code in (200, 204), r.text
    else:
        r = api.patch(f"/api/parties/{p['id']}", json={"archived": True})
        assert r.status_code == 200, r.text
    assert portal.get(ACCOUNT).status_code == 401


def test_mehrere_kunden(api, portal, db_url):
    mail_account(api)
    a, b, c = firma(api, "A GmbH"), firma(api, "B GmbH"), firma(api, "C GmbH")
    for p in (a, b, c):
        target(p)
    grant(api, a)
    grant(api, b)
    sign_in(portal, db_url)
    data = portal.get(ACCOUNT).json()
    assert data["person"] == MAIL
    assert {e["party"] for e in data["entries"]} == {"A GmbH", "B GmbH"}  # C nicht freigeschaltet


def test_einladung_und_liste(api, db_url):
    mail_account(api)
    p = firma(api)
    path = f"/api/portal/parties/{p['id']}/access/invite"
    body = {"contact_id": p["contacts"][0]["id"]}
    assert api.post(path, json=body).status_code == 409  # erst freischalten
    grant(api, p)
    r = api.post(path, json=body)
    assert r.status_code == 200 and r.json()["people"][1]["invited_at"], r.text
    mail = sql(db_url, "SELECT to_addrs, body_text FROM mail_outbox")[0]
    assert mail.to_addrs == [MAIL] and f"{URL}/" in mail.body_text
    assert [x["name"] for x in api.get("/api/portal/access").json()] == ["Brandt GmbH: Kim Brandt"]


def test_ohne_adresse_kein_zugang(api):
    r = api.post("/api/parties", json={"kind": "company", "company_name": "Ohne GmbH"})
    grant(api, r.json(), contact=False, code=409)


def test_rechte(api, db_url, tenant_id):
    p = firma(api)
    user = add_user(db_url, tenant_id, "lesen@example.com")
    assign_role(db_url, tenant_id, user, "readonly")
    app = make_app(db_url, CANDIDATES, portal_url=URL)
    with TestClient(app, headers=CSRF) as reader:
        login(reader, "lesen@example.com")
        assert reader.get(f"/api/portal/parties/{p['id']}/access").status_code == 200
        grant(reader, p, code=403)


def test_datenschutz(api, portal, db_url):
    mail_account(api)
    p = firma(api)
    grant(api, p)
    sign_in(portal, db_url)
    sections = api.get(f"/api/privacy/parties/{p['id']}/access").json()["sections"]
    found = [i for s in sections if s["label"] == "Zugang zum Kundenportal" for i in s["items"]]
    assert found[0]["fields"]["E-Mail"] == MAIL
    sql(db_url, "UPDATE mail_outbox SET status = 'sent'")
    plan = api.get(f"/api/privacy/parties/{p['id']}/erasure").json()
    body = {"fingerprint": plan["fingerprint"], "number": p["number"]}
    r = api.post(f"/api/privacy/parties/{p['id']}/erasure", json=body)
    assert r.status_code == 200, r.text
    assert (
        sql(
            db_url,
            "SELECT (SELECT count(*) FROM portal_access) + (SELECT count(*) FROM portal_sessions)",
        )[0][0]
        == 0
    )
