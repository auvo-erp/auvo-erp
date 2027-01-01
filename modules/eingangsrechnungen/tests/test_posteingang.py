"""Rechnung aus einer Mail im persönlichen Posteingang übernehmen (0.77)."""

import uuid

import pytest
from auvo_erp import core_api
from auvo_erp.modules import AuvoModule, ModuleContext, ModuleManifest
from auvo_erp.testing import CSRF, add_user, assign_role, login, make_app
from auvo_erp_posteingang import PosteingangModul
from auvo_erp_posteingang import service as inbox
from auvo_erp_posteingang.clients import MailboxError
from auvo_erp_posteingang.models import MailAccountConfig
from auvo_erp_posteingang.parse import parse_raw
from fastapi import APIRouter, Request
from fastapi.testclient import TestClient
from import_samples import cii_xml, make_pdf
from test_import import mail, one, sql

from auvo_erp_eingangsrechnungen import EingangsrechnungenModul

ER = "/api/eingangsrechnungen/invoices"
XML = ("rechnung.xml", cii_xml(), "application/xml")

router = APIRouter()


@router.post("/mail")
async def add_mail(request: Request, session: core_api.Session, auth: core_api.Auth) -> dict:
    """Mail ins Postfach des Benutzers legen, wie es der Abgleich tut."""
    settings = request.app.state.settings
    account = await inbox.get_account(session, auth.user_id)
    if account is None:
        account = MailAccountConfig(
            user_id=auth.user_id,
            email_address="chef@example.com",
            username="chef",
            protocol="imap",
            host="mail.example.com",
            password_encrypted=core_api.encrypt_text(settings, "posteingang-password", "x"),
        )
        session.add(account)
        await session.flush()
    parsed = parse_raw(await request.body())
    msg, _ = await inbox._upsert_message(session, settings, account, None, parsed, "s1")
    await session.commit()
    return {"id": str(msg.id)}


class MailModul(AuvoModule):
    manifest = ModuleManifest(id="mailtest", name="Mails", version="0.1.0", depends=["posteingang"])

    def register(self, ctx: ModuleContext) -> None:
        ctx.add_router(router)


CANDIDATES = [
    ("eingangsrechnungen", lambda: EingangsrechnungenModul),
    ("posteingang", lambda: PosteingangModul),
    ("mailtest", lambda: MailModul),
]


@pytest.fixture
def module_candidates():
    return CANDIDATES


def receive(api, *files, subject="Rechnung", sender=None) -> str:
    raw = mail(subject, *files)
    if sender:
        raw = raw.replace(b"From: Papierwerk <rechnung@papierwerk.example.com>", sender)
    r = api.post("/api/mailtest/mail", content=raw)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def url(message_id: str) -> str:
    return f"/api/eingangsrechnungen/import/inbox/{message_id}"


def files(api, message_id: str) -> list[dict]:
    r = api.get(url(message_id))
    assert r.status_code == 200, r.text
    return r.json()


def take(api, message_id: str, item: dict, code: int = 200):
    r = api.post(url(message_id), json={"attachment_id": item["attachment_id"]})
    assert r.status_code == code, r.text
    return r.json()


def test_xrechnung_mit_pdf_wird_ein_entwurf(api, db_url):
    supplier = api.post(
        "/api/parties",
        json={
            "kind": "company",
            "company_name": "Papierwerk Muster GmbH",
            "vat_id": "DE123456789",
            "is_supplier": True,
        },
    ).json()
    pdf = ("ansicht.pdf", make_pdf(["Ansicht"]), "application/pdf")
    mid = receive(api, pdf, XML, ("bild.png", b"\x89PNG", "image/png"))
    [item] = files(api, mid)
    assert (item["filename"], item["also"]) == ("rechnung.xml", ["ansicht.pdf"])
    assert item["entry"] is None

    [done] = take(api, mid, item)
    imp = done["entry"]
    assert (imp["status"], imp["invoice_state"], imp["source"]) == ("imported", "draft", "inbox")
    assert imp["mail_path"] == f"/posteingang/{mid}" and imp["mail_subject"] == "Rechnung"
    inv = api.get(f"{ER}/{imp['invoice_id']}").json()
    assert inv["party_id"] == supplier["id"] and "Aus Mail von Papierwerk" in inv["notes"]
    assert [f["filename"] for f in inv["files"]] == ["rechnung.xml", "ansicht.pdf"]
    # eigener Zeitpunkt je Datei, sonst ist die Reihenfolge Zufall
    assert sql(db_url, "SELECT count(DISTINCT created_at) FROM ei_files") == [(2,)]
    # gelesen und beim Lieferanten abgelegt
    msg = api.get(f"/api/posteingang/messages/{mid}").json()
    assert msg["seen"] and msg["party_id"] == supplier["id"]
    take(api, mid, item, 409)  # nicht doppelt
    # Entwurf gelöscht: lässt sich neu übernehmen
    assert api.delete(f"{ER}/{imp['invoice_id']}").status_code == 204
    assert files(api, mid)[0]["entry"]["invoice_state"] == "deleted"
    assert take(api, mid, item)[0]["entry"]["invoice_state"] == "draft"


def test_jedes_pdf_einzeln_und_nicht_erkannt(api):
    mid = receive(
        api,
        ("a.pdf", make_pdf(["Hallo"]), "application/pdf"),
        ("b.pdf", make_pdf(["Welt"]), "application/octet-stream"),
    )
    a, b = files(api, mid)
    got = take(api, mid, b)
    assert got[0]["entry"] is None
    assert got[1]["entry"]["status"] == "unrecognized" and got[1]["entry"]["can_accept"]
    assert api.post(url(mid), json={"attachment_id": str(uuid.uuid4())}).status_code == 404


def test_schon_an_anderer_stelle_da(api):
    one(api, "hochgeladen.xml", cii_xml())
    mid = receive(api, XML)
    [item] = files(api, mid)
    assert item["entry"]["source"] == "upload" and item["entry"]["mail_path"] is None
    # nach dem Entfernen aus der Liste erkennt die Prüfsumme den Beleg selbst
    imp = item["entry"]
    api.delete(f"/api/eingangsrechnungen/import/imports/{imp['id']}")
    [item] = files(api, mid)
    assert item["entry"] is None and item["invoice_id"] == imp["invoice_id"]


def test_eigene_und_belanglose_mails(api):
    own = receive(api, XML, subject="Raus", sender=b"From: chef@example.com")
    assert files(api, own) == []
    other = ("signatur.xml", b"<?xml version='1.0'?><a/>", "application/xml")
    assert files(api, receive(api, other, subject="Signatur")) == []


def test_mailserver_nicht_erreichbar(api, monkeypatch):
    async def broken(*_a, **_k):
        raise MailboxError("weg")

    monkeypatch.setattr(inbox, "set_flags", broken)
    mid = receive(api, XML)
    assert take(api, mid, files(api, mid)[0])[0]["entry"]["status"] == "imported"


def test_rechte_und_fremde_mail(api, db_url, tenant_id):
    mid = receive(api, XML)
    [item] = files(api, mid)
    grants = {
        "voll": "'eingangsrechnungen.*','posteingang.*','eingangsrechnungen.write',"
        "'eingangsrechnungen.import.read','eingangsrechnungen.import.write','posteingang.read'",
        "ohne": "'posteingang.read'",
    }
    for key, perms in grants.items():
        user = add_user(db_url, tenant_id, f"{key}@example.com", name=key)
        sql(
            db_url,
            "WITH r AS (INSERT INTO roles (id, key, name, description, is_system) VALUES "
            f"(gen_random_uuid(), '{key}', '{key}', '', false) RETURNING id) INSERT INTO "
            "role_permissions (role_id, permission) SELECT r.id, p FROM r, "
            f"unnest(ARRAY[{perms}]) p",
        )
        assign_role(db_url, tenant_id, user, key)
    for key, code in (("voll", 404), ("ohne", 403)):
        with TestClient(make_app(db_url, CANDIDATES), headers=CSRF) as c:
            login(c, f"{key}@example.com")
            assert c.get(url(mid)).status_code == code
            r = c.post(url(mid), json={"attachment_id": item["attachment_id"]})
            assert r.status_code == code


def test_ohne_modul_posteingang(db_url, api):
    mid = receive(api, XML)
    sql(db_url, "DELETE FROM tenant_modules WHERE module_id IN ('mailtest', 'posteingang')")
    assert api.get(url(mid)).status_code == 404
