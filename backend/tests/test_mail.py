"""Mail: Konten, Versand über echten SMTP-Testserver (TLS), Worker, Vorlagen, Passwort vergessen."""

import asyncio
import datetime as dt
import email
import ipaddress
import re
import socket
import ssl
from email import policy

import pytest
from aiosmtpd.controller import Controller
from aiosmtpd.smtp import AuthResult, LoginPassword
from conftest import (
    ADMIN_EMAIL,
    ADMIN_PASSWORD,
    CSRF,
    add_tenant,
    add_user,
    login,
    make_app,
    settings_for,
)
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from auvo_erp.db import make_engine, make_sessionmaker
from auvo_erp.mail import service as mail_service

SMTP_USER = "erp@example.com"
SMTP_PASSWORD = "smtp-geheim-123"
PW = "Ein-Testpasswort-fuer-Mails"


# ---------- SMTP-Testserver ----------


@pytest.fixture(scope="session")
def cert(tmp_path_factory):
    """Selbst signiertes Zertifikat für 127.0.0.1."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    now = dt.datetime.now(dt.UTC)
    c = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
            ),
            critical=False,
        )
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    d = tmp_path_factory.mktemp("cert")
    (d / "cert.pem").write_bytes(c.public_bytes(serialization.Encoding.PEM))
    (d / "key.pem").write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return d / "cert.pem", d / "key.pem"


@pytest.fixture(autouse=True)
def trust_test_cert(cert, monkeypatch):
    """Der Client vertraut nur dem Testzertifikat (Prüfung bleibt eingeschaltet)."""
    cafile = str(cert[0])
    monkeypatch.setattr(
        mail_service, "tls_context", lambda: ssl.create_default_context(cafile=cafile)
    )


class Inbox:
    def __init__(self) -> None:
        self.messages: list[email.message.EmailMessage] = []
        self.envelopes: list = []
        self.reject_rcpt: str | None = None

    async def handle_RCPT(self, server, session, envelope, address, rcpt_options):
        if self.reject_rcpt and address == self.reject_rcpt:
            return "550 5.1.1 Mailbox unbekannt"
        envelope.rcpt_tos.append(address)
        return "250 OK"

    async def handle_DATA(self, server, session, envelope):
        self.envelopes.append(envelope)
        self.messages.append(email.message_from_bytes(envelope.content, policy=policy.default))
        return "250 Message accepted"


def _authenticator(server, session, envelope, mechanism, auth_data):
    ok = (
        isinstance(auth_data, LoginPassword)
        and auth_data.login.decode() == SMTP_USER
        and auth_data.password.decode() == SMTP_PASSWORD
    )
    # handled=False: aiosmtpd antwortet bei Fehlschlag selbst mit 535
    return AuthResult(success=ok, handled=False)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _server_ctx(cert) -> ssl.SSLContext:
    ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    ctx.load_cert_chain(str(cert[0]), str(cert[1]))
    return ctx


@pytest.fixture
def smtp(cert):
    """SMTP-Server mit STARTTLS-Pflicht und Anmeldung."""
    inbox = Inbox()
    port = _free_port()
    controller = Controller(
        inbox,
        hostname="127.0.0.1",
        port=port,
        tls_context=_server_ctx(cert),
        require_starttls=True,
        authenticator=_authenticator,
        auth_require_tls=True,
    )
    controller.start()
    inbox.port = port  # type: ignore[attr-defined]
    yield inbox
    controller.stop()


def account_payload(port: int, purpose: str = "system", **over) -> dict:
    return {
        "purpose": purpose,
        "host": "127.0.0.1",
        "port": port,
        "security": "starttls",
        "username": SMTP_USER,
        "password": SMTP_PASSWORD,
        "from_name": "AuVo Test",
        "from_address": "noreply@example.com",
        "signature": "Muster GmbH\nTeststraße 1",
    } | over


def run_worker(db_url: str, **over) -> int:
    async def go() -> int:
        engine = make_engine(db_url)
        try:
            return await mail_service.process_once(
                make_sessionmaker(engine), settings_for(db_url, **over)
            )
        finally:
            await engine.dispose()

    return asyncio.run(go())


def outbox(api) -> list[dict]:
    return api.get("/api/mail/outbox").json()["items"]


def link_in(msg) -> str:
    body = msg.get_body(preferencelist=("plain",)).get_content()
    return re.search(r"http://\S+/aktivieren#(\S+)", body).group(1)


# ---------- Konten ----------


def test_konto_anlegen_passwort_verschluesselt(api, db_url, tenant_id, smtp):
    r = api.post("/api/mail/accounts", json=account_payload(smtp.port))
    assert r.status_code == 201, r.text
    acc = r.json()
    assert acc["has_password"] is True and "password" not in acc
    engine = create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})
        stored = conn.execute(text("SELECT password_encrypted FROM mail_accounts")).scalar_one()
    engine.dispose()
    assert SMTP_PASSWORD not in stored

    assert api.post("/api/mail/accounts", json=account_payload(smtp.port)).status_code == 409
    r = api.post("/api/mail/accounts", json=account_payload(smtp.port, purpose="quatsch"))
    assert r.status_code == 422
    r = api.post("/api/mail/accounts", json=account_payload(smtp.port, security="none"))
    assert r.status_code == 422

    r = api.patch(f"/api/mail/accounts/{acc['id']}", json={"password": ""})
    assert r.json()["has_password"] is False
    log = api.get("/api/audit", params={"entity_type": "mail_account"}).json()["items"]
    assert [e["action"] for e in log] == ["mail.account_updated", "mail.account_created"]


def test_testmail(api, smtp):
    acc = api.post("/api/mail/accounts", json=account_payload(smtp.port)).json()
    r = api.post(f"/api/mail/accounts/{acc['id']}/test", json={"to": "ich@example.com"})
    assert r.status_code == 204, r.text
    msg = smtp.messages[0]
    assert msg["Subject"] == "Testmail von AuVo ERP"
    assert msg["From"] == "AuVo Test <noreply@example.com>"
    plain = msg.get_body(preferencelist=("plain",)).get_content().replace("\r\n", "\n")
    assert "-- \nMuster GmbH" in plain
    html = msg.get_body(preferencelist=("html",)).get_content()
    assert "<img" not in html  # keine externen Bilder, kein Tracking

    api.patch(f"/api/mail/accounts/{acc['id']}", json={"password": "falsch"})
    r = api.post(f"/api/mail/accounts/{acc['id']}/test", json={"to": "ich@example.com"})
    assert r.status_code == 502 and "Anmeldung am Mailserver abgelehnt" in r.json()["detail"]


def test_ssl_direkt(api, cert):
    inbox = Inbox()
    port = _free_port()
    controller = Controller(
        inbox,
        hostname="127.0.0.1",
        port=port,
        ssl_context=_server_ctx(cert),
        authenticator=_authenticator,
        auth_require_tls=False,
    )
    controller.start()
    try:
        acc = api.post("/api/mail/accounts", json=account_payload(port, security="ssl")).json()
        r = api.post(f"/api/mail/accounts/{acc['id']}/test", json={"to": "ich@example.com"})
        assert r.status_code == 204, r.text
        assert len(inbox.messages) == 1
    finally:
        controller.stop()


def test_ohne_tls_kein_versand(api):
    """Server ohne STARTTLS: Versand scheitert statt unverschlüsselt zu senden."""
    inbox = Inbox()
    port = _free_port()
    controller = Controller(inbox, hostname="127.0.0.1", port=port)
    controller.start()
    try:
        acc = api.post("/api/mail/accounts", json=account_payload(port)).json()
        r = api.post(f"/api/mail/accounts/{acc['id']}/test", json={"to": "ich@example.com"})
        assert r.status_code == 502
        assert inbox.messages == []
    finally:
        controller.stop()


# ---------- Einladung und Worker ----------


def test_einladung_per_mail(api, db_url, smtp):
    api.post("/api/mail/accounts", json=account_payload(smtp.port))
    r = api.post("/api/users", json={"email": "neu@example.com", "display_name": "Neu"})
    assert r.json()["mail_queued"] is True
    mails = outbox(api)
    assert len(mails) == 1 and mails[0]["status"] == "queued" and mails[0]["kind"] == "internal"

    assert run_worker(db_url) == 1
    assert outbox(api)[0]["status"] == "sent"
    msg = smtp.messages[0]
    assert msg["To"] == "neu@example.com"
    assert msg["Subject"] == "Einladung zu AuVo ERP – Test-Mandant"
    token = link_in(msg)
    info = api.post("/api/auth/activation/info", json={"token": token}).json()
    assert info["purpose"] == "activation" and info["email"] == "neu@example.com"


def test_einladung_ohne_konto(api):
    r = api.post("/api/users", json={"email": "neu@example.com", "display_name": "Neu"})
    assert r.json()["mail_queued"] is False and r.json()["link"]["path"].startswith("/aktivieren#")
    uid = r.json()["user"]["id"]
    r = api.post(f"/api/users/{uid}/link", json={"send_mail": True})
    assert r.status_code == 422 and "Kein E-Mail-Konto" in r.json()["detail"]


def test_allgemeines_konto_als_rueckfall(api, db_url, smtp):
    api.post(
        "/api/mail/accounts",
        json=account_payload(smtp.port, purpose="general", from_address="info@example.com"),
    )
    api.post("/api/users", json={"email": "neu@example.com", "display_name": "Neu"})
    run_worker(db_url)
    assert smtp.envelopes[0].mail_from == "info@example.com"


def test_wiederholung_und_fehlgeschlagen(api, db_url, smtp):
    acc = api.post("/api/mail/accounts", json=account_payload(smtp.port)).json()
    url = f"/api/mail/accounts/{acc['id']}"
    dead = {"port": _free_port(), "password": SMTP_PASSWORD}  # nichts lauscht
    assert api.patch(url, json=dead).status_code == 200
    api.post("/api/users", json={"email": "neu@example.com", "display_name": "Neu"})
    run_worker(db_url)
    m = outbox(api)[0]
    assert m["status"] == "queued" and m["attempts"] == 1
    assert "nicht erreichbar" in m["last_error"] or "fehlgeschlagen" in m["last_error"]
    assert run_worker(db_url) == 0  # wartet auf den nächsten Versuch

    # wieder erreichbar, abgelaufene Wartezeit vorspulen
    back = {"port": smtp.port, "password": SMTP_PASSWORD}
    assert api.patch(url, json=back).status_code == 200
    engine = create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(
            text("SELECT set_config('app.tenant_id', (SELECT id::text FROM tenants), true)")
        )
        conn.execute(text("UPDATE mail_outbox SET send_after = now()"))
    engine.dispose()
    assert run_worker(db_url) == 1
    assert outbox(api)[0]["status"] == "sent"


def test_empfaenger_abgelehnt_sofort_fehlgeschlagen(api, db_url, smtp):
    api.post("/api/mail/accounts", json=account_payload(smtp.port))
    smtp.reject_rcpt = "gibtsnicht@example.com"
    api.post("/api/users", json={"email": "gibtsnicht@example.com", "display_name": "X"})
    run_worker(db_url)
    m = outbox(api)[0]
    assert m["status"] == "failed" and "abgelehnt" in m["last_error"]

    smtp.reject_rcpt = None
    r = api.post(f"/api/mail/outbox/{m['id']}/retry")
    assert r.status_code == 200 and r.json()["status"] == "queued"
    run_worker(db_url)
    assert outbox(api)[0]["status"] == "sent"
    assert api.post(f"/api/mail/outbox/{m['id']}/cancel").status_code == 409


def test_postausgang_anderer_mandanten_unsichtbar(api, db_url, smtp):
    api.post("/api/mail/accounts", json=account_payload(smtp.port))
    api.post("/api/users", json={"email": "neu@example.com", "display_name": "Neu"})
    other = add_tenant(db_url, "Fremd", "fremd")
    add_user(db_url, other, "chef@example.com", admin=True)
    with TestClient(make_app(db_url), headers=CSRF) as c:
        login(c, "chef@example.com")
        assert c.get("/api/mail/outbox").json()["total"] == 0
        assert c.get("/api/mail/accounts").json() == []


# ---------- Passwort vergessen ----------


def test_passwort_vergessen(api, anon, db_url, smtp):
    api.post("/api/mail/accounts", json=account_payload(smtp.port))
    unknown = anon.post("/api/auth/password-forgot", json={"email": "wer@example.com"})
    known = anon.post("/api/auth/password-forgot", json={"email": ADMIN_EMAIL.upper()})
    assert unknown.status_code == known.status_code == 202
    assert unknown.json() == known.json()  # verrät nicht, ob es das Konto gibt

    run_worker(db_url)
    assert len(smtp.messages) == 1
    msg = smtp.messages[0]
    assert msg["Subject"] == "Neues Passwort für AuVo ERP"
    token = link_in(msg)
    info = anon.post("/api/auth/activation/info", json={"token": token}).json()
    assert info["purpose"] == "password_reset"

    # zweite Anfrage innerhalb von 5 Minuten: keine weitere Mail
    anon.post("/api/auth/password-forgot", json={"email": ADMIN_EMAIL})
    run_worker(db_url)
    assert len(smtp.messages) == 1
    log = api.get("/api/audit", params={"q": "angefordert"}).json()["items"]
    assert len(log) == 1


def test_passwort_vergessen_drossel(anon):
    for _ in range(5):
        assert (
            anon.post("/api/auth/password-forgot", json={"email": "x@example.com"}).status_code
            == 202
        )
    r = anon.post("/api/auth/password-forgot", json={"email": "x@example.com"})
    assert r.status_code == 429


def test_passwort_vergessen_ohne_konto(api, anon):
    r = anon.post("/api/auth/password-forgot", json={"email": ADMIN_EMAIL})
    assert r.status_code == 202
    e = api.get("/api/audit", params={"q": "angefordert"}).json()["items"][0]
    assert "kein Mailkonto" in e["summary"]


# ---------- Sicherheitshinweise ----------


def test_hinweis_bei_passwortaenderung(api, db_url, tenant_id, smtp):
    api.post("/api/mail/accounts", json=account_payload(smtp.port))
    add_user(db_url, tenant_id, "user@example.com", password=PW, name="User")
    with TestClient(make_app(db_url), headers=CSRF) as c:
        login(c, "user@example.com", PW)
        r = c.post(
            "/api/auth/password",
            json={"current_password": PW, "new_password": "Ein-anderes-Passwort-99"},
        )
        assert r.status_code == 204
    run_worker(db_url)
    msg = smtp.messages[0]
    assert msg["To"] == "user@example.com" and msg["Subject"] == "AuVo ERP: Passwort geändert"


def test_hinweis_bei_passwort_per_link(api, db_url, tenant_id, smtp):
    api.post("/api/mail/accounts", json=account_payload(smtp.port))
    uid = add_user(db_url, tenant_id, "user@example.com", password=PW, name="User")
    token = api.post(f"/api/users/{uid}/link").json()["path"].split("#")[1]
    with TestClient(make_app(db_url), headers=CSRF) as c:
        r = c.post(
            "/api/auth/activation", json={"token": token, "password": "Ein-anderes-Passwort-99"}
        )
        assert r.status_code == 200, r.text
    run_worker(db_url)
    assert [m["To"] for m in smtp.messages] == ["user@example.com"]
    assert "Neues Passwort" in smtp.messages[0]["Subject"]


def test_hinweis_an_bisherige_adresse(api, db_url, tenant_id, smtp):
    api.post("/api/mail/accounts", json=account_payload(smtp.port))
    uid = add_user(db_url, tenant_id, "alt@example.com", password=PW, name="User")
    assert api.patch(f"/api/users/{uid}", json={"email": "neu@example.com"}).status_code == 200
    run_worker(db_url)
    assert [m["To"] for m in smtp.messages] == ["alt@example.com"]


def test_warnung_bei_durchprobierten_codes(api, db_url, admin_id, smtp):
    api.post("/api/mail/accounts", json=account_payload(smtp.port))
    with TestClient(make_app(db_url), headers=CSRF) as c:
        c.post("/api/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD})
        for _ in range(5):
            c.post("/api/auth/mfa/verify", json={"code": "abc123"})
    run_worker(db_url)
    assert len(smtp.messages) == 1 and "falsche Codes" in smtp.messages[0]["Subject"]


def test_neuer_server_verlangt_passwort(api, smtp):
    """Das gespeicherte Passwort geht nie an einen Server, für den es nicht eingegeben wurde."""
    acc = api.post("/api/mail/accounts", json=account_payload(smtp.port)).json()
    url = f"/api/mail/accounts/{acc['id']}"
    for change in ({"host": "boese.example.net"}, {"port": 2525}):
        r = api.patch(url, json=change)
        assert r.status_code == 422 and "password" in r.text, change
    assert api.get(url).json()["host"] == acc["host"]
    same = {"host": acc["host"], "port": acc["port"], "from_name": "Anders"}
    assert api.patch(url, json=same).status_code == 200
    r = api.patch(url, json={"host": "neu.example.com", "password": "neu"})
    assert r.status_code == 200 and r.json()["host"] == "neu.example.com"


# ---------- Vorlagen ----------


def test_vorlage_anpassen(api, db_url, smtp):
    api.post("/api/mail/accounts", json=account_payload(smtp.port))
    t = api.get("/api/mail/templates/user_invite").json()
    assert t["customized"] is False and "link" in t["variables"]

    r = api.put(
        "/api/mail/templates/user_invite",
        json={"subject": "Hallo {{ unbekannt }}", "body": "x"},
    )
    assert r.status_code == 422 and r.json()["detail"][0]["loc"] == ["body", "subject"]
    r = api.put(
        "/api/mail/templates/user_invite",
        json={
            "subject": "Willkommen bei {{ tenant_name }}",
            "body": "Hi {{ user_name }}: {{ link }}",
        },
    )
    assert r.status_code == 200 and r.json()["customized"] is True

    preview = api.post(
        "/api/mail/templates/user_invite/preview",
        json={"subject": "Willkommen", "body": "Hi {{ user_name }}"},
    ).json()
    assert preview["body"].startswith("Hi Max Muster") and "Muster GmbH" in preview["body"]

    api.post("/api/users", json={"email": "neu@example.com", "display_name": "Neu"})
    run_worker(db_url)
    assert smtp.messages[0]["Subject"] == "Willkommen bei Test-Mandant"

    r = api.delete("/api/mail/templates/user_invite")
    assert r.json()["customized"] is False

    # Sandbox: kein Zugriff auf Python-Interna
    r = api.put(
        "/api/mail/templates/user_invite",
        json={"subject": "x", "body": "{{ ''.__class__.__mro__ }}"},
    )
    assert r.status_code == 422


# ---------- Aufbewahrung ----------


def test_fristen(api, db_url, tenant_id, smtp):
    """Intern 12 Monate ab Erstellung; extern 6 Jahre ab Ende des Kalenderjahres."""
    berlin = mail_service.TZ_BERLIN
    year = dt.datetime.now(berlin).year
    now = dt.datetime.now(dt.UTC)
    rows = (
        ("internal", "alt", now - dt.timedelta(days=400)),
        ("internal", "neu", now - dt.timedelta(days=300)),
        # Ende 2019 + 6 Jahre = Ende 2025 (bei year=2026) → löschen
        ("external", "alt", dt.datetime(year - 7, 12, 31, 23, 0, tzinfo=berlin)),
        # Anfang 2020 → aufbewahren bis Ende 2026, obwohl älter als 6 Jahre
        ("external", "neu", dt.datetime(year - 6, 1, 1, 0, 30, tzinfo=berlin)),
    )
    engine = create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})
        for kind, subject, created in rows:
            conn.execute(
                text(
                    "INSERT INTO mail_outbox (id, purpose, kind, status, to_addrs, subject, "
                    "body_text, created_at) VALUES (gen_random_uuid(), 'system', :k, 'sent', "
                    "ARRAY['a@example.com'], :s, 'x', :c)"
                ),
                {"k": kind, "s": subject, "c": created},
            )
        # Wartende Mails werden nie gelöscht
        conn.execute(
            text(
                "INSERT INTO mail_outbox (id, purpose, kind, status, to_addrs, subject, body_text, "
                "created_at) VALUES (gen_random_uuid(), 'system', 'internal', 'queued', "
                "ARRAY['a@example.com'], 'Wartet', 'x', now() - interval '900 days')"
            )
        )
    engine.dispose()

    async def go() -> int:
        e = make_engine(db_url)
        try:
            return await mail_service.purge(
                make_sessionmaker(e), external_years=6, internal_months=12
            )
        finally:
            await e.dispose()

    assert asyncio.run(go()) == 2
    left = sorted((m["kind"], m["subject"]) for m in outbox(api))
    assert left == [("external", "neu"), ("internal", "Wartet"), ("internal", "neu")]
