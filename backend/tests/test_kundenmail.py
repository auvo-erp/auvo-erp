"""Mails an Kunden aus der Kundenakte: Versand mit Anhängen, Vorlagen, Rechte, Archiv."""

import asyncio
import json

import pytest
from conftest import ADMIN_EMAIL, CSRF, add_tenant, add_user, assign_role, login, make_app
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

# SMTP-Testserver und TLS-Vertrauen aus den Mail-Tests (autouse gilt auch hier)
from test_mail import (  # noqa: F401
    account_payload,
    cert,
    run_worker,
    smtp,
    trust_test_cert,
)

from auvo_erp.db import make_engine, make_sessionmaker
from auvo_erp.mail import service as mail_service

PW = "Ein-sicheres-Testpasswort-42"

FIRMA = {
    "kind": "company",
    "company_name": "Brandt Logistik GmbH",
    "email": "info@brandt.example.com",
    "contacts": [
        {
            "salutation": "Frau",
            "first_name": "Jana",
            "last_name": "Brandt",
            "email": "jana@brandt.example.com",
            "is_primary": True,
        },
        {"first_name": "Olaf", "last_name": "Peters", "position": "Fuhrpark"},
    ],
}


@pytest.fixture
def party(api):
    r = api.post("/api/parties", json=FIRMA)
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture
def konto(api, smtp):  # noqa: F811
    r = api.post(
        "/api/mail/accounts",
        json=account_payload(smtp.port, purpose="general", from_address="info@example.com"),
    )
    assert r.status_code == 201, r.text
    return r.json()


def send(client, party_id, files=(), **data):
    body = {"to": ["jana@brandt.example.com"], "subject": "Ihre Druckdaten", "body": "Hallo"}
    body |= data
    return client.post(
        f"/api/parties/{party_id}/mails",
        data={"data": json.dumps(body)},
        files=[("files", f) for f in files],
    )


# ---------- Versand ----------


def test_mail_mit_anhang(api, db_url, party, konto, smtp):  # noqa: F811
    pdf = b"%PDF-1.4 Korrekturabzug" + bytes(range(256))
    contact = party["contacts"][0]
    r = send(
        api,
        party["id"],
        files=[("Korrektur Abzug.pdf", pdf, "application/pdf")],
        cc=["chef@brandt.example.com"],
        contact_id=contact["id"],
    )
    assert r.status_code == 201, r.text
    m = r.json()
    assert m["status"] == "queued" and m["contact_id"] == contact["id"]
    assert m["bcc_addrs"] == [ADMIN_EMAIL]  # Blindkopie an mich ist Standard
    assert [f["filename"] for f in m["files"]] == ["Korrektur Abzug.pdf"]

    assert run_worker(db_url) == 1
    msg = smtp.messages[0]
    assert msg["To"] == "jana@brandt.example.com" and msg["Cc"] == "chef@brandt.example.com"
    assert "Bcc" not in msg  # Blindkopie steht nur im Umschlag
    assert ADMIN_EMAIL in smtp.envelopes[0].rcpt_tos
    att = next(msg.iter_attachments())
    assert att.get_filename() == "Korrektur Abzug.pdf"
    assert att.get_content() == pdf
    assert "Muster GmbH" in msg.get_body(preferencelist=("plain",)).get_content()  # Signatur

    # Verlauf in der Akte, Anhang herunterladen
    mails = api.get(f"/api/parties/{party['id']}/mails").json()
    assert len(mails) == 1 and mails[0]["status"] == "sent" and mails[0]["attachments"] == 1
    assert mails[0]["author"] == "Admin"
    detail = api.get(f"/api/parties/{party['id']}/mails/{m['id']}").json()
    url = f"/api/parties/{party['id']}/mails/{m['id']}/attachments/{detail['files'][0]['id']}"
    r = api.get(url)
    assert r.status_code == 200 and r.content == pdf
    assert r.headers["content-type"] == "application/octet-stream"
    assert r.headers["content-disposition"].startswith("attachment;")

    # verschlüsselt gespeichert, Mail als extern archiviert, Audit in der Akte
    engine = create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(
            text("SELECT set_config('app.tenant_id', (SELECT id::text FROM tenants), true)")
        )
        stored = conn.execute(text("SELECT content_encrypted FROM files")).scalar_one()
        kind = conn.execute(text("SELECT kind FROM mail_outbox")).scalar_one()
    engine.dispose()
    assert b"Korrekturabzug" not in bytes(stored) and kind == "external"
    log = api.get("/api/audit", params={"entity_type": "party", "entity_id": party["id"]}).json()[
        "items"
    ]
    assert log[0]["action"] == "party.mail_sent"


def test_ohne_blindkopie_und_eingaben_pruefen(api, party, konto):
    r = send(api, party["id"], bcc_me=False)
    assert r.json()["bcc_addrs"] == []
    r = send(api, party["id"], to=[])
    assert r.status_code == 422 and "Empfänger" in r.json()["detail"][0]["msg"]
    r = send(api, party["id"], to=["kein-mail"])
    assert r.status_code == 422 and r.json()["detail"][0]["loc"] == ["body", "to", 0]
    r = send(api, party["id"], purpose="system")
    assert r.status_code == 422
    other = api.post("/api/parties", json={**FIRMA, "company_name": "Andere GmbH"}).json()
    r = send(api, party["id"], contact_id=other["contacts"][0]["id"])
    assert r.status_code == 422


def test_anhang_grenzen(api, db_url, party, konto):
    r = send(api, party["id"], files=[("rechnung.pdf.exe", b"MZ", "application/x-msdownload")])
    assert r.status_code == 422 and "nicht erlaubt" in r.json()["detail"][0]["msg"]
    with TestClient(make_app(db_url, mail_attachments_max_mb=1), headers=CSRF) as c:
        login(c)
        big = b"x" * (1024 * 1024 + 1)
        r = send(c, party["id"], files=[("gross.bin", big, "application/octet-stream")])
        assert r.status_code == 422 and "1 MB" in r.json()["detail"][0]["msg"]
    assert api.get(f"/api/parties/{party['id']}/mails").json() == []


def test_ohne_mailkonto(api, party):
    r = send(api, party["id"])
    assert r.status_code == 422 and "Kein E-Mail-Konto" in r.json()["detail"]


# ---------- Vorlagen ----------


def test_kundenvorlage(api, party, konto):
    r = api.post(
        "/api/mail/customer-templates",
        json={"name": "Druckdaten", "subject": "Druckdaten {{ x }}", "body": "x"},
    )
    assert r.status_code == 422 and r.json()["detail"][0]["loc"] == ["body", "subject"]
    t = api.post(
        "/api/mail/customer-templates",
        json={
            "name": "Druckdaten anfordern",
            "purpose": "general",
            "subject": "Druckdaten für {{ firma }} ({{ kundennummer }})",
            "body": "{{ anrede }},\n\nbitte senden Sie uns die Druckdaten.\n\n"
            "Viele Grüße\n{{ mein_name }}",
        },
    ).json()
    assert (
        api.post(
            "/api/mail/customer-templates",
            json={"name": "Druckdaten anfordern", "subject": "a", "body": "b"},
        ).status_code
        == 409
    )

    opts = api.get(f"/api/parties/{party['id']}/mail-options").json()
    assert [o["name"] for o in opts["templates"]] == ["Druckdaten anfordern"]
    assert [r["email"] for r in opts["recipients"]] == [
        "info@brandt.example.com",
        "jana@brandt.example.com",
    ]
    assert opts["my_email"] == ADMIN_EMAIL and opts["accounts"][0]["purpose"] == "general"

    jana = party["contacts"][0]["id"]
    out = api.post(
        f"/api/parties/{party['id']}/mails/render",
        json={"template_id": t["id"], "contact_id": jana},
    ).json()
    assert out["subject"] == f"Druckdaten für Brandt Logistik GmbH ({party['number']})"
    assert out["body"].startswith("Sehr geehrte Frau Brandt,")
    assert out["body"].endswith("Viele Grüße\nAdmin")
    # ohne Ansprechpartner bei einer Firma
    out = api.post(f"/api/parties/{party['id']}/mails/render", json={"template_id": t["id"]}).json()
    assert out["body"].startswith("Sehr geehrte Damen und Herren,")

    # archiviert: nicht mehr im Formular
    api.post(f"/api/mail/customer-templates/{t['id']}/archive")
    assert api.get(f"/api/parties/{party['id']}/mail-options").json()["templates"] == []


def test_anrede():
    from auvo_erp.mail.customer import salutation

    assert salutation("Herr", "Olaf", "Peters") == "Sehr geehrter Herr Peters"
    assert salutation("Divers", "Kim", "Lee") == "Guten Tag Kim Lee"
    assert salutation(None, None, "Lee") == "Guten Tag Lee"
    assert salutation(None, None, None) == "Sehr geehrte Damen und Herren"


# ---------- Rechte und Mandanten ----------


def test_rechte(api, db_url, tenant_id, party, konto):
    m = send(api, party["id"]).json()
    uid = add_user(db_url, tenant_id, "werk@example.com", password=PW, name="Werkstatt")
    assign_role(db_url, tenant_id, uid, "production")  # nur parties.read
    with TestClient(make_app(db_url), headers=CSRF) as c:
        login(c, "werk@example.com", PW)
        assert len(c.get(f"/api/parties/{party['id']}/mails").json()) == 1
        assert c.get(f"/api/parties/{party['id']}/mails/{m['id']}").status_code == 200
        assert send(c, party["id"]).status_code == 403
        assert c.get(f"/api/parties/{party['id']}/mail-options").status_code == 403
        assert c.get("/api/mail/customer-templates").status_code == 403

    uid = add_user(db_url, tenant_id, "buero@example.com", password=PW, name="Büro")
    assign_role(db_url, tenant_id, uid, "office")  # parties.* enthält parties.mail
    with TestClient(make_app(db_url), headers=CSRF) as c:
        login(c, "buero@example.com", PW)
        assert send(c, party["id"]).status_code == 201


def test_andere_mandanten(api, db_url, party, konto):
    m = send(api, party["id"], files=[("a.txt", b"geheim", "text/plain")]).json()
    other = add_tenant(db_url, "Fremd", "fremd")
    add_user(db_url, other, "chef@example.com", password=PW, admin=True)
    with TestClient(make_app(db_url), headers=CSRF) as c:
        login(c, "chef@example.com", PW)
        assert c.get(f"/api/parties/{party['id']}/mails").status_code == 404
        url = f"/api/parties/{party['id']}/mails/{m['id']}/attachments/{m['files'][0]['id']}"
        assert c.get(url).status_code == 404


# ---------- Aufbewahrung mit Anhängen ----------


def test_aufraeumen_loescht_anhaenge(api, db_url, tenant_id, party, konto):
    send(api, party["id"], files=[("a.txt", b"alt", "text/plain")])
    engine = create_engine(db_url)

    def count(table: str) -> int:
        with engine.begin() as conn:
            conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})
            return conn.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()

    with engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})
        conn.execute(
            text(
                "UPDATE mail_outbox SET status = 'sent', "
                "created_at = make_date(extract(year FROM now())::int - 7, 6, 1)"
            )
        )

    async def go() -> int:
        e = make_engine(db_url)
        try:
            return await mail_service.purge(
                make_sessionmaker(e), external_years=6, internal_months=12
            )
        finally:
            await e.dispose()

    assert count("files") == 1
    assert asyncio.run(go()) == 1
    assert count("files") == 0 and count("mail_attachments") == 0
    engine.dispose()
