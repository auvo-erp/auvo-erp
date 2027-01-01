"""Posteingang: Konto je Benutzer, JMAP-/IMAP-Abgleich (nachgebildet), Erkennung, Rechte."""

from auvo_erp.testing import ADMIN_PASSWORD, CSRF, add_user, assign_role, login, make_app
from conftest import PruefModul
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from auvo_erp_posteingang import PosteingangModul, service
from auvo_erp_posteingang.clients import ImapFetched, ImapFolder

CANDIDATES = [("posteingang", lambda: PosteingangModul), ("pruef", lambda: PruefModul)]

ACCOUNT = {
    "email_address": "chef@example.com",
    "username": "chef@example.com",
    "protocol": "jmap",
    "host": "mail.example.com",
    "password": "app_geheim",
}


# ---------- Nachgebildete Server ----------


class FakeJmap:
    """Nachbildung eines JMAP-Servers (Stalwart-Ausschnitt): Session, Ordner, Mails, Blobs."""

    emails: list[dict] = []
    calls: list[tuple] = []
    uploads: list[bytes] = []
    state = "s1"

    def session(self):
        return {
            "apiUrl": "/jmap",
            "downloadUrl": "https://mail.example.com/download/{accountId}/{blobId}/{name}",
            "primaryAccounts": {"urn:ietf:params:jmap:mail": "acc1"},
            "accounts": {},
        }

    boxes: list[dict] = []
    counter = 0

    def __init__(self, conf):
        self.conf = conf
        if not FakeJmap.boxes:
            FakeJmap.boxes = [
                {"id": "inbox1", "name": "Posteingang", "role": "inbox", "parentId": None},
                {"id": "trash1", "name": "Papierkorb", "role": "trash", "parentId": None},
            ]

    def mailboxes(self):
        return list(FakeJmap.boxes)

    def create_mailbox(self, name, parent_server_id):
        FakeJmap.counter += 1
        box_id = f"mb{FakeJmap.counter}"
        FakeJmap.boxes.append(
            {"id": box_id, "name": name, "role": None, "parentId": parent_server_id}
        )
        FakeJmap.calls.append(("create_mailbox", name, parent_server_id))
        return box_id

    def rename_mailbox(self, server_id, patch):
        FakeJmap.calls.append(("rename_mailbox", server_id, patch))
        for box in FakeJmap.boxes:
            if box["id"] == server_id:
                if "name" in patch:
                    box["name"] = patch["name"]
                if "parentId" in patch:
                    box["parentId"] = patch["parentId"]

    def destroy_mailbox(self, server_id):
        FakeJmap.calls.append(("destroy_mailbox", server_id))
        FakeJmap.boxes[:] = [b for b in FakeJmap.boxes if b["id"] != server_id]

    def query_ids(self, mailbox_id, limit=200):
        return [e["id"] for e in self.emails if mailbox_id in (e.get("mailboxIds") or {})]

    def query_all_ids(self, mailbox_id, limit=200):
        return self.query_ids(mailbox_id, limit)

    def get_emails(self, ids):
        return [e for e in self.emails if e["id"] in ids]

    def current_state(self):
        return "s1"

    def changes(self, since_state, max_changes=500):
        if since_state is None:
            return {
                "oldState": None,
                "newState": self.state,
                "created": [],
                "updated": [],
                "destroyed": [],
            }
        created = [e["id"] for e in self.emails if e.get("_new")]
        for e in self.emails:
            e.pop("_new", None)
        return {
            "oldState": since_state,
            "newState": "s2",
            "created": created,
            "updated": [],
            "destroyed": [],
        }

    def download_blob(self, url_template, blob_id, name):
        return b"Hallo aus dem Blob" if blob_id == "body1" else b"%PDF-fake"

    def set_keywords(self, ids, add=None):
        self.calls.append(("set_keywords", list(ids), dict(add or {})))

    def move(self, ids, mailbox_id):
        self.calls.append(("move", list(ids), mailbox_id))

    def destroy(self, ids):
        self.calls.append(("destroy", list(ids)))

    def upload_blob(self, data):
        FakeJmap.calls.append(("upload_blob", len(data)))
        FakeJmap.uploads.append(data)
        return "blob1"

    def import_email(self, blob_id, mailbox_id, *, draft=False):
        FakeJmap.calls.append(("import_email", blob_id, mailbox_id, draft))
        FakeJmap.counter += 1
        return f"imp{FakeJmap.counter}"

    def identity_id(self, email_address):
        FakeJmap.calls.append(("identity_id", email_address))
        return "ident1"

    def submit(self, email_id, identity_id, mail_from, rcpts):
        FakeJmap.calls.append(("submit", email_id, identity_id, mail_from, tuple(rcpts)))

    def test(self):
        return len(self.mailboxes())


def jmap_mail(**over):
    mail = {
        "id": "m1",
        "mailboxIds": {"inbox1": True},
        "keywords": {},
        "messageId": ["abc@example.com"],
        "inReplyTo": [],
        "references": [],
        "subject": "Frage zur Folierung",
        "receivedAt": "2026-12-01T10:00:00Z",
        "from": [{"name": "Muster GmbH", "email": "kunde@example.com"}],
        "to": [{"name": "Chef", "email": "chef@example.com"}],
        "cc": [],
        "textBody": [{"partId": "p1", "type": "text/plain"}],
        "htmlBody": [],
        "bodyValues": {"p1": {"value": "Hallo,\nbitte um Rückruf.", "isEncodingProblem": False}},
        "attachments": [{"blobId": "b1", "name": "scan.pdf", "type": "application/pdf", "size": 8}],
        "size": 500,
    }
    mail.update(over)
    return mail


class FakeImap:
    folders_data: list[ImapFolder] = []
    calls: list[tuple] = []

    def __init__(self, conf):
        self.conf = conf
        if not FakeImap.folders_data:
            FakeImap.folders_data = [ImapFolder("INBOX", "inbox")]

    def folders(self):
        return list(FakeImap.folders_data)

    def create_folder(self, path):
        FakeImap.calls.append(("create_folder", path))
        FakeImap.folders_data.append(ImapFolder(path, "user"))

    def rename_folder(self, old_path, new_path):
        FakeImap.calls.append(("rename_folder", old_path, new_path))
        for folder in FakeImap.folders_data:
            if folder.name == old_path:
                folder.name = new_path

    def delete_folder(self, path):
        FakeImap.calls.append(("delete_folder", path))
        FakeImap.folders_data[:] = [f for f in FakeImap.folders_data if f.name != path]

    def fetch_new(self, folder, since_uid, limit=200):
        raw = (
            b"From: =?utf-8?q?Lieferant?= <lieferant@example.com>\r\n"
            b"To: chef@example.com\r\nSubject: =?utf-8?q?Rechnung_4711?=\r\n"
            b"Date: Mon, 01 Dec 2026 09:00:00 +0000\r\nMessage-ID: <imap1@example.com>\r\n"
            b"Content-Type: text/plain; charset=utf-8\r\n\r\nHallo zusammen.\r\n"
        )
        return 42, [ImapFetched(7, ("\\Seen",), raw)]

    def fetch_flags(self, folder, uids):
        return {7: ("\\Seen",)}

    def append(self, folder, raw, flags="\\Seen"):
        FakeImap.calls.append(("append", folder, flags))

    def delete_by_message_id(self, folder, message_id):
        FakeImap.calls.append(("delete_by_message_id", folder, message_id))

    def test(self):
        return 1


# ---------- Hilfen ----------


def setup_account(api, **over):
    r = api.put("/api/posteingang/account", json=ACCOUNT | over)
    assert r.status_code == 200, r.text
    return r.json()


def party(api, **over):
    data = {
        "kind": "company",
        "company_name": "Muster GmbH",
        "email": "kunde@example.com",
    } | over
    r = api.post("/api/parties", json=data)
    assert r.status_code == 201, r.text
    return r.json()


def older_than(sql_url, tenant_id, years_ago=10):
    engine = create_engine(sql_url)
    with engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})
        conn.execute(
            text(
                "UPDATE posteingang_messages SET received_at = now() - make_interval(years => :y)"
            ),
            {"y": years_ago},
        )
    engine.dispose()


# ---------- Konto ----------


def test_konto_speichern_ohne_passwort_in_antwort(api):
    out = setup_account(api)
    assert out["configured"] is True
    assert out["has_password"] is True
    assert "password" not in out and "app_geheim" not in str(out)
    again = api.get("/api/posteingang/account").json()
    assert again["email_address"] == "chef@example.com"
    assert again["host"] == "mail.example.com"


def test_passwort_bleibt_bei_leer(api):
    setup_account(api)
    out = api.put(
        "/api/posteingang/account", json=ACCOUNT | {"password": None, "signature": "Gruß"}
    ).json()
    assert out["signature"] == "Gruß" and out["has_password"] is True


def test_neuer_server_verlangt_passwort(api):
    """Das gespeicherte Passwort geht nie an einen Server, für den es nicht eingegeben wurde."""
    setup_account(api)
    for change in (
        {"host": "boese.example.net"},
        {"imap_port": 1993},
        {"smtp_port": 2525},
        {"jmap_url": "https://boese.example.net/jmap"},
    ):
        r = api.put("/api/posteingang/account", json=ACCOUNT | {"password": None} | change)
        assert r.status_code == 422 and "neu eingeben" in r.text, change
    assert api.get("/api/posteingang/account").json()["host"] == ACCOUNT["host"]
    assert setup_account(api, host="mail2.example.com")["host"] == "mail2.example.com"


def test_fremdes_postfach_ist_unsichtbar(api, db_url, tenant_id, monkeypatch):
    setup_account(api)
    add_user(db_url, tenant_id, "kollege@example.com", admin=True)
    monkeypatch.setattr(service, "JmapClient", FakeJmap)
    FakeJmap.emails = [jmap_mail()]
    assert api.post("/api/posteingang/account/fetch").status_code == 200
    with TestClient(make_app(db_url, CANDIDATES), headers=CSRF) as c:
        login(c, "kollege@example.com", ADMIN_PASSWORD)
        mine = c.get("/api/posteingang/messages").json()
        assert mine["total"] == 0
        assert c.get("/api/posteingang/account").json()["configured"] is False
    listing = api.get("/api/posteingang/messages").json()
    assert listing["total"] == 1


def test_mail_fuer_andere_module_nur_aus_dem_eigenen_postfach(
    api, db_url, tenant_id, monkeypatch, module_candidates
):
    setup_account(api)
    add_user(db_url, tenant_id, "kollege@example.com", admin=True)
    monkeypatch.setattr(service, "JmapClient", FakeJmap)
    FakeJmap.emails = [jmap_mail()]
    assert api.post("/api/posteingang/account/fetch").status_code == 200
    [mail] = api.get("/api/posteingang/messages").json()["items"]
    path = f"/api/pruef/message/{mail['id']}"
    assert mail["subject"] and api.get(path).json() == {"subject": mail["subject"]}
    with TestClient(make_app(db_url, module_candidates), headers=CSRF) as c:
        login(c, "kollege@example.com", ADMIN_PASSWORD)
        assert c.get(path).json() == {"subject": None}


# ---------- Abgleich ----------


def test_jmap_body_aus_blob_und_sortierung(api, monkeypatch):
    """Stalwart liefert bodyValues leer mit: Text kommt dann aus dem Body-Blob.

    Und: Die Liste zeigt die neuste Mail zuerst."""
    setup_account(api)
    monkeypatch.setattr(service, "JmapClient", FakeJmap)
    FakeJmap.boxes = []
    FakeJmap.emails = [
        jmap_mail(
            id="alt",
            messageId="alt@example.com",
            subject="Alt",
            receivedAt="2026-11-01T10:00:00Z",
            **{
                "textBody": [
                    {
                        "partId": "p1",
                        "blobId": "body1",
                        "type": "text/plain",
                        "charset": "utf-8",
                        "size": 10,
                    }
                ],
                "bodyValues": {},
            },
        ),
        jmap_mail(
            id="neu",
            messageId="neu@example.com",
            subject="Neu mit nur HTML",
            receivedAt="2026-12-10T10:00:00Z",
            **{
                "textBody": [],
                "htmlBody": [{"partId": "h1", "type": "text/html"}],
                "bodyValues": {
                    "h1": {
                        "value": "<p>Hallo <b>Welt</b></p><script>böse()</script>",
                        "isEncodingProblem": False,
                    }
                },
                "attachments": [],
            },
        ),
    ]
    api.post("/api/posteingang/account/fetch")
    items = api.get("/api/posteingang/messages").json()["items"]
    assert [i["subject"] for i in items] == ["Neu mit nur HTML", "Alt"]  # neuste oben
    neu = api.get(f"/api/posteingang/messages/{items[0]['id']}").json()
    assert neu["body_text"] == "Hallo Welt"  # aus HTML abgeleitet, Skript verworfen
    alt = api.get(f"/api/posteingang/messages/{items[1]['id']}").json()
    assert alt["body_text"] == "Hallo aus dem Blob"


def test_jmap_abgleich_und_erkennung(api, monkeypatch):
    p = party(api)
    setup_account(api)
    monkeypatch.setattr(service, "JmapClient", FakeJmap)
    FakeJmap.calls = []
    FakeJmap.emails = [jmap_mail()]
    r = api.post("/api/posteingang/account/fetch")
    assert r.status_code == 200, r.text
    boxes = api.get("/api/posteingang/mailboxes").json()
    assert [b["name"] for b in boxes] == ["Papierkorb", "Posteingang"]
    listing = api.get("/api/posteingang/messages").json()
    assert listing["total"] == 1 and listing["unread"] == 1
    item = listing["items"][0]
    assert item["party_id"] == p["id"] and item["party_name"] == "Muster GmbH"
    assert item["attachments"] == 1
    detail = api.get(f"/api/posteingang/messages/{item['id']}").json()
    assert "Rückruf" in detail["body_text"]
    assert detail["files"][0]["filename"] == "scan.pdf"
    # Zweiter Abgleich über den Änderungsstand: keine Dublette
    FakeJmap.emails[0]["_new"] = True
    assert api.post("/api/posteingang/account/fetch").status_code == 200
    assert api.get("/api/posteingang/messages").json()["total"] == 1


def test_jmap_anhang_und_rohmail_download(api, monkeypatch):
    setup_account(api)
    monkeypatch.setattr(service, "JmapClient", FakeJmap)
    FakeJmap.emails = [jmap_mail()]
    api.post("/api/posteingang/account/fetch")
    item = api.get("/api/posteingang/messages").json()["items"][0]
    detail = api.get(f"/api/posteingang/messages/{item['id']}").json()
    att = detail["files"][0]
    r = api.get(f"/api/posteingang/messages/{item['id']}/attachments/{att['id']}")
    assert r.status_code == 200 and r.content == b"%PDF-fake"
    assert r.headers["content-type"] == "application/octet-stream"


def test_inline_bild_fuer_html_vorschau(api, monkeypatch):
    setup_account(api)
    monkeypatch.setattr(service, "JmapClient", FakeJmap)
    FakeJmap.boxes = []
    FakeJmap.emails = [
        jmap_mail(
            **{
                "attachments": [
                    {
                        "blobId": "b1",
                        "name": "logo.png",
                        "type": "image/png",
                        "size": 8,
                        "related": True,
                        "cid": "logo1",
                    },
                    {"blobId": "b2", "name": "scan.pdf", "type": "application/pdf", "size": 8},
                ]
            }
        )
    ]
    api.post("/api/posteingang/account/fetch")
    item = api.get("/api/posteingang/messages").json()["items"][0]
    detail = api.get(f"/api/posteingang/messages/{item['id']}").json()
    bild = next(f for f in detail["files"] if f["filename"] == "logo.png")
    pdf = next(f for f in detail["files"] if f["filename"] == "scan.pdf")
    assert bild["cid"] == "logo1" and bild["is_inline"] is True
    r = api.get(f"/api/posteingang/messages/{item['id']}/attachments/{bild['id']}/inline")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert "content-disposition" not in r.headers
    r = api.get(f"/api/posteingang/messages/{item['id']}/attachments/{pdf['id']}/inline")
    assert r.status_code == 422


def test_flags_und_zuordnung(api, monkeypatch):
    p = party(api)
    setup_account(api)
    monkeypatch.setattr(service, "JmapClient", FakeJmap)
    FakeJmap.calls = []
    FakeJmap.emails = [jmap_mail(**{"from": [{"name": "Fremd", "email": "fremd@example.org"}]})]
    api.post("/api/posteingang/account/fetch")
    item = api.get("/api/posteingang/messages").json()["items"][0]
    assert item["party_id"] is None  # kein Treffer: keine Zuordnung
    r = api.patch(f"/api/posteingang/messages/{item['id']}/flags", json={"seen": True})
    assert r.status_code == 200, r.text
    assert ("set_keywords", [item["id"]], {"$seen": True}) not in FakeJmap.calls
    # Server-ID ist die JMAP-ID, nicht die lokale UUID
    assert FakeJmap.calls[-1] == ("set_keywords", ["m1"], {"$seen": True})
    r = api.patch(f"/api/posteingang/messages/{item['id']}/party", json={"party_id": p["id"]})
    assert r.status_code == 200, r.text
    assert r.json()["party_name"] == "Muster GmbH"


def test_imap_fallback(api, monkeypatch):
    p = party(api, email="lieferant@example.com", company_name="Lieferant GmbH")
    setup_account(api, protocol="imap")
    monkeypatch.setattr(service, "ImapClient", FakeImap)
    r = api.post("/api/posteingang/account/fetch")
    assert r.status_code == 200, r.text
    item = api.get("/api/posteingang/messages").json()["items"][0]
    assert item["party_id"] == p["id"]
    assert api.get("/api/posteingang/account").json()["connected_protocol"] == "imap"


def test_verbindung_testen(api, monkeypatch):
    setup_account(api)
    monkeypatch.setattr(service, "JmapClient", FakeJmap)
    FakeJmap.emails = []
    r = api.post("/api/posteingang/account/test")
    assert r.status_code == 200, r.text
    assert r.json()["protocol"] == "jmap" and r.json()["mailboxes"] == 2


def test_loeschlauf(api, db_url, tenant_id, monkeypatch):
    setup_account(api)
    monkeypatch.setattr(service, "JmapClient", FakeJmap)
    FakeJmap.emails = [jmap_mail()]
    api.post("/api/posteingang/account/fetch")
    assert api.get("/api/posteingang/messages").json()["total"] == 1
    older_than(db_url, tenant_id)  # unzugeordnet: Frist 1 Jahr
    out = api.post("/api/pruef/purge").json()
    assert out.get("result", 0) >= 1, out
    assert api.get("/api/posteingang/messages").json()["total"] == 0


def test_ohne_recht_kein_zugriff(api, db_url, tenant_id):
    add_user(db_url, tenant_id, "nurlesen@example.com", password=ADMIN_PASSWORD)
    assign_role(db_url, tenant_id, _user_id(db_url, "nurlesen@example.com"), "production")
    with TestClient(make_app(db_url, CANDIDATES), headers=CSRF) as c:
        login(c, "nurlesen@example.com", ADMIN_PASSWORD)
        assert c.get("/api/posteingang/messages").status_code == 403


def test_ordner_jmap_anlegen_umbenennen_loeschen(api, monkeypatch):
    setup_account(api)
    monkeypatch.setattr(service, "JmapClient", FakeJmap)
    FakeJmap.calls = []
    FakeJmap.boxes = []
    FakeJmap.emails = [jmap_mail()]
    api.post("/api/posteingang/account/fetch")
    boxes = api.get("/api/posteingang/mailboxes").json()
    inbox = next(b for b in boxes if b["name"] == "Posteingang")

    r = api.post(
        "/api/posteingang/mailboxes", json={"name": "Rechnungen", "parent_id": inbox["id"]}
    )
    assert r.status_code == 201, r.text
    created = r.json()
    assert created["parent_id"] == inbox["id"]
    assert ("create_mailbox", "Rechnungen", "inbox1") in FakeJmap.calls

    r = api.patch(f"/api/posteingang/mailboxes/{created['id']}", json={"name": "Rechnungen 2026"})
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "Rechnungen 2026"

    # Ordner mit Unterordnern lässt sich nicht löschen …
    r = api.delete(f"/api/posteingang/mailboxes/{inbox['id']}")
    assert r.status_code == 422 and "Unterordner" in r.text

    r = api.delete(f"/api/posteingang/mailboxes/{created['id']}")
    assert r.status_code == 200, r.text

    # … und ein Ordner mit Mails auch nicht
    r = api.delete(f"/api/posteingang/mailboxes/{inbox['id']}")
    assert r.status_code == 422 and "enthält noch Mails" in r.text
    names = [b["name"] for b in api.get("/api/posteingang/mailboxes").json()]
    assert "Rechnungen 2026" not in names


def test_ordner_imap_anlegen_umbenennen_loeschen(api, monkeypatch):
    setup_account(api, protocol="imap")
    monkeypatch.setattr(service, "ImapClient", FakeImap)
    FakeImap.calls = []
    FakeImap.folders_data = []
    r = api.post("/api/posteingang/mailboxes", json={"name": "Archiv"})
    assert r.status_code == 201, r.text
    box = r.json()
    assert ("create_folder", "Archiv") in FakeImap.calls
    r = api.patch(f"/api/posteingang/mailboxes/{box['id']}", json={"name": "Altarchiv"})
    assert r.status_code == 200, r.text
    assert ("rename_folder", "Archiv", "Altarchiv") in FakeImap.calls
    assert api.delete(f"/api/posteingang/mailboxes/{box['id']}").status_code == 200
    assert ("delete_folder", "Altarchiv") in FakeImap.calls


def test_ordner_leeren(api, monkeypatch):
    setup_account(api)
    monkeypatch.setattr(service, "JmapClient", FakeJmap)
    FakeJmap.calls = []
    FakeJmap.boxes = []
    FakeJmap.emails = [jmap_mail(**{"mailboxIds": {"trash1": True}})]
    api.post("/api/posteingang/account/fetch")
    boxes = api.get("/api/posteingang/mailboxes").json()
    trash = next(b for b in boxes if b["role"] == "trash")
    inbox = next(b for b in boxes if b["role"] == "inbox")
    # Nur Spam/Papierkorb dürfen geleert werden
    assert api.post(f"/api/posteingang/mailboxes/{inbox['id']}/empty").status_code == 422
    r = api.post(f"/api/posteingang/mailboxes/{trash['id']}/empty")
    assert r.status_code == 200, r.text
    assert r.json()["deleted"] == 1
    assert ("destroy", ["m1"]) in FakeJmap.calls
    assert api.get("/api/posteingang/messages").json()["total"] == 0


def test_als_spam_markieren(api, monkeypatch):
    setup_account(api)
    monkeypatch.setattr(service, "JmapClient", FakeJmap)
    FakeJmap.calls = []
    FakeJmap.boxes = []
    FakeJmap.emails = [jmap_mail()]
    api.post("/api/posteingang/account/fetch")
    FakeJmap.boxes.append({"id": "junk1", "name": "Junk Mail", "role": "junk", "parentId": None})
    api.post("/api/posteingang/account/fetch")  # Spam-Ordner spiegeln
    item = api.get("/api/posteingang/messages").json()["items"][0]
    r = api.post(f"/api/posteingang/messages/{item['id']}/spam")
    assert r.status_code == 200, r.text
    assert r.json()["mailbox_role"] == "junk"
    assert ("move", ["m1"], "junk1") in FakeJmap.calls


def test_extern_erstellte_und_geloeschte_ordner_spiegeln(api, monkeypatch):
    """Wie in Thunderbird: Ordner anlegen/löschen wirkt auf dem Server — der Abgleich folgt."""
    setup_account(api)
    monkeypatch.setattr(service, "JmapClient", FakeJmap)
    FakeJmap.boxes = []
    FakeJmap.emails = []
    api.post("/api/posteingang/account/fetch")
    # Extern angelegt (z. B. Thunderbird): erscheint nach dem nächsten Abgleich
    FakeJmap.boxes.append({"id": "ext1", "name": "Von Thunderbird", "role": None, "parentId": None})
    api.post("/api/posteingang/account/fetch")
    names = [b["name"] for b in api.get("/api/posteingang/mailboxes").json()]
    assert "Von Thunderbird" in names
    # Extern gelöscht: verschwindet auch im ERP (kein Geist-Eintrag)
    FakeJmap.boxes[:] = [b for b in FakeJmap.boxes if b["id"] != "ext1"]
    api.post("/api/posteingang/account/fetch")
    names = [b["name"] for b in api.get("/api/posteingang/mailboxes").json()]
    assert "Von Thunderbird" not in names


def test_jmap_query_filter_heisst_inmailbox():
    """Gegen Stalwart geprüft (15.12.2026): Der Filter heißt `inMailbox`, nicht `mailbox`."""
    from auvo_erp_posteingang.clients import ConnConf, JmapClient

    sent = []
    client = JmapClient(ConnConf("mail.example.com", "chef@example.com", "app_geheim"))

    def fake_send(method, url, payload, *, binary=False):
        sent.append(payload)
        if payload is None:
            return {
                "apiUrl": "https://mail.example.com/jmap",
                "primaryAccounts": {"urn:ietf:params:jmap:mail": "acc1"},
                "accounts": {},
            }
        return {"methodResponses": [["Email/query", {"ids": ["m1"]}, "0"]]}

    client._send = fake_send  # noqa: SLF001 – Transport in Tests ersetzt
    assert client.query_ids("inbox1") == ["m1"]
    call = sent[-1]["methodCalls"][0]
    assert call[0] == "Email/query"
    assert call[1]["filter"] == {"inMailbox": "inbox1"}


def test_migration_entspricht_dem_modell(db_url):
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext
    from auvo_erp import core_api

    import auvo_erp_posteingang.models  # noqa: F401 – Tabellen in den Metadaten

    engine = create_engine(db_url)
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), core_api.Base.metadata)
    engine.dispose()
    assert [d for d in diff if "posteingang_" in repr(d)] == [], diff


def _user_id(db_url, email):
    engine = create_engine(db_url)
    with engine.connect() as conn:
        uid = conn.execute(text("SELECT id FROM users WHERE email = :e"), {"e": email}).scalar_one()
    engine.dispose()
    return str(uid)


# ---------- Durchsicht 0.48: SMTP, JMAP-Adresse ----------


def test_smtp_prueft_das_zertifikat(monkeypatch):
    import ssl

    seen = {}

    class FakeSmtp:
        def __init__(self, host, port, timeout=None, context=None):
            seen["ssl"] = context

        def ehlo(self):
            pass

        def starttls(self, context=None):
            seen["starttls"] = context

        def login(self, user, password):
            pass

        def sendmail(self, sender, rcpts, raw):
            seen["rcpts"] = rcpts

        def quit(self):
            pass

    monkeypatch.setattr(service.smtplib, "SMTP_SSL", FakeSmtp)
    monkeypatch.setattr(service.smtplib, "SMTP", FakeSmtp)

    class Account:
        host, username, email_address = "mail.example.com", "chef", "chef@example.com"

    raw = b"From: chef@example.com\r\nTo: kunde@example.com\r\nSubject: x\r\n\r\ny"
    for port, key in ((465, "ssl"), (587, "starttls")):
        seen.clear()
        account = Account()
        account.smtp_port = port
        service._smtp_send(account, "geheim", raw, ["kunde@example.com"])
        context = seen[key]
        assert isinstance(context, ssl.SSLContext)
        assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
        assert seen["rcpts"] == ["kunde@example.com"]


def test_jmap_adresse_nur_mit_https(api):
    r = api.put(
        "/api/posteingang/account", json=ACCOUNT | {"jmap_url": "http://mail.example.com/jmap"}
    )
    assert r.status_code == 422 and "https://" in r.text
    assert setup_account(api, jmap_url="https://mail.example.com/jmap")["jmap_url"] == (
        "https://mail.example.com/jmap"
    )
