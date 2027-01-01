"""Freigabe (0.85): senden, im Portal antworten, Fassungen, Schutz der Dateien."""

import re

import pytest
from auvo_erp.portal import create_app
from auvo_erp.testing import (
    ADMIN_EMAIL,
    CSRF,
    activate_modules,
    add_user,
    assign_role,
    login,
    make_app,
    settings_for,
)
from auvo_erp_angebote import AngeboteModul
from auvo_erp_artikel import ArtikelModul
from auvo_erp_portal import PortalModul
from fastapi.testclient import TestClient
from test_auftraege import confirmed, mail_account, order, party, sql
from test_dateien import FILES, ORDERS, PDF, PNG, listed, upload
from test_datenschutz import access, erase

from auvo_erp_auftraege import AuftraegeModul

CANDIDATES = [
    ("artikel", lambda: ArtikelModul),
    ("angebote", lambda: AngeboteModul),
    ("portal", lambda: PortalModul),
    ("auftraege", lambda: AuftraegeModul),
]
URL = "https://kunden.example.com"
APPROVALS = "/api/auftraege/approvals"
MAIL = {
    "to": ["kunde@example.com"],
    "bcc_me": False,
    "subject": "Bitte freigeben",
    "body": "Guten Tag,\n\nbitte prüfen:\n{link}\n\nGrüße",
}


@pytest.fixture
def api(db_url, admin_id):
    with TestClient(make_app(db_url, CANDIDATES, portal_url=URL), headers=CSRF) as client:
        login(client)
        yield client


@pytest.fixture
def portal(db_url):
    settings = settings_for(db_url, portal_url=URL, public_url="https://erp.example.com")
    with TestClient(create_app(settings, CANDIDATES), headers=CSRF) as client:
        yield client


def request(api, o: dict, files: list[dict], code=201, **values) -> dict:
    data = {"file_ids": [f["id"] for f in files]} | ({"mail": MAIL} | values)
    r = api.post(f"{ORDERS}/{o['id']}/approvals", json=data)
    assert r.status_code == code, r.text
    return r.json()


def mails(db_url: str) -> list:
    return sql(
        db_url, "SELECT to_addrs, subject, body_text, kind FROM mail_outbox ORDER BY created_at"
    )


def last_token(db_url: str) -> str:
    body = next(m.body_text for m in reversed(mails(db_url)) if m.kind == "external")
    return re.search(re.escape(URL) + r"/#(\S+)", body).group(1)


def view(portal, token: str) -> dict:
    r = portal.post("/api/portal/open", json={"token": token})
    assert r.status_code == 200, r.text
    return r.json()


def reply(portal, v: dict, action="approved", code=200, **values) -> dict:
    data = {"action": action, "name": "Kim Brandt"} | values
    r = portal.post(f"{v['base']}/answer", json=data)
    assert r.status_code == code, r.text
    return r.json()


def approval_of(api, o: dict):
    return api.get(f"{ORDERS}/{o['id']}").json()["approval"]


def test_senden_und_freigeben(api, portal, db_url):
    mail_account(api)
    o = confirmed(api, party(api), subject="Vereinsshirts")
    front, photo = upload(api, o), upload(api, o, "foto.png", PNG)
    secret = upload(api, o, "intern.pdf", PDF + b" intern")
    out = request(api, o, [photo, front], message="Bitte Farbe prüfen")
    assert out["portal"] is True
    first = out["items"][0]
    assert (first["version"], first["status"], first["sent_to"]) == (
        1,
        "waiting",
        "kunde@example.com",
    )
    assert approval_of(api, o) == "waiting"

    v = view(portal, last_token(db_url))
    assert v["title"] == "Freigabe"
    assert v["reference"] == f"Auftrag {o['number']} · Vereinsshirts · Fassung 1"
    assert v["message"] == "Bitte Farbe prüfen"
    # genau die gewählten Dateien in dieser Reihenfolge, sonst nichts vom Auftrag
    assert [f["filename"] for f in v["files"]] == ["foto.png", "motiv.pdf"]
    base = f"{v['base']}/files"
    assert portal.get(f"{base}/{front['id']}").content == PDF
    assert portal.get(f"{base}/{secret['id']}").status_code == 404
    assert api.get(f"{ORDERS}/{o['id']}/approvals").json()["items"][0]["opened_at"]

    done = reply(portal, v, comment="Sieht gut aus")
    assert done["actions"] == [] and done["result"]["good"] is True
    reply(portal, v, code=409)
    item = api.get(f"{ORDERS}/{o['id']}/approvals").json()["items"][0]
    assert (item["status"], item["answered_name"], item["comment"], item["via_portal"]) == (
        "approved",
        "Kim Brandt",
        "Sieht gut aus",
        True,
    )
    assert approval_of(api, o) == "approved"
    # Bescheid an die Person, die gesendet hat, mit Link ins ERP
    note = mails(db_url)[-1]
    assert (note.to_addrs, note.kind) == ([ADMIN_EMAIL], "internal")
    assert "freigegeben" in note.subject and "Sieht gut aus" in note.body_text
    assert f"https://erp.example.com/auftraege/{o['id']}?tab=files" in note.body_text
    log = sql(
        db_url,
        "SELECT actor_label, summary FROM audit_log WHERE action = 'auftraege.approval.approved'",
    )
    assert log[0].actor_label == "Kundenportal" and "Kim Brandt" in log[0].summary

    # freigegebene Dateien bleiben, die anderen nicht
    r = api.delete(f"{FILES}/{front['id']}")
    assert r.status_code == 409 and "freigegeben" in r.json()["detail"]
    assert api.delete(f"{FILES}/{secret['id']}").status_code == 204
    r = api.post(f"{ORDERS}/{o['id']}/status", json={"status": "in_progress"})
    assert r.json()["warnings"] == []


def test_aenderung_und_neue_fassung(api, portal, db_url):
    mail_account(api)
    o = confirmed(api, party(api))
    old = upload(api, o)
    request(api, o, [old])
    r = api.delete(f"{FILES}/{old['id']}")
    assert r.status_code == 409 and "zurückziehen" in r.json()["detail"]
    r = api.post(f"{ORDERS}/{o['id']}/status", json={"status": "in_progress"})
    assert r.json()["warnings"] == ["Freigabe steht noch aus"]  # sperrt nicht
    token = last_token(db_url)
    v = view(portal, token)
    reply(portal, v, "changes", code=422)
    reply(portal, v, "changes", comment="Logo größer")
    assert approval_of(api, o) == "changes"

    new = upload(api, o, "motiv2.pdf", PDF + b" 2")
    out = request(api, o, [new])
    assert [(x["version"], x["status"]) for x in out["items"]] == [(2, "waiting"), (1, "changes")]
    outdated = view(portal, token)
    assert "überholt" in outdated["notice"] and outdated["actions"] == []
    assert outdated["result"]["comment"] == "Logo größer"
    # die abgelehnte Datei darf weg, Name und Prüfsumme bleiben in der Fassung
    assert api.delete(f"{FILES}/{old['id']}").status_code == 204
    items = api.get(f"{ORDERS}/{o['id']}/approvals").json()["items"]
    assert items[1]["files"][0]["order_file_id"] is None
    assert items[1]["files"][0]["filename"] == "motiv.pdf"
    assert view(portal, token)["files"] == []


def test_neue_fassung_waehrend_der_kunde_freigibt(api, portal, db_url):
    mail_account(api)
    o = confirmed(api, party(api))
    a, b = upload(api, o), upload(api, o, "neu.pdf", PDF + b" neu")
    request(api, o, [a])
    v = view(portal, last_token(db_url))  # Seite ist offen …
    request(api, o, [b])  # … da kommt eine neue Fassung
    r = reply(portal, v, code=409)
    assert "überholt" in r["detail"]
    assert approval_of(api, o) == "waiting"


def test_zurueckziehen_und_abgeschlossen(api, portal, db_url):
    mail_account(api)
    o = confirmed(api, party(api))
    f = upload(api, o)
    item = request(api, o, [f])["items"][0]
    token = last_token(db_url)
    v = view(portal, token)
    r = api.post(f"{APPROVALS}/{item['id']}/withdraw")
    assert r.json()["items"][0]["status"] == "withdrawn"
    assert approval_of(api, o) is None
    reply(portal, v, code=404)
    assert portal.post("/api/portal/open", json={"token": token}).status_code == 404
    assert api.post(f"{APPROVALS}/{item['id']}/withdraw").status_code == 409

    request(api, o, [f])
    v = view(portal, last_token(db_url))
    assert api.post(f"{ORDERS}/{o['id']}/status", json={"status": "done"}).status_code == 200
    assert "abgeschlossen" in reply(portal, v, code=409)["detail"]
    request(api, o, [f], code=409)


def test_antwort_von_hand(api, db_url):
    o = order(api, party(api))  # geht schon im Entwurf, ohne Mailkonto
    f = upload(api, o, "logo.ai", b"Illustrator")
    answer = {"status": "approved", "name": "Kim Brandt", "comment": "am Telefon"}
    out = request(api, o, [f], mail=None, answer=answer)
    x = out["items"][0]
    assert (x["status"], x["via_portal"], x["sent_to"]) == ("approved", False, None)
    assert mails(db_url) == []
    assert api.delete(f"{FILES}/{f['id']}").status_code == 409
    # genau eins von beiden; im Portal gehen nur Formate, die der Browser zeigt
    request(api, o, [f], code=422, answer=answer)
    request(api, o, [f], code=422, mail=None)
    r = request(api, o, [f], code=422)
    assert "logo.ai" in str(r)
    request(api, o, [], code=422)
    other = upload(api, order(api, party(api)))
    request(api, o, [other], code=422)
    # ohne Mailkonto wird nichts angelegt
    request(api, o, [upload(api, o)], code=422)
    assert len(api.get(f"{ORDERS}/{o['id']}/approvals").json()["items"]) == 1


def test_offene_fassung_von_hand_beantworten(api, portal, db_url):
    mail_account(api)
    o = confirmed(api, party(api))
    item = request(api, o, [upload(api, o)])["items"][0]
    v = view(portal, last_token(db_url))
    url = f"{APPROVALS}/{item['id']}/answer"
    assert api.post(url, json={"status": "waiting", "name": "Kim"}).status_code == 422
    r = api.post(url, json={"status": "changes", "name": "Kim Brandt", "comment": "kleiner"})
    assert r.json()["items"][0]["status"] == "changes"
    assert reply(portal, v, code=409)
    assert api.post(url, json={"status": "approved", "name": "Kim"}).status_code == 409


def test_ohne_portal(api, db_url, tenant_id):
    mail_account(api)
    o = confirmed(api, party(api))
    f = upload(api, o)
    sql(db_url, "UPDATE tenant_modules SET active = false WHERE module_id = 'portal'")
    assert api.get(f"{ORDERS}/{o['id']}/approvals").json() == {
        "label": "Freigabe",
        "portal": False,
        "items": [],
    }
    r = request(api, o, [f], code=409)
    assert "nicht eingerichtet" in r["detail"]
    activate_modules(db_url, ["portal"], tenant_id)
    api.app.state.settings.portal_url = None
    request(api, o, [f], code=409)


def test_rechte(api, db_url, tenant_id):
    o = confirmed(api, party(api))
    f = upload(api, o)
    user = add_user(db_url, tenant_id, "lesen@example.com")
    assign_role(db_url, tenant_id, user, "readonly")
    with TestClient(make_app(db_url, CANDIDATES, portal_url=URL), headers=CSRF) as reader:
        login(reader, "lesen@example.com")
        assert reader.get(f"{ORDERS}/{o['id']}/approvals").status_code == 200
        request(reader, o, [f], code=403)


def test_offene_enden(api, portal, db_url):
    from auvo_erp.flow import OPEN_ENDS

    assert {"auftraege.approval_changes", "auftraege.approval_waiting"} <= set(OPEN_ENDS)
    mail_account(api)
    o = confirmed(api, party(api))
    request(api, o, [upload(api, o)])

    def tags() -> str:
        r = api.get("/api/flow/open-ends", params={"since": "2020-01-01"})
        assert r.status_code == 200, r.text
        return r.text

    assert "ohne Antwort" not in tags() or o["number"] not in tags()
    sql(db_url, "UPDATE auftraege_approvals SET created_at = now() - interval '4 days'")
    assert o["number"] in tags()
    reply(portal, view(portal, last_token(db_url)), "changes", comment="Logo größer")
    assert "Kunde wünscht eine Änderung" in tags() and o["number"] in tags()
    answer = {"status": "approved", "name": "Kim Brandt"}
    request(api, o, [listed(api, o)[0]], mail=None, answer=answer)
    assert o["number"] not in tags()


def test_loeschen_und_auskunft(api, portal, db_url):
    mail_account(api)
    p = party(api)
    o = order(api, p)
    request(api, o, [upload(api, o)])
    reply(portal, view(portal, last_token(db_url)), comment="passt")
    fields = access(api, p, "Aufträge")[0]["fields"]
    assert "Kim Brandt" in fields["Freigaben"] and "passt" in fields["Freigaben"]
    assert api.delete(f"{ORDERS}/{o['id']}").status_code == 204  # Entwurf
    for table in ("auftraege_approvals", "auftraege_approval_files", "portal_links"):
        assert sql(db_url, f"SELECT count(*) FROM {table}")[0][0] == 0
    o = order(api, p)
    request(api, o, [upload(api, o)])
    sql(db_url, "UPDATE mail_outbox SET status = 'sent', sent_at = now()")
    erase(api, p)
    assert sql(db_url, "SELECT count(*) FROM portal_links")[0][0] == 0


def test_eigene_bezeichnung(api, portal, db_url):
    url = "/api/modules/auftraege/settings"
    assert api.get(url).json()["values"] == {"approval_label": "Freigabe"}
    for bad in ("  ", "x" * 41):
        assert api.put(url, json={"values": {"approval_label": bad}}).status_code == 422
    r = api.put(url, json={"values": {"approval_label": "Planfreigabe"}})
    assert r.status_code == 200, r.text
    mail_account(api)
    o = confirmed(api, party(api))
    assert request(api, o, [upload(api, o)])["label"] == "Planfreigabe"
    v = view(portal, last_token(db_url))
    assert v["title"] == "Planfreigabe"
    r = api.post(f"{ORDERS}/{o['id']}/status", json={"status": "in_progress"})
    assert r.json()["warnings"] == ["Planfreigabe steht noch aus"]
    reply(portal, v)
    assert mails(db_url)[-1].subject.startswith("Planfreigabe Auftrag")


def test_migration_behaelt_bezeichnung(api, db_url, tenant_id):
    """Wer schon Aufträge hat, behält „Druckfreigabe“, neue Mandanten nicht."""
    import importlib

    import sqlalchemy as sa
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    step = importlib.import_module("auvo_erp_auftraege.migrations.o008_bezeichnung")
    engine = sa.create_engine(db_url)
    found = sa.text("SELECT values FROM module_settings WHERE module_id = 'auftraege'")
    tenant = sa.text("SELECT set_config('app.tenant_id', :t, true)")

    def values():
        with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
            step.upgrade()
            conn.execute(tenant, {"t": str(tenant_id)})
            return conn.scalar(found)

    assert values() is None  # neuer Betrieb: Standard
    confirmed(api, party(api))
    assert values() == {"approval_label": "Druckfreigabe"}
    engine.dispose()
