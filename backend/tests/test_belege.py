"""Belege: ODT-Renderer, GiroCode, Firmendaten, Dokumentvorlagen, PDF mit LibreOffice."""

import io
import struct
import zipfile
import zlib
from datetime import date, datetime
from decimal import Decimal

import pytest
from conftest import CSRF, add_user, assign_role, login, make_app, settings_for
from fastapi.testclient import TestClient

from auvo_erp.documents import odt
from auvo_erp.documents.default_templates import letter
from auvo_erp.documents.girocode import format_iban, girocode, iban_valid
from auvo_erp.documents.service import format_date, format_money, format_number

IBAN = "DE02120300000000202051"  # Beispiel-IBAN der Bundesbank-Dokumentation
NS = (
    'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
    'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
    'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
    'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" '
    'xmlns:xlink="http://www.w3.org/1999/xlink" '
    'xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0"'
)


def png(width: int, height: int) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(kind + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", crc)

    raw = b"".join(b"\x00" + b"\x00\x00\x00" * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def make_odt(body: str, footer: str = "", thumbnail: bool = True) -> bytes:
    """Kleine ODT-Datei für Tests (Inhalt und Fußzeile in styles.xml)."""
    content = (
        f'<?xml version="1.0" encoding="UTF-8"?><office:document-content {NS}>'
        f"<office:body><office:text>{body}</office:text></office:body>"
        "</office:document-content>"
    )
    styles = (
        f'<?xml version="1.0" encoding="UTF-8"?><office:document-styles {NS}>'
        f"<office:master-styles><text:p>{footer}</text:p></office:master-styles>"
        "</office:document-styles>"
    )
    manifest = (
        '<?xml version="1.0" encoding="UTF-8"?>\n<manifest:manifest '
        'xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0">\n'
        f' <manifest:file-entry manifest:full-path="/" manifest:media-type="{odt.MIMETYPE}"/>\n'
        ' <manifest:file-entry manifest:full-path="Thumbnails/thumbnail.png" '
        'manifest:media-type="image/png"/>\n'
        "</manifest:manifest>"
    )
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr(zipfile.ZipInfo("mimetype"), odt.MIMETYPE, zipfile.ZIP_STORED)
        zf.writestr("content.xml", content)
        zf.writestr("styles.xml", styles)
        zf.writestr("META-INF/manifest.xml", manifest)
        if thumbnail:
            zf.writestr("Thumbnails/thumbnail.png", png(1, 1))
        zf.writestr("Pictures/alt.png", png(1, 1))
    return out.getvalue()


def part(data: bytes, name: str = "content.xml") -> str:
    return zipfile.ZipFile(io.BytesIO(data)).read(name).decode()


ROW = (
    "<table:table><table:table-row>"
    "<table:table-cell><text:p>[!-- BEGIN row.lines --]{line_pos}</text:p></table:table-cell>"
    "<table:table-cell><text:p>{line_qty} × {object_ref}[!-- END row.lines --]</text:p>"
    "</table:table-cell></table:table-row>"
    "<table:table-row><table:table-cell><text:p>Summe {object_total}</text:p></table:table-cell>"
    "</table:table-row></table:table>"
)


# ---------- Renderer ----------


def test_platzhalter_maskiert_mit_umbruch_und_fusszeile():
    data = make_odt(
        "<text:p>{company_name} {unbekannt} {object_text}</text:p>", footer="{mycompany_name}"
    )
    out = odt.render(
        data,
        {
            "company_name": "A & B <GmbH>",
            "object_text": "Zeile 1\nZeile 2\tTab",
            "mycompany_name": "M",
        },
    )
    content = part(out)
    assert "A &amp; B &lt;GmbH&gt;  Zeile 1<text:line-break/>Zeile 2<text:tab/>Tab" in content
    assert "{" not in content  # unbekannte Platzhalter bleiben leer
    assert "<text:p>M</text:p>" in part(out, "styles.xml")
    # mimetype unkomprimiert an erster Stelle, Vorschaubild samt Manifest-Eintrag entfernt
    zf = zipfile.ZipFile(io.BytesIO(out))
    first = zf.infolist()[0]
    assert (first.filename, first.compress_type) == ("mimetype", zipfile.ZIP_STORED)
    assert "Thumbnails/thumbnail.png" not in zf.namelist()
    assert "Thumbnails" not in part(out, "META-INF/manifest.xml")


def test_zeilenschleife_wiederholt_die_tabellenzeile():
    out = odt.render(
        make_odt(ROW),
        {"object_ref": "R1", "object_total": "10,00"},
        {"lines": [{"line_pos": "1", "line_qty": "2"}, {"line_pos": "2", "line_qty": "<3>"}]},
    )
    content = part(out)
    assert content.count("<table:table-row>") == 3
    assert "<text:p>1</text:p>" in content and "<text:p>2 × R1</text:p>" in content
    assert "&lt;3&gt; × R1" in content and "Summe 10,00" in content
    assert "[!--" not in content
    # ohne Zeilen verschwindet die Musterzeile
    assert part(odt.render(make_odt(ROW), {}, {"lines": []})).count("<table:table-row>") == 1


def test_schleife_ausserhalb_einer_tabelle_wiederholt_den_abschnitt():
    body = (
        "<text:p>Vorher</text:p>"
        "[!-- BEGIN row.items --]<text:p>- {item}</text:p>[!-- END row.items --]"
    )
    out = part(odt.render(make_odt(body), {}, {"items": [{"item": "a"}, {"item": "b"}]}))
    assert "<text:p>Vorher</text:p><text:p>- a</text:p><text:p>- b</text:p>" in out


def test_zerteilte_platzhalter_und_marken():
    body = (
        '<text:p>{company_<text:span text:style-name="T1">name</text:span>}</text:p>'
        "<text:p>{company_</text:p>"  # kein Platzhalter: bleibt Text
    )
    content = part(odt.render(make_odt(body), {"company_name": "Muster"}))
    assert "<text:p>Muster" in content and "{company_" in content
    info = odt.inspect_template(make_odt(body))
    assert info.placeholders == {"company_name"}


def test_benannte_bilder_ersetzen_oder_entfernen():
    frame = (
        '<text:p><draw:frame draw:name="{name}" svg:width="4cm" svg:height="1cm">'
        '<draw:image xlink:href="Pictures/alt.png"/></draw:frame></text:p>'
    )
    data = make_odt(frame.replace("{name}", "logo") + frame.replace("{name}", "girocode"))
    info = odt.inspect_template(data)
    assert info.images == {"logo", "girocode"}

    out = odt.render(
        data, {}, images={"logo": odt.Image(png(200, 50), "image/png"), "girocode": None}
    )
    content = part(out)
    assert 'xlink:href="Pictures/auvo_logo.png"' in content
    assert 'svg:height="1.0000cm"' in content  # 4 cm breit, Seitenverhältnis 4:1
    assert "girocode" not in content  # ohne Bild entfällt der Rahmen
    zf = zipfile.ZipFile(io.BytesIO(out))
    assert zf.read("Pictures/auvo_logo.png") == png(200, 50)
    assert 'manifest:full-path="Pictures/auvo_logo.png"' in part(out, "META-INF/manifest.xml")


def test_keine_odt_datei():
    with pytest.raises(odt.TemplateError, match="Keine gültige ODT-Datei"):
        odt.inspect_template(b"kein zip")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("mimetype", "application/vnd.oasis.opendocument.spreadsheet")
    with pytest.raises(odt.TemplateError, match="Keine ODT-Textdatei"):
        odt.inspect_template(buf.getvalue())


def test_mitgelieferte_briefvorlage_kennt_nur_bekannte_platzhalter():
    from auvo_erp.documents.kinds import KINDS

    info = odt.inspect_template(letter())
    assert info.placeholders <= KINDS["letter"].known()
    assert {"company_name", "object_subject", "contact_salutation"} <= info.placeholders
    assert info.images == {"logo"}


# ---------- Formate und GiroCode ----------


def test_formate():
    assert format_money(Decimal("1234.5")) == "1.234,50"
    assert format_money(Decimal("0.005")) == "0,01"
    assert format_money(-1999) == "-1.999,00"
    assert format_number(Decimal("2.000")) == "2"
    assert format_number(Decimal("1.5")) == "1,5"
    assert format_number(1000) == "1.000"
    assert format_date(date(2026, 12, 5)) == "05.12.2026"
    assert format_date(datetime.fromisoformat("2026-12-31T23:30:00+00:00")) == "01.01.2027"


def test_iban():
    assert iban_valid(IBAN) and iban_valid("de02 1203 0000 0000 2020 51")
    assert not iban_valid("DE03120300000000202051")  # Prüfziffer
    assert not iban_valid("DE0212030000000020205")  # Länge
    assert format_iban(IBAN) == "DE02 1203 0000 0000 2020 51"


def test_girocode_inhalt(monkeypatch):
    import segno

    seen = {}
    real = segno.make_qr

    def spy(content, **kw):
        seen["content"], seen["error"] = content, kw.get("error")
        return real(content, **kw)

    monkeypatch.setattr(segno, "make_qr", spy)
    img = girocode(
        name="Muster Werbetechnik",
        iban="de02 1203 0000 0000 2020 51",
        amount=Decimal("123.40"),
        text="R202600195",
        bic="BYLADEM1001",
    )
    assert img.media_type == "image/png" and img.data.startswith(b"\x89PNG")
    content = seen["content"]
    lines = (content.decode() if isinstance(content, bytes) else content).split("\n")
    # Zeichensatz 1 (UTF-8) oder 2 (ISO 8859-1, wählt segno, wenn der Text passt)
    assert lines[:2] == ["BCD", "002"] and lines[2] in ("1", "2")
    assert lines[3:8] == ["SCT", "BYLADEM1001", "Muster Werbetechnik", IBAN, "EUR123.4"]
    assert lines[-1] == "R202600195" and seen["error"] == "m"
    with pytest.raises(ValueError, match="Betrag"):
        girocode(name="X", iban=IBAN, amount=Decimal("0"), text="x")


# ---------- Firmendaten (API) ----------

COMPANY = {
    "company_name": "Muster Werbetechnik",
    "street": "Musterweg 1",
    "postal_code": "12345",
    "city": "Musterstadt",
    "managers": "Max Muster",
    "tax_number": "12/345/67890",
    "vat_id": "de 123 456 789",
    "iban": "de02 1203 0000 0000 2020 51",
    "bic": "byladem1001",
    "bank_name": "Musterbank",
    "small_business": True,
}


def test_firmendaten(api):
    r = api.get("/api/company")
    assert r.status_code == 200 and r.json()["company_name"] is None

    r = api.put("/api/company", json=COMPANY | {"iban": "DE03120300000000202051", "bic": "X"})
    assert r.status_code == 422
    locs = {tuple(e["loc"]): e["msg"] for e in r.json()["detail"]}
    assert "IBAN ungültig" in locs[("body", "iban")] and "BIC ungültig" in locs[("body", "bic")]

    r = api.put("/api/company", json=COMPANY | {"email": "", "register_court": "  "})
    assert r.status_code == 200, r.text
    c = r.json()
    assert (c["iban"], c["bic"], c["vat_id"]) == (IBAN, "BYLADEM1001", "DE123456789")
    assert c["email"] is None and c["register_court"] is None and c["small_business"] is True
    assert c["default_small_business_note"].startswith("Gemäß § 19 UStG")

    api.put("/api/company", json=COMPANY | {"city": "Neustadt"})
    log = api.get("/api/audit", params={"entity_type": "company"}).json()["items"]
    assert [e["action"] for e in log] == ["company.updated", "company.created"]
    assert log[0]["changes"]["city"] == ["Musterstadt", "Neustadt"]


def test_logo(api):
    r = api.put("/api/company/logo", files={"file": ("logo.gif", b"GIF89a....", "image/gif")})
    assert r.status_code == 422 and "PNG oder JPEG" in r.json()["detail"][0]["msg"]
    r = api.put("/api/company/logo", files={"file": ("logo.png", png(20, 10), "image/png")})
    assert r.status_code == 200 and r.json()["has_logo"] is True
    r = api.get("/api/company/logo")
    assert r.content == png(20, 10)
    assert r.headers["content-type"] == "application/octet-stream"
    # Austausch löscht die alte Datei
    api.put("/api/company/logo", files={"file": ("neu.png", png(2, 2), "image/png")})
    assert api.get("/api/company/logo").content == png(2, 2)
    assert api.delete("/api/company/logo").json()["has_logo"] is False
    assert api.get("/api/company/logo").status_code == 404


def test_nur_mit_recht(db_url, tenant_id):
    uid = add_user(db_url, tenant_id, "buero@example.com", password="Ein-sicheres-Passwort-42")
    assign_role(db_url, tenant_id, uid, "office")
    with TestClient(make_app(db_url), headers=CSRF) as c:
        login(c, "buero@example.com", "Ein-sicheres-Passwort-42")
        assert c.get("/api/company").status_code == 403
        assert c.get("/api/document-templates").status_code == 403
        assert c.post("/api/document-kinds/letter/preview").status_code == 403


# ---------- Vorlagen ----------


def upload(client, content: bytes, **meta):
    import json

    data = {"kind": "letter", "name": "Brief"} | meta
    return client.post(
        "/api/document-templates",
        data={"data": json.dumps(data)},
        files={"file": ("brief.odt", content, odt.MIMETYPE)},
    )


def test_vorlagen_hochladen_pruefen_und_standard(api):
    kinds = {k["key"]: k for k in api.get("/api/document-kinds").json()}
    assert kinds["letter"]["label"] == "Brief an Kunden"
    assert {"object_subject", "mycompany_vat_note"} <= {
        v["name"] for v in kinds["letter"]["variables"]
    }
    builtin = api.get("/api/document-kinds/letter/builtin-template")
    assert builtin.status_code == 200 and builtin.content.startswith(b"PK")

    own = make_odt(ROW + "<text:p>{company_name} {kunde}</text:p>")
    r = upload(api, own, is_default=True)
    assert r.status_code == 201, r.text
    first = r.json()
    assert first["check"]["unknown"] == ["kunde", "object_total"]
    assert first["check"]["unknown_blocks"] == ["lines"]
    assert first["is_default"] is True

    second = upload(api, builtin.content, name="Neu", is_default=True).json()
    assert second["check"]["unknown"] == [] and second["check"]["images"] == ["logo"]
    listed = {t["name"]: t["is_default"] for t in api.get("/api/document-templates").json()}
    assert listed == {"Brief": False, "Neu": True}

    # archivierte Vorlage kann nicht Standard sein
    r = api.patch(f"/api/document-templates/{second['id']}", json={"archived": True})
    assert r.json()["is_default"] is False and r.json()["archived"] is True
    r = api.patch(f"/api/document-templates/{second['id']}", json={"is_default": True})
    assert r.status_code == 409
    assert [t["name"] for t in api.get("/api/document-templates?archived=true").json()] == ["Neu"]

    assert api.get(f"/api/document-templates/{first['id']}/file").content == own
    r = upload(api, b"kein odt")
    assert r.status_code == 422 and r.json()["detail"][0]["loc"] == ["body", "file"]
    r = upload(api, make_odt(""), kind="gibtsnicht")
    assert r.json()["detail"][0]["loc"] == ["body", "kind"]
    r = upload(api, make_odt(""), name=" ")
    assert r.json()["detail"][0]["msg"] == "Name fehlt"


# ---------- Beleg erzeugen (Kern-Schnittstelle) und PDF ----------


def _render(db_url, tenant_id, **kw) -> bytes:
    import asyncio

    from auvo_erp import core_api
    from auvo_erp.db import make_engine, make_sessionmaker
    from auvo_erp.tenants import set_tenant_now

    async def go():
        engine = make_engine(db_url)
        try:
            async with make_sessionmaker(engine)() as session:
                await set_tenant_now(session, tenant_id)
                return await core_api.render_document(
                    session, settings_for(db_url), kind="letter", **kw
                )
        finally:
            await engine.dispose()

    return asyncio.run(go())


def test_beleg_mit_kunde_bearbeiter_und_girocode(api, db_url, tenant_id, admin_id):
    api.put("/api/company", json=COMPANY)
    party = api.post(
        "/api/parties",
        json={
            "kind": "company",
            "company_name": "Kunde & Co",
            "addresses": [
                {"kind": "billing", "street": "Weg 2", "postal_code": "54321", "city": "Berlin"}
            ],
            "contacts": [
                {
                    "salutation": "Frau",
                    "first_name": "Eva",
                    "last_name": "Meier",
                    "is_primary": True,
                }
            ],
        },
    ).json()
    filled = _render(
        db_url,
        tenant_id,
        values={
            "object_subject": "Ihr Auftrag",
            "object_date": "05.12.2026",
            "object_text": "Hallo",
        },
        party_id=party["id"],
        user_id=admin_id,
        payment=(Decimal("10.00"), "R1"),
        pdf=False,
    )
    content = part(filled)
    for text in (
        "Kunde &amp; Co",
        "Eva Meier",
        "Weg 2",
        "54321 Berlin",
        "Sehr geehrte Frau Meier,",
        "Ihr Auftrag",
        "Musterstadt, 05.12.2026",
        "Admin",
    ):
        assert text in content, text
    footer = part(filled, "styles.xml")
    assert "IBAN DE02 1203 0000 0000 2020 51" in footer and "St.-Nr. 12/345/67890" in footer
    # Briefvorlage hat keinen GiroCode-Rahmen, Logo fehlt: Rahmen entfernt
    assert "draw:frame" not in content


def test_pdf_vorschau_mit_libreoffice(api):
    api.put("/api/company", json=COMPANY)
    api.put("/api/company/logo", files={"file": ("logo.png", png(40, 10), "image/png")})
    r = api.post("/api/document-kinds/letter/preview")
    assert r.status_code == 200, r.text
    assert r.content.startswith(b"%PDF-")
    assert b"pdfaid:part" in r.content  # PDF/A
    assert r.headers["content-type"] == "application/octet-stream"
    assert api.post("/api/document-kinds/gibtsnicht/preview").status_code == 404


def test_modul_meldet_belegart_an(db_url, admin_id, tmp_path):
    from auvo_erp.modules import AuvoModule, ModuleContext, ModuleManifest

    path = tmp_path / "rechnung.odt"
    path.write_bytes(make_odt(ROW))

    class Modul(AuvoModule):
        manifest = ModuleManifest(id="beispiel", name="Beispiel", version="0.1.0")

        def register(self, ctx: ModuleContext) -> None:
            ctx.add_document_kind(
                "rechnung",
                "Rechnung",
                variables={"object_ref": "Rechnungsnummer", "object_total": "Summe"},
                rows={"lines": {"line_pos": "Position", "line_qty": "Menge"}},
                default_template=path,
            )
            # bevorzugt: Vorlage im Code erzeugt
            ctx.add_document_kind("angebot", "Angebot", default_template=lambda: make_odt(ROW))

    app = make_app(db_url, [("beispiel", lambda: Modul)])
    with TestClient(app, headers=CSRF) as c:
        login(c)
        kinds = {k["key"]: k for k in c.get("/api/document-kinds").json()}
        kind = kinds["beispiel.rechnung"]
        assert kind["has_builtin_template"] is True
        assert [v["name"] for v in kind["rows"]["lines"]] == ["line_pos", "line_qty"]
        r = upload(c, make_odt(ROW), kind="beispiel.rechnung")
        assert r.json()["check"]["unknown"] == [] and r.json()["check"]["unknown_blocks"] == []
        assert kinds["beispiel.angebot"]["has_builtin_template"] is True
        built = c.get("/api/document-kinds/beispiel.angebot/builtin-template")
        assert built.status_code == 200 and built.content.startswith(b"PK")
