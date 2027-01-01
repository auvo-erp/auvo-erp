"""Dateien am Auftrag (0.83): hochladen, ansehen, ändern, löschen, aus einer Mail übernehmen."""

import uuid
from email.message import EmailMessage

import pytest
from auvo_erp import core_api
from auvo_erp.modules import AuvoModule, ModuleContext, ModuleManifest
from auvo_erp.testing import CSRF, add_user, assign_role, login, make_app
from auvo_erp_angebote import AngeboteModul
from auvo_erp_artikel import ArtikelModul
from auvo_erp_posteingang import PosteingangModul
from auvo_erp_posteingang import service as inbox
from auvo_erp_posteingang.models import MailAccountConfig
from auvo_erp_posteingang.parse import parse_raw
from fastapi import APIRouter, Request
from fastapi.testclient import TestClient
from test_auftraege import confirmed, order, party, sql
from test_datenschutz import access, erase

from auvo_erp_auftraege import AuftraegeModul, files, public

PDF = b"%PDF-1.7 Druckdaten"
PNG = b"\x89PNG\r\n\x1a\n Foto"
ORDERS = "/api/auftraege/orders"
FILES = "/api/auftraege/files"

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


@router.delete("/order/{order_id}")
async def remove(order_id: uuid.UUID, session: core_api.Session) -> dict:
    label = await public.remove_order(session, order_id)
    await session.commit()
    return {"label": label}


class TestModul(AuvoModule):
    __test__ = False
    manifest = ModuleManifest(
        id="dateitest", name="Prüfung", version="0.1.0", depends=["posteingang", "auftraege"]
    )

    def register(self, ctx: ModuleContext) -> None:
        ctx.add_router(router)


CANDIDATES = [
    ("artikel", lambda: ArtikelModul),
    ("angebote", lambda: AngeboteModul),
    ("auftraege", lambda: AuftraegeModul),
    ("posteingang", lambda: PosteingangModul),
    ("dateitest", lambda: TestModul),
]


@pytest.fixture
def module_candidates():
    return CANDIDATES


def upload(api, o: dict, name="motiv.pdf", data=PDF, code=201, **form) -> dict:
    r = api.post(f"{ORDERS}/{o['id']}/files", files={"file": (name, data, "text/html")}, data=form)
    assert r.status_code == code, r.text
    return r.json()


def listed(api, o: dict) -> list[dict]:
    r = api.get(f"{ORDERS}/{o['id']}/files")
    assert r.status_code == 200, r.text
    return r.json()


def stored(db_url: str) -> int:
    """Dateien in der Ablage ohne PDFs der Belege und ohne Mailanhänge."""
    query = "SELECT count(*) FROM files WHERE filename LIKE 'motiv%' AND purpose = 'document'"
    return sql(db_url, query)[0][0]


def test_hochladen_ansehen_aendern_loeschen(api, db_url):
    o = order(api, party(api))  # geht schon im Entwurf
    f = upload(api, o, kind="print")
    # Art aus dem Inhalt, nicht aus der Angabe des Browsers
    assert (f["kind"], f["content_type"], f["size"]) == ("print", "application/pdf", len(PDF))
    photo = upload(api, o, "foto.png", PNG)
    assert (photo["kind"], photo["content_type"]) == ("other", "image/png")
    page = upload(api, o, "seite.html", b"<script>alert(1)</script>")
    assert page["content_type"] == "application/octet-stream"
    assert {x["filename"] for x in listed(api, o)} == {"motiv.pdf", "foto.png", "seite.html"}

    r = api.get(f"{FILES}/{f['id']}/content")
    assert r.content == PDF
    assert r.headers["content-type"] == "application/octet-stream"
    assert r.headers["content-disposition"].startswith("attachment")
    assert r.headers["x-content-type-options"] == "nosniff"

    r = api.patch(f"{FILES}/{f['id']}", json={"kind": "approval", "note": " Freigabe per Mail "})
    assert r.status_code == 200, r.text
    assert (r.json()["kind"], r.json()["note"]) == ("approval", "Freigabe per Mail")
    assert api.patch(f"{FILES}/{f['id']}", json={"note": ""}).json()["note"] is None
    assert api.patch(f"{FILES}/{f['id']}", json={"kind": "x"}).status_code == 422
    assert api.patch(f"{FILES}/{f['id']}", json={"kind": None}).status_code == 422

    assert api.delete(f"{FILES}/{f['id']}").status_code == 204
    assert stored(db_url) == 0
    assert api.get(f"{FILES}/{f['id']}/content").status_code == 404


def test_grenzen(api, monkeypatch):
    p = party(api)
    o = order(api, p)
    upload(api, o)
    r = upload(api, o, "kopie.pdf", code=409)
    assert "motiv.pdf" in r["detail"]
    upload(api, order(api, p))  # an einem anderen Auftrag geht dieselbe Datei
    upload(api, o, data=b"", code=422)
    upload(api, {"id": uuid.uuid4()}, code=404)
    upload(api, o, data=b"neu", kind="unbekannt", code=422)
    monkeypatch.setattr(files, "MAX_MB", 1)
    upload(api, o, data=b"x" * (1024 * 1024 + 1), code=422)
    upload(api, o, data=b"x" * 1024 * 1024)
    monkeypatch.setattr(files, "MAX_FILES", 2)
    upload(api, o, data=b"noch eine", code=422)


def test_erledigter_auftrag_und_ordner(api):
    o = confirmed(api, party(api))
    assert api.post(f"{ORDERS}/{o['id']}/status", json={"status": "done"}).status_code == 200
    upload(api, o, "foto.png", PNG, kind="photo")
    path = r"\\nas\Druck\Brandt"
    r = api.patch(f"{ORDERS}/{o['id']}", json={"folder": path})
    assert r.status_code == 200, r.text
    assert r.json()["folder"] == path
    assert api.patch(f"{ORDERS}/{o['id']}", json={"subject": "x"}).status_code == 409


def test_loeschen_mit_dem_auftrag(api, db_url):
    p = party(api)
    draft, fixed = order(api, p), confirmed(api, p)
    upload(api, draft)
    upload(api, fixed)
    assert stored(db_url) == 2
    assert api.delete(f"{ORDERS}/{draft['id']}").status_code == 204
    assert stored(db_url) == 1
    assert api.delete(f"/api/dateitest/order/{fixed['id']}").status_code == 200
    assert stored(db_url) == 0


def test_auskunft_und_loeschung(api, db_url):
    p = party(api)
    o = order(api, p)
    upload(api, o)
    api.patch(f"{ORDERS}/{o['id']}", json={"folder": "Druck/Brandt"})
    [item] = access(api, p, "Aufträge")
    assert "motiv.pdf" in str(item) and "Druck/Brandt" in str(item)
    assert erase(api, p)["kind"] == "deleted"
    assert stored(db_url) == 0


def test_rechte(api, db_url, tenant_id):
    o = order(api, party(api))
    f = upload(api, o)
    user = add_user(db_url, tenant_id, "leser@example.com")
    assign_role(db_url, tenant_id, user, "readonly")
    with TestClient(make_app(db_url, CANDIDATES), headers=CSRF) as other:
        login(other, "leser@example.com")
        assert len(listed(other, o)) == 1
        assert other.get(f"{FILES}/{f['id']}/content").status_code == 200
        upload(other, o, data=b"neu", code=403)
        assert other.patch(f"{FILES}/{f['id']}", json={"note": "x"}).status_code == 403
        assert other.delete(f"{FILES}/{f['id']}").status_code == 403
        body = {"attachment_id": str(uuid.uuid4()), "order_id": o["id"]}
        assert other.post(f"/api/auftraege/inbox/{uuid.uuid4()}", json=body).status_code == 403


# ---------- Aus dem Posteingang ----------


def receive(api, sender="info@brandt.example.com") -> str:
    msg = EmailMessage()
    msg["From"] = f"Brandt <{sender}>"
    msg["To"] = "chef@example.com"
    msg["Subject"] = "Druckdaten"
    msg["Date"] = "Tue, 03 Nov 2026 10:00:00 +0100"
    msg["Message-ID"] = f"<{uuid.uuid4()}@example.com>"
    msg.set_content("Anbei.")
    msg.add_attachment(PDF, maintype="application", subtype="pdf", filename="motiv.pdf")
    msg.add_attachment(
        PNG, maintype="image", subtype="png", filename="logo.png", cid="<l>", disposition="inline"
    )
    r = api.post("/api/dateitest/mail", content=msg.as_bytes())
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_mailanhang_uebernehmen(api, db_url):
    p = party(api)
    o = confirmed(api, p)
    url = f"/api/auftraege/inbox/{receive(api)}"
    data = api.get(url).json()
    [f] = data["files"]  # ohne das Bild im Text
    assert (f["filename"], f["order_ids"]) == ("motiv.pdf", [])
    assert [x["number"] for x in data["orders"]] == [o["number"]]

    body = {"attachment_id": f["attachment_id"], "order_id": o["id"]}
    r = api.post(url, json=body)
    assert r.status_code == 200, r.text
    assert r.json()["files"][0]["order_ids"] == [o["id"]]
    [taken] = listed(api, o)
    assert (taken["filename"], taken["kind"]) == ("motiv.pdf", "print")
    assert api.get(f"{FILES}/{taken['id']}/content").content == PDF
    assert api.post(url, json=body).status_code == 409  # nicht doppelt
    # die Kopie am Auftrag löschen lässt den Anhang der Mail unberührt
    assert api.delete(f"{FILES}/{taken['id']}").status_code == 204
    assert api.post(url, json=body).status_code == 200

    other = party(api, {"kind": "company", "company_name": "Andere GmbH"})
    foreign = order(api, other)
    assert api.post(url, json=body | {"order_id": foreign["id"]}).status_code == 409
    assert api.post(url, json=body | {"attachment_id": str(uuid.uuid4())}).status_code == 404


def test_mail_ohne_kunde_oder_fremdes_postfach(api, db_url, tenant_id):
    unknown = receive(api, "fremd@example.com")
    assert api.get(f"/api/auftraege/inbox/{unknown}").json() == {"files": [], "orders": []}
    user = add_user(db_url, tenant_id, "zwei@example.com")
    assign_role(db_url, tenant_id, user, "admin")
    with TestClient(make_app(db_url, CANDIDATES), headers=CSRF) as other:
        login(other, "zwei@example.com")
        r = other.get(f"/api/auftraege/inbox/{unknown}")
        assert (r.status_code, r.json()["detail"]) == (404, "Mail nicht gefunden")
