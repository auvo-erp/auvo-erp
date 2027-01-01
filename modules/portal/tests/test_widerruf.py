"""Rechtstexte und Widerruf ohne Link (0.86)."""

import pytest
from auvo_erp.testing import CSRF, add_user, assign_role, login, make_app
from conftest import CANDIDATES, URL
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from auvo_erp_portal.api import WITHDRAWALS

PDF = b"%PDF-1.7 Text"
FORM = {"name": "Kim Brandt", "contract": "Angebot A1", "email": "kim@example.com"}
KINDS = ("terms", "withdrawal", "warranty")


@pytest.fixture(autouse=True)
def frei():
    WITHDRAWALS.clear()


def sql(db_url: str, query: str) -> list:
    engine = create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(
            text("SELECT set_config('app.tenant_id', (SELECT id::text FROM tenants), true)")
        )
        result = conn.execute(text(query))
        rows = result.all() if result.returns_rows else []
    engine.dispose()
    return rows


def upload(api, kind="withdrawal", data=PDF, code=201, name="text.pdf") -> dict:
    r = api.post("/api/portal/documents", data={"kind": kind}, files={"file": (name, data)})
    assert r.status_code == code, r.text
    return r.json()


def mail_account(api) -> None:
    r = api.post(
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


def withdraw(portal, code=201, **values) -> dict:
    r = portal.post("/api/portal/withdraw", json=FORM | values)
    assert r.status_code == code, r.text
    return r.json()


def test_rechtstexte_hinterlegen_und_ersetzen(api, db_url):
    gaps = api.get("/api/portal/state").json()["consumer_gaps"]
    assert gaps[:3] == ["AGB", "Widerrufsbelehrung", "Mitteilung zur Gewährleistung"]
    upload(api, "terms", b"<html>", 422)
    upload(api, "terms", b"\x89PNG\r\n\x1a\n", 422)  # Bilder nur für die Gewährleistung
    upload(api, "warranty", b"\x89PNG\r\n\x1a\n", name="hinweis.png")
    first = upload(api, "terms")["documents"]
    second = upload(api, "terms", PDF + b" neu")["documents"]
    ids = [next(d["id"] for d in docs if d["kind"] == "terms") for docs in (first, second)]
    assert ids[0] != ids[1] and len(second) == 2
    assert sql(db_url, "SELECT count(*) FROM portal_documents")[0][0] == 3  # alte Fassung bleibt
    r = api.get(f"/api/portal/documents/{ids[1]}/content")
    assert r.content == PDF + b" neu" and "attachment" in r.headers["content-disposition"]


def test_widerruf_ohne_link(api, portal, db_url):
    assert portal.get("/api/portal/info").json()["withdrawal"] is False
    upload(api)
    assert portal.get("/api/portal/info").json()["withdrawal"] is True
    mail_account(api)
    values = {"notify_email": "chef@example.com"}
    r = api.put("/api/modules/portal/settings", json={"values": values})
    assert r.status_code == 200, r.text
    done = withdraw(portal, scope="nur die Tasse")
    assert done["mailed"] is True and done["received_at"]
    mails = sql(db_url, "SELECT to_addrs, body_text, kind FROM mail_outbox ORDER BY kind")
    assert [(m.to_addrs, m.kind) for m in mails] == [
        (["kim@example.com"], "external"),
        (["chef@example.com"], "internal"),
    ]
    for part in ("Kim Brandt", "Angebot A1", "nur die Tasse", "Uhr"):
        assert part in mails[0].body_text
    row = api.get("/api/portal/withdrawals").json()[0]
    assert (row["contract"], row["path"], row["handled_at"]) == ("Angebot A1", None, None)
    path = f"/api/portal/withdrawals/{row['id']}/handle"
    r = api.post(path, json={"done": True, "note": "Ware zurück"})
    assert r.json()["handled_by"] and r.json()["note"] == "Ware zurück"
    assert api.post(path, json={"done": False}).json()["handled_at"] is None


def test_widerruf_zaehlt_auch_ohne_mailkonto(api, portal):
    assert withdraw(portal)["mailed"] is False
    assert len(api.get("/api/portal/withdrawals").json()) == 1


def test_widerruf_nicht_missbrauchbar(api, portal):
    withdraw(portal, 422, name="K")
    withdraw(portal, 422, email="keine")
    withdraw(portal, 422, scope="Gewinn: https://boese.example.com")
    withdraw(portal, 404, token="falsch")
    for _ in range(3):
        withdraw(portal)
    withdraw(portal, 429, email="KIM@example.com")
    withdraw(portal, email="andere@example.com")


def test_rechte(api, portal, db_url, tenant_id):
    withdraw(portal)
    row = api.get("/api/portal/withdrawals").json()[0]
    user = add_user(db_url, tenant_id, "lesen@example.com")
    assign_role(db_url, tenant_id, user, "readonly")
    app = make_app(db_url, CANDIDATES, portal_url=URL)
    with TestClient(app, headers=CSRF) as reader:
        login(reader, "lesen@example.com")
        assert reader.get("/api/portal/state").status_code == 200
        upload(reader, code=403)
        path = f"/api/portal/withdrawals/{row['id']}/handle"
        assert reader.post(path, json={"done": True}).status_code == 403


def test_datenschutz(api, portal):
    r = api.post(
        "/api/parties",
        json={"kind": "person", "last_name": "Brandt", "email": "kim@example.com"},
    )
    assert r.status_code == 201, r.text
    withdraw(portal)
    row = api.get("/api/portal/withdrawals").json()[0]
    assert row["party_id"] == r.json()["id"]
    sections = api.get(f"/api/privacy/parties/{row['party_id']}/access").json()["sections"]
    found = [i for s in sections if s["label"] == "Widerrufe" for i in s["items"]]
    assert found[0]["fields"]["E-Mail"] == "kim@example.com"
