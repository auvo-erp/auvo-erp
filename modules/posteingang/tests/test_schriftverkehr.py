"""Schreiben, Entwürfe, Unterhaltung, Ablage am Beleg und Schriftverkehr in der Kundenakte."""

import json
import uuid
from datetime import date
from email import message_from_bytes, policy

import pytest
from conftest import DOC_ID
from sqlalchemy import create_engine, text
from test_posteingang import FakeImap, FakeJmap, jmap_mail, party, setup_account

from auvo_erp_posteingang import service
from auvo_erp_posteingang.migrations import p003_schriftverkehr as p003
from auvo_erp_posteingang.parse import parse_raw

BASE = "/api/posteingang"


@pytest.fixture
def jmap(api, monkeypatch):
    setup_account(api)
    monkeypatch.setattr(service, "JmapClient", FakeJmap)
    FakeJmap.calls, FakeJmap.uploads, FakeJmap.emails = [], [], []
    FakeJmap.boxes = [
        {"id": "inbox1", "name": "Posteingang", "role": "inbox", "parentId": None},
        {"id": "sent1", "name": "Gesendet", "role": "sent", "parentId": None},
        {"id": "drafts1", "name": "Entwürfe", "role": "drafts", "parentId": None},
        {"id": "trash1", "name": "Papierkorb", "role": "trash", "parentId": None},
    ]
    yield FakeJmap
    FakeJmap.boxes, FakeJmap.emails = [], []


def fetch(api):
    r = api.post(f"{BASE}/account/fetch")
    assert r.status_code == 200, r.text


def compose(api, files=(), ok=True, **data):
    body = {"action": "send", "to": ["kunde@example.com"], "subject": "Hallo", "body": "Text"}
    r = api.post(
        f"{BASE}/compose",
        data={"data": json.dumps(body | data)},
        files=[("files", f) for f in files] or None,
    )
    if ok:
        assert r.status_code == 200, r.text
        return r.json()["id"]
    assert r.status_code == 422, r.text
    return r.json()["detail"]


def sent_mail(fake):
    return message_from_bytes(fake.uploads[-1], policy=policy.default)


def messages(api, **params):
    return api.get(f"{BASE}/messages", params=params).json()["items"]


# ---------- Schreiben ----------


def test_kopie_blindkopie_und_eigene_datei(api, jmap):
    fetch(api)
    sent = compose(
        api,
        cc=["zweite@example.com"],
        bcc=["still@example.com", "KUNDE@example.com"],
        files=[("motiv.txt", b"Hallo", "text/plain"), ("logo.pdf", b"%PDF", "application/pdf")],
    )
    mail = sent_mail(jmap)
    assert mail["To"] == "kunde@example.com" and mail["Cc"] == "zweite@example.com"
    # die Blindkopie bekommt die Mail, steht aber nirgends darin
    assert mail["Bcc"] is None and b"still@" not in jmap.uploads[-1]
    [submit] = [c for c in jmap.calls if c[0] == "submit"]
    assert submit[4] == ("kunde@example.com", "zweite@example.com", "still@example.com")
    assert [a.get_filename() for a in mail.iter_attachments()] == ["motiv.txt", "logo.pdf"]
    detail = api.get(f"{BASE}/messages/{sent}").json()
    assert detail["bcc_addrs"] == ["still@example.com", "kunde@example.com"]
    assert detail["mailbox_role"] == "sent" and detail["received_at"]


def test_fehler_am_feld_und_nichts_geht_hinaus(api, jmap):
    fetch(api)
    detail = compose(api, ok=False, to=["keine-adresse"], subject=" ")
    assert {tuple(d["loc"]) for d in detail} == {("body", "to", 0), ("body", "subject")}
    detail = compose(api, ok=False, files=[("viren.exe", b"x", "application/x-msdownload")])
    assert "nicht erlaubt" in detail[0]["msg"]
    detail = compose(api, ok=False, files=[("gross.pdf", b"x" * (21 * 1024 * 1024), "a/b")])
    assert "höchstens" in detail[0]["msg"]
    compose(api, ok=False, subject="Hallo\r\nBcc: x@example.com", to=[])
    assert not [c for c in jmap.calls if c[0] == "submit"]


def test_antwort_erscheint_sofort_und_verweist_auf_die_kette(api, jmap):
    p = party(api)
    jmap.emails = [jmap_mail(references=["erste@example.com"])]
    fetch(api)
    [mail] = messages(api)
    sent = compose(
        api, kind="reply", original_id=mail["id"], to=["andere@example.com"], subject="Re: Frage"
    )
    out = sent_mail(jmap)
    assert out["In-Reply-To"] == "<abc@example.com>"
    assert out["References"] == "<erste@example.com> <abc@example.com>"
    by_id = {m["id"]: m for m in messages(api)}
    assert by_id[mail["id"]]["answered"] and by_id[mail["id"]]["seen"]
    # unbekannter Empfänger: Die Antwort gehört trotzdem zum selben Kunden
    assert by_id[sent]["party_id"] == p["id"]


def test_gesendete_mail_nach_dem_abgleich_nicht_doppelt(api, jmap):
    fetch(api)
    compose(api, bcc=["still@example.com"])
    message_id = sent_mail(jmap)["Message-ID"].strip("<>")
    jmap.emails = [
        jmap_mail(
            id="srv9",
            messageId=[message_id],
            mailboxIds={"sent1": True},
            _new=True,
            attachments=[],
            **{"from": [{"email": "chef@example.com"}]},
        )
    ]
    fetch(api)
    [mail] = messages(api)
    assert api.get(f"{BASE}/messages/{mail['id']}").json()["bcc_addrs"] == ["still@example.com"]


def test_weiterleiten_mit_ausgewaehlten_anhaengen(api, jmap):
    jmap.emails = [jmap_mail()]
    fetch(api)
    [mail] = messages(api)
    [file] = api.get(f"{BASE}/messages/{mail['id']}").json()["files"]
    args = {"kind": "forward", "original_id": mail["id"]}
    compose(api, attachment_ids=[file["id"]], **args)
    out = sent_mail(jmap)
    assert [a.get_filename() for a in out.iter_attachments()] == ["scan.pdf"]
    assert out["In-Reply-To"] is None
    compose(api, **args)
    assert not list(sent_mail(jmap).iter_attachments())
    # Anhang einer Mail, um die es hier nicht geht
    compose(api, ok=False, attachment_ids=[file["id"]])


def test_entwurf_weiterschreiben_und_senden(api, jmap):
    jmap.emails = [jmap_mail()]
    fetch(api)
    [mail] = messages(api)
    draft = compose(
        api,
        action="draft",
        kind="reply",
        original_id=mail["id"],
        to=[],
        bcc=["still@example.com"],
        subject="",
        body="Halb",
        files=[("motiv.pdf", b"%PDF", "application/pdf")],
    )
    d = api.get(f"{BASE}/messages/{draft}").json()
    assert d["mailbox_role"] == "drafts" and d["bcc_addrs"] == ["still@example.com"]
    keep = [f["id"] for f in d["files"]]
    second = compose(api, action="draft", draft_id=draft, attachment_ids=keep, body="Fast fertig")
    assert api.get(f"{BASE}/messages/{draft}").status_code == 404
    keep = [f["id"] for f in api.get(f"{BASE}/messages/{second}").json()["files"]]
    compose(api, draft_id=second, attachment_ids=keep, body="Fertig")
    out = sent_mail(jmap)
    assert out["In-Reply-To"] == "<abc@example.com>"
    assert [a.get_filename() for a in out.iter_attachments()] == ["motiv.pdf"]
    assert api.get(f"{BASE}/messages/{second}").status_code == 404
    assert next(m for m in messages(api) if m["id"] == mail["id"])["answered"]
    # eine empfangene Mail ist kein Entwurf
    compose(api, ok=False, draft_id=mail["id"])


def test_entwurf_und_versand_ueber_imap(api, monkeypatch):
    setup_account(api, protocol="imap")
    monkeypatch.setattr(service, "ImapClient", FakeImap)
    sent = []
    monkeypatch.setattr(service, "_smtp_send", lambda *a: sent.append(a))
    FakeImap.calls, FakeImap.folders_data = [], []
    compose(api, action="draft")
    assert ("append", "Drafts", "\\Draft") in FakeImap.calls
    compose(api, bcc=["still@example.com"])
    assert sent[0][3] == ["kunde@example.com", "still@example.com"]
    assert b"still@" not in sent[0][2]


def test_fehler_nach_dem_versand_sieht_nicht_wie_ein_fehler_aus(api, jmap, monkeypatch):
    fetch(api)

    async def broken(*_a):
        raise RuntimeError("kaputt")

    monkeypatch.setattr(service, "record_sent", broken)
    assert compose(api) is None
    assert len([c for c in jmap.calls if c[0] == "submit"]) == 1


# ---------- Belege ----------


def test_beleg_des_kunden_anhaengen(api, jmap):
    p, other = party(api), party(api, email="fremd@example.com", company_name="Fremd GmbH")
    letter = api.post(
        f"/api/parties/{p['id']}/letters",
        json={"letter_date": str(date.today()), "subject": "Zusage", "body": "Guten Tag"},
    )
    if letter.status_code != 201:
        pytest.skip("Briefe brauchen LibreOffice und Firmendaten")
    [doc] = [
        d for d in api.get(f"/api/parties/{p['id']}/documents").json() if d["kind"] == "letter"
    ]
    assert doc["filename"].endswith(".pdf") and doc["size"] > 0
    fetch(api)
    ref = {"kind": doc["kind"], "id": doc["id"]}
    compose(api, party_id=p["id"], documents=[ref])
    assert [a.get_filename() for a in sent_mail(jmap).iter_attachments()] == [doc["filename"]]
    compose(api, ok=False, party_id=other["id"], documents=[ref])
    compose(api, ok=False, documents=[ref])


def test_mail_am_auftrag_ablegen(api, jmap):
    jmap.emails = [jmap_mail()]
    fetch(api)
    [mail] = messages(api)
    url = f"{BASE}/messages/{mail['id']}/links"
    ref = {"kind": "pruef.order", "id": DOC_ID}
    assert api.put(url, json=ref).status_code == 422  # noch keinem Kunden zugeordnet
    p = party(api)
    api.patch(f"{BASE}/messages/{mail['id']}/party", json={"party_id": p["id"]})
    assert api.put(url, json=ref | {"id": str(uuid.uuid4())}).status_code == 422
    for _ in range(2):  # doppelt ablegen schadet nicht
        [link] = api.put(url, json=ref).json()
    assert link["number"] == "AB-1" and link["path"] == "/pruef/1"
    # Antworten liegen von selbst am selben Auftrag, Entwürfe erscheinen dort nicht
    reply = {"kind": "reply", "original_id": mail["id"]}
    compose(api, action="draft", **reply)
    sent = compose(api, **reply)
    linked = api.get(f"{BASE}/linked/pruef.order/{DOC_ID}").json()
    assert {m["id"] for m in linked} == {mail["id"], sent}
    assert api.delete(f"{url}/pruef.order/{DOC_ID}").json() == []
    assert len(api.get(f"{BASE}/linked/pruef.order/{DOC_ID}").json()) == 1


# ---------- Unterhaltung und Kundenakte ----------


def outbox_mail(db_url, tenant_id, party_id, message_id, subject="Rechnung"):
    engine = create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)})
        conn.execute(
            text(
                "INSERT INTO mail_outbox (id, tenant_id, purpose, kind, status, to_addrs, subject,"
                " body_text, party_id, message_id, created_at) VALUES (gen_random_uuid(), :t,"
                " 'invoice', 'external', 'sent', ARRAY['kunde@example.com'], :s, 'Anbei', :p, :m,"
                " '2026-11-30T08:00:00Z')"
            ),
            {"t": str(tenant_id), "p": party_id, "m": f"<{message_id}>", "s": subject},
        )
    engine.dispose()


def test_unterhaltung_mit_mail_aus_dem_erp(api, jmap, db_url, tenant_id):
    p = party(api)
    outbox_mail(db_url, tenant_id, p["id"], "erp1@example.com")
    jmap.emails = [
        jmap_mail(inReplyTo=["erp1@example.com"], references=["erp1@example.com"]),
        jmap_mail(id="m2", messageId=["fremd@example.com"], subject="Anderes Thema"),
    ]
    fetch(api)
    mail = next(m for m in messages(api) if m["subject"] == "Frage zur Folierung")
    sent = compose(api, kind="reply", original_id=mail["id"], subject="Re: Frage")
    for start in (mail["id"], sent):
        items = api.get(f"{BASE}/messages/{start}/thread").json()
        assert [(i["direction"], i["subject"]) for i in items] == [
            ("out", "Rechnung"),
            ("in", "Frage zur Folierung"),
            ("out", "Re: Frage"),
        ]
        assert [i["id"] for i in items if i["current"]] == [start]
        assert items[0]["path"] is None


def test_schriftverkehr_in_der_kundenakte(api, jmap, db_url, tenant_id):
    p = party(api)
    outbox_mail(db_url, tenant_id, p["id"], "erp1@example.com")
    jmap.emails = [
        jmap_mail(),
        # Blindkopie der Rechnung im eigenen Postfach: erscheint nur einmal
        jmap_mail(
            id="m2",
            messageId=["erp1@example.com"],
            subject="Rechnung",
            receivedAt="2026-11-30T08:01:00Z",
            bodyValues={"p1": {"value": "Anbei"}},
            **{"from": [{"email": "chef@example.com"}], "to": [{"email": "kunde@example.com"}]},
        ),
        jmap_mail(id="m3", messageId=["weg@example.com"], mailboxIds={"trash1": True}),
    ]
    fetch(api)
    compose(api, action="draft")
    url = f"/api/parties/{p['id']}/correspondence"
    data = api.get(url).json()
    assert [(i["kind"], i["direction"], i["title"]) for i in data["items"]] == [
        ("posteingang.message", "in", "Frage zur Folierung"),
        ("mail", "out", "Rechnung"),
    ]
    assert data["more"] is False
    first = api.get(url, params={"limit": 1}).json()
    assert len(first["items"]) == 1 and first["more"] is True
    found = api.get(url, params={"q": "Rückruf"}).json()["items"]
    assert [i["title"] for i in found] == ["Frage zur Folierung"]
    assert api.get(url, params={"q": "100%"}).json()["items"] == []
    assert api.get(f"/api/parties/{uuid.uuid4()}/correspondence").status_code == 404


# ---------- Berichtigte Kopfzeilen ----------


def test_verweise_aus_imap():
    head = b"From: a@example.com\r\nMessage-ID: <c@x>\r\n"
    assert parse_raw(head + b"\r\nx").references_header is None
    raw = head + b"References: <a@x>\r\n <b@x> <a@x>\r\nBcc: d@example.com\r\n\r\nx"
    parsed = parse_raw(raw)
    assert parsed.references_header == "a@x b@x" and parsed.bcc_addrs == ["d@example.com"]


def test_migration_berichtigt_alte_kopfzeilen(api, jmap, db_url, tenant_id):
    jmap.emails = [jmap_mail(), jmap_mail(id="m2", messageId=["b@x"])]
    fetch(api)
    broken = " ".join(str(["<a@x> <b@x>"]))
    engine = create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)})
        conn.execute(
            text(
                "UPDATE posteingang_messages SET dedupe_key = '[''' || dedupe_key || ''']',"
                " message_id_header = '[''' || message_id_header || ''']',"
                " references_header = CASE WHEN server_id = 'm1' THEN :r ELSE '[ ]' END"
            ),
            {"r": broken},
        )
        p003._repair(conn)
        rows = conn.execute(
            text(
                "SELECT dedupe_key, message_id_header, references_header"
                " FROM posteingang_messages ORDER BY server_id"
            )
        ).all()
    engine.dispose()
    assert [tuple(r) for r in rows] == [
        ("abc@example.com", "abc@example.com", "a@x b@x"),
        ("b@x", "b@x", None),
    ]
