"""Angebote online annehmen (0.86): Link in der Mail, Antwort im Portal, Verbraucher, Widerruf."""

import re

import pytest
from auvo_erp.portal import create_app
from auvo_erp.testing import CSRF, login, make_app, settings_for
from auvo_erp_artikel import ArtikelModul
from auvo_erp_portal import PortalModul
from auvo_erp_portal.api import FAILURES, WITHDRAWALS
from fastapi.testclient import TestClient
from test_angebote import party, quote, sql

from auvo_erp_angebote import AngeboteModul

CANDIDATES = [
    ("artikel", lambda: ArtikelModul),
    ("portal", lambda: PortalModul),
    ("angebote", lambda: AngeboteModul),
]
URL = "https://kunden.example.com"
QUOTES = "/api/angebote/quotes"
BESTELLT = {"action": "accepted", "checks": ["terms"]}
LINES = [
    {"kind": "free", "name": "Shirt mit Name", "unit_price_gross": "20.00", "custom_made": True},
    {"kind": "text", "description": "Hinweis"},
    {"kind": "free", "name": "Tasse", "unit_price_gross": "10.00"},
]


@pytest.fixture
def api(db_url, admin_id):
    with TestClient(make_app(db_url, CANDIDATES, portal_url=URL), headers=CSRF) as client:
        login(client)
        r = client.post(
            "/api/mail/accounts",
            json={
                "purpose": "offer",
                "host": "127.0.0.1",
                "port": 2525,
                "security": "starttls",
                "username": "test",
                "password": "geheim-genug-123",
                "from_name": "Angebote",
                "from_address": "angebote@example.com",
            },
        )
        assert r.status_code == 201, r.text
        yield client


@pytest.fixture
def portal(db_url):
    FAILURES.clear()
    WITHDRAWALS.clear()
    settings = settings_for(db_url, portal_url=URL, public_url="https://erp.example.com")
    with TestClient(create_app(settings, CANDIDATES), headers=CSRF) as client:
        yield client


def person(api) -> dict:
    data = {"kind": "person", "first_name": "Kim", "last_name": "Brandt"}
    r = api.post("/api/parties", json=data | {"email": "kim@example.com"})
    assert r.status_code == 201, r.text
    return r.json()


def settings(api, **values) -> None:
    r = api.put("/api/modules/portal/settings", json={"values": values})
    assert r.status_code == 200, r.text


def ready(api) -> None:
    """Alles hinterlegen, was Verbraucher sehen müssen."""
    for kind in ("terms", "withdrawal", "warranty"):
        r = api.post(
            "/api/portal/documents",
            data={"kind": kind},
            files={"file": (f"{kind}.pdf", b"%PDF-1.7 " + kind.encode())},
        )
        assert r.status_code == 201, r.text
    settings(
        api,
        consumers=True,
        order_info="Überweisung, Lieferung in Deutschland",
        imprint_url="https://example.com/impressum",
        privacy_url="https://example.com/datenschutz",
        notify_email="chef@example.com",
    )


def send(api, q: dict, code=200, **values) -> dict:
    data = {"to": ["kim@example.com"], "subject": "Ihr Angebot", "body": "Hallo\n{link}\nGruß"}
    r = api.post(f"{QUOTES}/{q['id']}/send", json=data | {"online": True} | values)
    assert r.status_code == code, r.text
    return r.json()


def mails(db_url: str) -> list:
    return sql(
        db_url,
        "SELECT to_addrs, subject, body_text, kind, "
        "(SELECT count(*) FROM mail_attachments a WHERE a.mail_id = m.id) AS files "
        "FROM mail_outbox m ORDER BY created_at, kind",
    )


def token(db_url: str) -> str:
    found = [re.search(re.escape(URL) + r"/#(\S+)", m.body_text) for m in mails(db_url)]
    return [m for m in found if m][-1].group(1)


def view(portal, key: str) -> dict:
    r = portal.post("/api/portal/open", json={"token": key})
    assert r.status_code == 200, r.text
    return r.json()


def reply(portal, v: dict, code=200, **values) -> dict:
    data = {"action": "accepted", "name": "Kim Brandt"} | values
    r = portal.post(f"{v['base']}/answer", json=data)
    assert r.status_code == code, r.text
    return r.json()


def test_firma_nimmt_an(api, portal, db_url):
    q = quote(api, party(api), subject="Vereinsshirts", lines=LINES)
    sent = send(api, q)
    v = view(portal, token(db_url))
    assert v["title"] == "Angebot" and sent["number"] in v["reference"]
    assert [a["label"] for a in v["actions"]] == ["Angebot annehmen", "Ablehnen"]
    assert v["hints"] == [] and v["contract"] is None
    assert v["total"] == "30,00 €"
    pdf = portal.get(f"{v['base']}/files/{v['files'][0]['id']}")
    assert pdf.content.startswith(b"%PDF")
    done = reply(portal, v, comment="Bitte bald")
    assert done["actions"] == [] and done["result"]["label"] == "Angenommen"
    reply(portal, v, code=409)
    assert api.get(f"{QUOTES}/{q['id']}").json()["status"] == "accepted"
    online = api.get(f"{QUOTES}/{q['id']}/online").json()
    assert online["opened_at"] and online["answers"][0]["comment"] == "Bitte bald"
    assert online["answers"][0]["consumer"] is False
    last = mails(db_url)[1:]
    assert {(m.kind, m.files) for m in last} == {("external", 1), ("internal", 0)}


def test_ablehnen_und_zuruecknehmen(api, portal, db_url):
    q = quote(api, party(api))
    send(api, q)
    v = view(portal, token(db_url))
    assert reply(portal, v, action="declined")["result"]["label"] == "Abgelehnt"
    r = api.post(f"{QUOTES}/{q['id']}/status", json={"status": "open"})
    assert r.status_code == 200, r.text
    again = view(portal, token(db_url))
    assert again["result"] is None and len(again["actions"]) == 2


def test_ersetzt_oder_abgelaufen_nur_ansehen(api, portal, db_url):
    q = quote(api, party(api))
    send(api, q)
    key = token(db_url)
    v = view(portal, key)
    sql(db_url, "UPDATE angebote_quotes SET valid_until = '2020-01-01' RETURNING id")
    old = view(portal, key)
    assert old["actions"] == [] and "01.01.2020" in old["notice"] and old["files"]
    reply(portal, v, code=409)
    sql(db_url, "UPDATE angebote_quotes SET status = 'replaced' RETURNING id")
    assert "überholt" in view(portal, key)["notice"]


def test_neue_version_nicht_nach_annahme(api, portal, db_url):
    q = quote(api, party(api))
    send(api, q)
    new = api.post(f"{QUOTES}/{q['id']}/new-version").json()
    reply(portal, view(portal, token(db_url)))
    r = api.post(f"{QUOTES}/{new['id']}/finalize")
    assert r.status_code == 409 and "angenommen" in r.json()["detail"]
    assert api.get(f"{QUOTES}/{q['id']}").json()["status"] == "accepted"


def test_privatkunde_erst_mit_rechtstexten(api, portal, db_url):
    q = quote(api, person(api), lines=LINES)
    assert "Freischaltung" in send(api, q, code=409)["detail"]
    ready(api)
    send(api, q)
    key = token(db_url)
    assert view(portal, key)["actions"][0]["label"] == "Zahlungspflichtig bestellen"
    # wieder abgeschaltet: nur ablehnen geht noch
    settings(api, consumers=False)
    v = view(portal, key)
    assert [a["key"] for a in v["actions"]] == ["declined"] and "nicht möglich" in v["notice"]
    reply(portal, v, code=409, checks=["terms"])


def test_privatkunde_bestellt_und_widerruft(api, portal, db_url):
    ready(api)
    q = quote(api, person(api), lines=LINES)
    number = send(api, q)["number"]
    key = token(db_url)
    v = view(portal, key)
    assert v["order_info"] and {d["kind"] for d in v["documents"]} == {
        "terms",
        "withdrawal",
        "warranty",
    }
    assert v["hints"][0].startswith("Für Position 1 besteht kein Widerrufsrecht")
    assert v["lines"][0]["note"] == "individuell angefertigt" and v["lines"][2]["note"] is None
    doc = portal.get(f"{v['base']}/files/{v['documents'][0]['id']}")
    assert doc.content.startswith(b"%PDF")
    reply(portal, v, code=422)  # AGB nicht bestätigt
    shown = [d["id"] for d in v["documents"]]
    reply(portal, v, code=409, checks=["terms"], documents=shown[:2])  # AGB inzwischen neu
    done = reply(portal, v, checks=["terms"], documents=shown)
    assert done["result"]["label"] == "Bestellt" and done["contract"] == f"Angebot {number}"
    confirm = next(m for m in mails(db_url) if m.subject.startswith("Bestätigung"))
    assert confirm.files == 4 and "Widerrufsrecht" in confirm.body_text
    stored = sql(db_url, "SELECT consumer, documents FROM angebote_answers")[0]
    assert stored.consumer and len(stored.documents) == 3

    data = {"name": "Kim Brandt", "contract": number, "email": "kim@example.com"}
    for extra in ({"token": key}, {}):  # über den Link und ohne ihn, nur mit der Nummer
        r = portal.post("/api/portal/withdraw", json=data | extra)
        assert r.status_code == 201 and r.json()["mailed"], r.text
    rows = api.get("/api/portal/withdrawals").json()
    assert {w["path"] for w in rows} == {f"/angebote/{q['id']}"}


def test_haekchen_bleibt_beim_kopieren(api):
    q = quote(api, party(api), lines=LINES)
    copy = api.post(f"{QUOTES}/{q['id']}/copy", json={}).json()
    assert [ln["custom_made"] for ln in copy["lines"]] == [True, False, False]


def test_link_sperren(api, portal, db_url):
    q = quote(api, party(api))
    send(api, q)
    key = token(db_url)
    r = api.post(f"{QUOTES}/{q['id']}/online/withdraw", json={})
    assert r.status_code == 200 and r.json()["sent_to"] is None
    assert portal.post("/api/portal/open", json={"token": key}).status_code == 404


def test_ohne_portal_kein_link(api):
    api.app.state.settings.portal_url = None
    q = quote(api, party(api))
    send(api, q, code=409)
    assert api.get(f"{QUOTES}/{q['id']}/online").json()["ready"] is False
    send(api, q, online=False, body="Hallo")
