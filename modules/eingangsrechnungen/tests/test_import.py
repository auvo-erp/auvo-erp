"""Rechnungsimport über die API: Upload, Entwurf in den Eingangsrechnungen, Dubletten, nicht
erkannte Dateien, Postfach (IMAP nachgebildet), Löschlauf, Rechte, Datenbank."""

import imaplib
import time
import zlib
from decimal import Decimal as D
from email.message import EmailMessage

import pytest
from auvo_erp.testing import CSRF, add_user, assign_role, login, make_app
from fastapi.testclient import TestClient
from import_samples import IBAN, TEXT_INVOICE, cii_xml, make_pdf, ubl_xml
from sqlalchemy import create_engine, text

from auvo_erp_eingangsrechnungen import EingangsrechnungenModul
from auvo_erp_eingangsrechnungen.intake import mailbox
from auvo_erp_eingangsrechnungen.intake import pdf as pdf_module

BASE = "/api/eingangsrechnungen/import/imports"
ER = "/api/eingangsrechnungen/invoices"


def sql(db_url: str, query: str, params: dict | None = None) -> list:
    engine = create_engine(db_url)
    try:
        with engine.begin() as conn:
            conn.execute(
                text("SELECT set_config('app.tenant_id', (SELECT id::text FROM tenants), true)")
            )
            result = conn.execute(text(query), params or {})
            return result.all() if result.returns_rows else []
    finally:
        engine.dispose()


def upload(api, *files: tuple[str, bytes]) -> dict:
    r = api.post(BASE, files=[("files", (n, d, "application/octet-stream")) for n, d in files])
    assert r.status_code == 201, r.text
    return r.json()


def one(api, name: str, data: bytes) -> dict:
    result = upload(api, (name, data))
    assert result["errors"] == [], result
    return result["items"][0]


# ---------- Upload ----------


def test_xrechnung_wird_entwurf(api):
    imp = one(api, "rechnung.xml", cii_xml())
    assert imp["status"] == "imported", imp
    assert imp["format_label"] == "E-Rechnung (CII)"
    assert (imp["supplier_name"], imp["invoice_number"]) == (
        "Papierwerk Muster GmbH",
        "RE-2026-0815",
    )
    assert D(imp["total_gross"]) == D("69.00") and not imp["has_file"] and not imp["can_accept"]

    inv = api.get(f"{ER}/{imp['invoice_id']}").json()
    assert inv["status"] == "draft" and inv["source"] == "rechnungsimport"
    assert inv["supplier_number"] == "RE-2026-0815" and inv["iban"] == IBAN
    assert (inv["skonto_percent"], inv["skonto_days"]) == ("2.00", 14)
    assert D(inv["total_gross"]) == D("69.00") and len(inv["lines"]) == 3
    assert inv["lines"][0]["gtin"] == "4000000000017"
    assert inv["supplier_data"]["vat_id"] == "DE123456789"
    assert [f["filename"] for f in inv["files"]] == ["rechnung.xml"]
    assert "Erkannt: E-Rechnung (CII)" in inv["notes"]

    # dieselbe Datei noch einmal: abgewiesen
    again = upload(api, ("kopie.xml", cii_xml()))
    assert again["items"] == [] and "schon eingelesen" in again["errors"][0]["message"]


def test_lieferant_wird_zugeordnet(api):
    r = api.post(
        "/api/parties",
        json={
            "kind": "company",
            "company_name": "Schrauben Schmidt KG",
            "vat_id": "DE987654321",
            "is_customer": False,
            "is_supplier": True,
        },
    )
    assert r.status_code == 201, r.text
    imp = one(api, "u.xml", ubl_xml())
    inv = api.get(f"{ER}/{imp['invoice_id']}").json()
    assert inv["party_id"] == r.json()["id"]


def test_text_pdf_und_falsche_dateien(api):
    result = upload(
        api,
        ("rechnung.pdf", make_pdf(TEXT_INVOICE)),
        ("bild.png", b"\x89PNG\r\n\x1a\n"),
        ("leer.pdf", b""),
    )
    assert [e["filename"] for e in result["errors"]] == ["bild.png", "leer.pdf"]
    (imp,) = result["items"]
    assert imp["status"] == "imported" and imp["format"] == "pdf_text"
    inv = api.get(f"{ER}/{imp['invoice_id']}").json()
    assert [ln["name"] for ln in inv["lines"]][0] == "Flyer DIN A5, 4/4-farbig"
    assert D(inv["total_gross"]) == D("162.91")


def test_positionen_nicht_erkannt_gibt_summenzeile(api):
    lines = [ln.replace("136,90 €", "150,00 €") for ln in TEXT_INVOICE]
    imp = one(api, "r.pdf", make_pdf(lines))
    assert imp["status"] == "imported" and imp["message"].startswith("Positionen nicht erkannt")
    inv = api.get(f"{ER}/{imp['invoice_id']}").json()
    assert len(inv["lines"]) == 1 and D(inv["total_net"]) == D("150.00")


def test_nicht_erkannt_als_leerer_entwurf(api):
    imp = one(api, "brief.pdf", make_pdf(["Einladung zur Hausmesse", "Viele Grüße"]))
    assert imp["status"] == "unrecognized" and imp["invoice_id"] is None and imp["can_accept"]
    r = api.get(f"{BASE}/{imp['id']}/file")
    assert r.status_code == 200 and r.headers["content-type"] == "application/octet-stream"

    r = api.post(f"{BASE}/{imp['id']}/accept")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "imported"
    inv = api.get(f"{ER}/{r.json()['invoice_id']}").json()
    assert inv["lines"] == [] and len(inv["files"]) == 1


# ---------- Dubletten ----------


def test_dublette_gleiche_nummer_und_betrag(api):
    first = one(api, "a.xml", cii_xml())
    # andere Datei (andere Notiz), gleiche Nummer, gleicher Betrag, gleicher Lieferant
    dup = one(api, "b.xml", cii_xml(note="Zweitschrift"))
    assert dup["status"] == "duplicate" and dup["duplicate_reason"] == "number"
    assert dup["invoice_id"] == first["invoice_id"] and dup["can_accept"]
    # anderer Lieferant mit derselben Nummer: keine Dublette
    other = one(api, "c.xml", cii_xml(note="x", seller="Andere AG", vat_id="DE999999999"))
    assert other["status"] == "imported"

    r = api.post(f"{BASE}/{dup['id']}/accept")
    assert r.json()["status"] == "imported" and r.json()["invoice_id"] != first["invoice_id"]


def test_dublette_gleiche_datei_am_beleg(api):
    first = one(api, "a.xml", cii_xml())
    # Eintrag entfernen, der Beleg bleibt; dieselbe Datei erneut hochladen
    assert api.delete(f"{BASE}/{first['id']}").status_code == 204
    assert api.get(f"{ER}/{first['invoice_id']}").status_code == 200
    dup = one(api, "a.xml", cii_xml())
    assert dup["status"] == "duplicate" and dup["duplicate_reason"] == "file"
    assert dup["invoice_id"] == first["invoice_id"] and not dup["can_accept"]
    assert api.post(f"{BASE}/{dup['id']}/accept").status_code == 409

    # Entwurf gelöscht: erneut versuchen legt ihn neu an
    assert api.delete(f"{ER}/{first['invoice_id']}").status_code in (200, 204)
    r = api.post(f"{BASE}/{dup['id']}/retry")
    assert r.status_code == 200 and r.json()["status"] == "imported", r.text


def test_entwurf_geloescht_datei_erneut_hochladen(api):
    first = one(api, "a.xml", cii_xml())
    assert first["invoice_state"] == "draft" and first["invoice_doc_number"] is None
    # Entwurf in den Eingangsrechnungen gelöscht: der Eintrag zeigt es, kein Link mehr
    assert api.delete(f"{ER}/{first['invoice_id']}").status_code in (200, 204)
    item = api.get(f"{BASE}/{first['id']}").json()
    assert item["invoice_state"] == "deleted" and not item["has_file"]
    # dieselbe Datei erneut: ersetzt den alten Eintrag und legt einen neuen Entwurf an
    again = one(api, "a.xml", cii_xml())
    assert again["status"] == "imported" and again["invoice_state"] == "draft"
    assert again["invoice_id"] != first["invoice_id"]
    assert api.get(f"{BASE}/{first['id']}").status_code == 404
    assert api.get(BASE).json()["total"] == 1


def test_stand_des_belegs(api):
    imp = one(api, "a.xml", cii_xml())
    assert imp["invoice_state"] == "draft"
    r = api.post(f"{ER}/{imp['invoice_id']}/book")
    assert r.status_code == 200, r.text
    item = api.get(f"{BASE}/{imp['id']}").json()
    assert item["invoice_state"] == "booked"
    # gebucht: nicht mehr „Zu prüfen“
    rest = api.get(BASE, params={"status": "open"}).json()
    assert rest["total"] == 0 and rest["counts"]["open"] == 0
    # sondern „Gebucht“
    done = api.get(BASE, params={"status": "booked"}).json()
    assert [i["id"] for i in done["items"]] == [imp["id"]] and done["counts"]["booked"] == 1
    assert item["invoice_doc_number"] == r.json()["number"] and item["invoice_doc_number"]
    r = api.post(f"{ER}/{imp['invoice_id']}/cancel", json={"reason": "Test"})
    assert r.status_code == 200, r.text
    item = api.get(f"{BASE}/{imp['id']}").json()
    assert item["invoice_state"] == "cancelled" and item["invoice_doc_number"]
    # storniert: weder „Zu prüfen“ noch „Gebucht“, nur unter „Alle“
    r = api.get(BASE).json()
    assert (r["counts"]["open"], r["counts"]["booked"], r["total"]) == (0, 0, 1)


def test_liste_filter_und_zaehler(api):
    one(api, "a.xml", cii_xml())
    one(api, "brief.pdf", make_pdf(["Hallo"]))
    r = api.get(BASE).json()
    assert r["total"] == 2
    assert r["counts"] == {"imported": 1, "unrecognized": 1, "open": 2, "booked": 0}
    r = api.get(BASE, params={"status": "unrecognized"}).json()
    assert [i["filename"] for i in r["items"]] == ["brief.pdf"]
    # „Zu prüfen“: was noch Arbeit macht, auch Übernommene mit Entwurf
    r = api.get(BASE, params={"status": "open"}).json()
    assert {i["filename"] for i in r["items"]} == {"a.xml", "brief.pdf"} and r["total"] == 2
    r = api.get(BASE, params={"q": "papierwerk"}).json()
    assert [i["filename"] for i in r["items"]] == ["a.xml"]


# ---------- Postfach ----------


def mail(subject: str, *attachments: tuple[str, bytes, str], message_id: str | None = None):
    msg = EmailMessage()
    msg["From"] = "Papierwerk <rechnung@papierwerk.example.com>"
    msg["To"] = "eingang@example.com"
    msg["Subject"] = subject
    msg["Date"] = "Tue, 03 Nov 2026 10:00:00 +0100"
    msg["Message-ID"] = message_id or f"<{subject.replace(' ', '-')}@example.com>"
    msg.set_content("Anbei die Rechnung.")
    for name, data, ctype in attachments:
        maintype, subtype = ctype.split("/")
        msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=name)
    return msg.as_bytes()


class FakeImap:
    """Nachbildung eines IMAP-Servers mit Ordnern (nur, was mailbox.py braucht)."""

    def __init__(self, mails: list[bytes], move: bool = True):
        self.folders: dict[str, dict[bytes, bytes]] = {
            "INBOX": {str(i + 1).encode(): m for i, m in enumerate(mails)}
        }
        self.capabilities = ("IMAP4REV1", "MOVE") if move else ("IMAP4REV1",)
        self.logins: list[tuple[str, str]] = []
        self.selected = ""
        self.deleted: set[bytes] = set()

    def __call__(self, host, port):
        assert (host, port) == ("imap.example.com", 993)
        return self

    def login(self, user, password):
        if password != "geheim":
            raise imaplib.IMAP4.error("AUTHENTICATIONFAILED")
        self.logins.append((user, password))
        return "OK", [b"ok"]

    def logout(self):
        return "BYE", [b""]

    @staticmethod
    def _name(folder: str) -> str:
        return folder.strip('"')

    def select(self, folder):
        self.selected = self._name(folder)
        return "OK", [str(len(self.folders.get(self.selected, {}))).encode()]

    def create(self, folder):
        name = self._name(folder)
        if name in self.folders:
            return "NO", [b"exists"]
        self.folders[name] = {}
        return "OK", [b""]

    def expunge(self):
        box = self.folders[self.selected]
        for uid in self.deleted:
            box.pop(uid, None)
        self.deleted.clear()
        return "OK", [b""]

    def uid(self, command, *args):
        box = self.folders[self.selected]
        if command == "SEARCH":
            return "OK", [b" ".join(box)]
        uid = args[0]
        if command == "FETCH":
            raw = box[uid]
            if args[1] == "(RFC822.SIZE)":
                return "OK", [b"%s (UID %s RFC822.SIZE %d)" % (uid, uid, len(raw))]
            return "OK", [(b"%s (UID %s BODY[] {%d}" % (uid, uid, len(raw)), raw), b")"]
        if command in ("MOVE", "COPY"):
            target = self._name(args[1])
            self.folders[target][uid] = box[uid]
            if command == "MOVE":
                del box[uid]
            return "OK", [b""]
        if command == "STORE":
            self.deleted.add(uid)
            return "OK", [b""]
        raise AssertionError(command)


SETTINGS = {
    "import_fetch_enabled": True,
    "import_imap_host": "imap.example.com",
    "import_imap_user": "eingang@example.com",
    "import_imap_password": "geheim",
}


@pytest.fixture
def fake(monkeypatch):
    def install(mails, move=True):
        server = FakeImap(mails, move)
        monkeypatch.setattr(mailbox, "connect", server)
        return server

    return install


def configure(api, **values):
    r = api.put("/api/modules/eingangsrechnungen/settings", json={"values": SETTINGS | values})
    assert r.status_code == 200, r.text


def test_postfach_abholen(api, fake):
    pdf = make_pdf(TEXT_INVOICE)
    server = fake(
        [
            mail(
                "Rechnung RE-2026-0815",
                ("re.xml", cii_xml(), "application/xml"),
                ("re.pdf", pdf, "application/pdf"),
            ),
            mail("Newsletter"),
            mail("Gutschrift", ("gs.xml", ubl_xml("GS-1", credit=True), "text/xml")),
        ]
    )
    # ausgeschaltet: nichts passiert
    assert api.post("/api/pruef/postfach").json() == {"result": None}
    configure(api)
    assert api.post("/api/pruef/postfach").json() == {"result": 2}
    assert server.folders["INBOX"] == {}
    assert list(server.folders["Verarbeitet"]) == [b"1", b"3"]
    assert list(server.folders["Ohne Rechnung"]) == [b"2"]

    items = api.get(BASE).json()["items"]
    by_name = {i["filename"]: i for i in items}
    assert set(by_name) == {"re.xml", "gs.xml"}
    re_ = by_name["re.xml"]
    assert re_["source"] == "mail" and re_["mail_subject"] == "Rechnung RE-2026-0815"
    assert re_["status"] == "imported" and re_["attachments"] == []
    inv = api.get(f"{ER}/{re_['invoice_id']}").json()
    # die XRechnung ist das Original, das PDF hängt als Anlage daran
    assert [(f["filename"], f["role"]) for f in inv["files"]] == [
        ("re.xml", "original"),
        ("re.pdf", "attachment"),
    ]
    assert inv["source_ref"] == "<Rechnung-RE-2026-0815@example.com>"
    gs = api.get(f"{ER}/{by_name['gs.xml']['invoice_id']}").json()
    assert gs["kind"] == "credit_note"

    status = api.get("/api/eingangsrechnungen/import/mailbox").json()
    assert status["enabled"] and status["host"] == "imap.example.com"


def test_postfach_ist_wiederholbar_und_kennt_copy(api, fake):
    raw = mail("Rechnung", ("re.xml", cii_xml(), "application/xml"))
    configure(api)
    fake([raw], move=False)
    assert api.post("/api/pruef/postfach").json() == {"result": 1}
    # Verschieben gescheitert, Mail kommt erneut: an der Message-ID erkannt, nur verschoben
    server = fake([raw], move=False)
    assert api.post("/api/pruef/postfach").json() == {"result": 0}
    assert server.folders["INBOX"] == {} and list(server.folders["Verarbeitet"]) == [b"1"]
    assert api.get(BASE).json()["total"] == 1


def test_postfach_falsches_passwort(api, fake):
    configure(api, import_imap_password="falsch")
    fake([mail("Rechnung", ("re.xml", cii_xml(), "application/xml"))])
    with pytest.raises(mailbox.MailboxError, match="Anmeldung"):
        api.post("/api/pruef/postfach")


def test_ordnernamen_fuer_imap():
    assert mailbox.encode_folder("Ohne Rechnung") == '"Ohne Rechnung"'
    assert mailbox.encode_folder("Rückläufer") == '"R&APw-ckl&AOQ-ufer"'
    assert mailbox.encode_folder("A&B") == '"A&-B"'


def test_einstellungen_pruefen(api):
    r = api.put(
        "/api/modules/eingangsrechnungen/settings", json={"values": {"import_fetch_enabled": True}}
    )
    assert r.status_code == 422 and "IMAP-Server" in r.text


# ---------- Löschlauf ----------


def test_loeschlauf_nach_frist(db_url, api):
    old = one(api, "brief.pdf", make_pdf(["Hallo"]))
    one(api, "a.xml", cii_xml())
    sql(
        db_url,
        "UPDATE ei_imports SET created_at = now() - interval '7 months' WHERE id = :id",
        {"id": old["id"]},
    )
    assert api.post("/api/pruef/purge").json() == {"result": 1}
    assert [i["filename"] for i in api.get(BASE).json()["items"]] == ["a.xml"]
    assert (
        sql(db_url, "SELECT count(*) FROM files WHERE id NOT IN (SELECT file_id FROM ei_files)")[0][
            0
        ]
        == 0
    )


# ---------- Rechte ----------


def test_rechte(db_url, tenant_id, api):
    imp = one(api, "brief.pdf", make_pdf(["Hallo"]))
    user = add_user(db_url, tenant_id, "buero@example.com", name="Büro")
    sql(
        db_url,
        "WITH r AS (INSERT INTO roles (id, key, name, description, is_system) "
        "VALUES (gen_random_uuid(), 'import', 'Import', '', false) RETURNING id) "
        "INSERT INTO role_permissions (role_id, permission) "
        "SELECT r.id, p FROM r, unnest(ARRAY['eingangsrechnungen.import.read', "
        "'eingangsrechnungen.import.write']) p",
    )
    assign_role(db_url, tenant_id, user, "import")
    candidates = [("eingangsrechnungen", lambda: EingangsrechnungenModul)]
    with TestClient(make_app(db_url, candidates), headers=CSRF) as c:
        login(c, "buero@example.com")
        assert c.get(BASE).status_code == 200
        # Entwürfe anlegen braucht auch das Recht der Eingangsrechnungen
        r = c.post(f"{BASE}/{imp['id']}/accept")
        assert r.status_code == 403 and "eingangsrechnungen.write" in r.text
        r = c.post(BASE, files=[("files", ("a.xml", cii_xml(), "application/xml"))])
        assert r.status_code == 403
        assert c.delete(f"{BASE}/{imp['id']}").status_code == 204
    with TestClient(make_app(db_url, candidates), headers=CSRF) as c:
        add_user(db_url, tenant_id, "leser@example.com", name="Leser")
        login(c, "leser@example.com")
        assert c.get(BASE).status_code == 403


def test_offene_enden(db_url, api):
    """Alte Entwürfe und ungeklärte Dateien (seit 0.78)."""
    inv = one(api, "rechnung.xml", cii_xml())["invoice_id"]
    imp = one(api, "brief & co.pdf", make_pdf(["Hallo"]))

    def ends() -> dict:
        r = api.get("/api/flow/open-ends", params={"since": "2020-01-01"}).json()
        assert r["failed"] == []
        return {g["key"]: g["docs"] for g in r["groups"]}

    assert ends() == {}
    for table in ("ei_imports", "ei_invoices"):
        sql(db_url, f"UPDATE {table} SET created_at = now() - interval '9 days'")
    found = ends()
    assert [d["id"] for d in found["eingangsrechnungen.draft"]] == [inv]
    [doc] = found["eingangsrechnungen.import"]  # die eingelesene Datei zählt nicht
    assert doc["id"] == imp["id"] and doc["status"] == "Nicht erkannt"
    assert doc["path"] == "/eingangsrechnungen/import?q=brief+%26+co.pdf"
    body = {"rule": "eingangsrechnungen.import", "doc_id": imp["id"]}
    assert api.post("/api/flow/open-ends/hidden", json=body).status_code == 204
    assert list(ends()) == ["eingangsrechnungen.draft"]


# ---------- Datenbank ----------


def test_tabelle_mit_rls(db_url):
    rows = sql(
        db_url,
        "SELECT relrowsecurity AND relforcerowsecurity FROM pg_class "
        "WHERE relname = 'ei_imports' AND relkind = 'r'",
    )
    assert rows == [(True,)]


# ---------- Schutz vor präparierten Dateien und umgeleiteten Zugangsdaten ----------


def test_neuer_imap_server_verlangt_passwort(api):
    configure(api)
    url = "/api/modules/eingangsrechnungen/settings"
    for change in ({"import_imap_host": "boese.example.net"}, {"import_imap_port": 1993}):
        r = api.put(url, json={"values": change})
        assert r.status_code == 422 and "import_imap_password" in r.text, change
    # leeren schickt nichts weg, der nächste Server braucht aber wieder das Passwort
    off = {"import_fetch_enabled": False, "import_imap_host": None}
    assert api.put(url, json={"values": off}).status_code == 200
    r = api.put(url, json={"values": {"import_imap_host": "boese.example.net"}})
    assert r.status_code == 422
    r = api.put(
        url, json={"values": {"import_imap_host": "neu.example.com", "import_imap_password": "x"}}
    )
    assert r.status_code == 200, r.text


def _bomb(chars: int) -> bytes:
    """PDF mit wenigen KB, das beim Lesen sehr viele Zeichen liefert."""
    content = zlib.compress(b"BT /F1 1 Tf " + b"(a) Tj " * chars + b"ET", 9)
    objects = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 600 800]/Contents 4 0 R"
        b"/Resources<</Font<</F1 5 0 R>>>>>>",
        b"<</Length %d/Filter/FlateDecode>>stream\n%s\nendstream" % (len(content), content),
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
    ]
    out, offsets = b"%PDF-1.4\n", []
    for i, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (i, body)
    xref = len(out)
    out += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    return out + b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % xref


def test_aufwendiges_pdf_wird_abgebrochen(api, fake, monkeypatch):
    monkeypatch.setattr(pdf_module, "TIMEOUT", 3)
    data = _bomb(1_000_000)
    assert len(data) < 20_000
    good = make_pdf(TEXT_INVOICE)
    fake(
        [
            mail("Bombe", ("bombe.pdf", data, "application/pdf")),
            mail("Echt", ("re.pdf", good, "application/pdf")),
        ]
    )
    configure(api)
    start = time.monotonic()
    assert api.post("/api/pruef/postfach").json() == {"result": 2}
    assert time.monotonic() - start < 30
    items = {
        x["filename"]: x for x in api.get("/api/eingangsrechnungen/import/imports").json()["items"]
    }
    assert items["bombe.pdf"]["status"] == "unrecognized"
    assert "zu aufwendig" in items["bombe.pdf"]["message"]
    assert items["re.pdf"]["status"] == "imported"  # die nächste Mail kommt trotzdem an


def test_zeit_je_mail_begrenzt(api, fake, monkeypatch):
    monkeypatch.setattr(mailbox, "MAIL_BUDGET", -1)
    fake([mail("Viele", ("re.pdf", make_pdf(TEXT_INVOICE), "application/pdf"))])
    configure(api)
    assert api.post("/api/pruef/postfach").json() == {"result": 1}
    item = api.get("/api/eingangsrechnungen/import/imports").json()["items"][0]
    assert item["status"] == "error" and "Nicht ausgewertet" in item["message"]
    r = api.post(f"/api/eingangsrechnungen/import/imports/{item['id']}/retry")
    assert r.status_code == 200 and r.json()["status"] == "imported"
