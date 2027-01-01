"""E-Rechnung beim Festschreiben gegen die Testdatenbank: Format aus Rechnung, Kunde oder
Einstellung, ZUGFeRD im PDF, XRechnung als Datei, strenge Prüfung, Prüfdienst nicht erreichbar,
Entwurf prüfen, Beispielrechnung (bis 0.10 Modul „erechnung“)."""

import base64
import io
from datetime import date

import facturx
import pytest
from lxml import etree

from auvo_erp_rechnungen.einvoice import validate

COMPANY = {
    "company_name": "Muster Werbetechnik GmbH",
    "street": "Musterweg 1",
    "postal_code": "12345",
    "city": "Musterstadt",
    "email": "rechnung@example.com",
    "phone": "+49 123 4567",
    "vat_id": "DE123456789",
    "tax_number": "12/345/67890",
    "small_business": False,
    "iban": "DE02120300000000202051",
}
FIRMA = {
    "kind": "company",
    "company_name": "Brandt Logistik GmbH",
    "email": "info@brandt.example.com",
    "addresses": [
        {"kind": "billing", "street": "Hafenstraße 3", "postal_code": "20457", "city": "Hamburg"}
    ],
}
LINES = [
    {"kind": "free", "name": "Folierung", "quantity": 3, "unit_price_gross": 119.99},
    {"kind": "free", "name": "Broschüre", "quantity": 1, "unit_price_gross": 12.84, "tax_rate": 7},
]
LEITWEG = "04011000-1234512345-06"
YEAR = date.today().year


def number(n: int) -> str:
    return f"R{YEAR}{n:05}"


@pytest.fixture(autouse=True)
def company(api):
    assert api.put("/api/company", json=COMPANY).status_code == 200


def settings(api, **values):
    """Einstellungen der E-Rechnung (ohne Präfix `einvoice_`); Standardformat hier ZUGFeRD."""
    values = {"default": "zugferd"} | values
    body = {"values": {f"einvoice_{k}": v for k, v in values.items()}}
    r = api.put("/api/modules/rechnungen/settings", json=body)
    assert r.status_code == 200, r.text


def party(api, **values) -> dict:
    r = api.post("/api/parties", json=FIRMA | values)
    assert r.status_code == 201, r.text
    return r.json()


def draft(api, p: dict, **values) -> dict:
    r = api.post("/api/rechnungen/invoices", json={"party_id": p["id"], "lines": LINES} | values)
    assert r.status_code == 201, r.text
    return r.json()


def finalize(api, inv: dict):
    return api.post(f"/api/rechnungen/invoices/{inv['id']}/finalize")


def file_of(api, inv: dict, role: str) -> bytes:
    (f,) = [f for f in inv["files"] if f["role"] == role]
    r = api.get(f"/api/rechnungen/invoices/{inv['id']}/files/{f['id']}")
    assert r.status_code == 200
    return r.content


def test_zugferd_im_pdf(api, kosit):
    inv = draft(api, party(api, invoice_format="zugferd"))
    r = finalize(api, inv)
    assert r.status_code == 200, r.text
    inv = r.json()
    pdf = api.get(f"/api/rechnungen/invoices/{inv['id']}/pdf").content
    name, xml = facturx.get_xml_from_pdf(io.BytesIO(pdf), check_xsd=False)
    assert name == "factur-x.xml"
    root = etree.fromstring(xml)
    assert root.findtext(".//{*}ExchangedDocument/{*}ID") == number(1)
    assert {f["role"]: f["send"] for f in inv["files"]} == {"report": False}
    report = file_of(api, inv, "report")
    assert b"<rep:accept" in report
    assert [f["label"] for f in inv["files"]] == ["Prüfbericht (KoSIT)"]


def test_xrechnung_als_datei_und_storno(api, kosit):
    settings(api, contact_name="Erika Muster")
    p = party(api, invoice_format="xrechnung", leitweg_id=LEITWEG)
    inv = finalize(api, draft(api, p)).json()
    files = {f["role"]: f for f in inv["files"]}
    assert files["einvoice"]["send"] and files["einvoice"]["label"] == "XRechnung (XML)"
    xml = file_of(api, inv, "einvoice")
    assert etree.fromstring(xml).findtext(".//{*}BuyerReference") == LEITWEG
    assert validate.check_schema(xml) == []
    # das PDF bleibt ohne eingebettetes XML
    pdf = api.get(f"/api/rechnungen/invoices/{inv['id']}/pdf").content
    assert facturx.get_xml_from_pdf(io.BytesIO(pdf), check_xsd=False) == (False, False)

    r = api.post(f"/api/rechnungen/invoices/{inv['id']}/cancel")
    assert r.status_code == 201, r.text
    storno = r.json()
    xml = file_of(api, storno, "einvoice")
    root = etree.fromstring(xml)
    assert root.findtext(".//{*}ExchangedDocument/{*}TypeCode") == "381"
    assert root.findtext(".//{*}InvoiceReferencedDocument/{*}IssuerAssignedID") == number(1)


def test_pflichtangaben_verhindern_festschreiben_ohne_nummer(api, kosit):
    p = party(api, invoice_format="xrechnung")  # ohne Leitweg-ID und Ansprechpartner
    inv = draft(api, p)
    r = finalize(api, inv)
    assert r.status_code == 422
    assert "Ansprechpartner fehlt" in r.json()["detail"]
    assert "BT-10" in r.json()["detail"]
    # „Nur PDF“ an der Rechnung schaltet die E-Rechnung für diese Rechnung ab
    api.patch(f"/api/rechnungen/invoices/{inv['id']}", json={"einvoice_format": "pdf"})
    done = finalize(api, inv).json()
    assert done["number"] == number(1) and done["files"] == []


def test_entwurf_pruefen(api, kosit):
    p = party(api, invoice_format="xrechnung")
    inv = draft(api, p, customer_reference="Bestellung 7", leitweg_id="991-12345-06")
    r = api.post(f"/api/rechnungen/invoices/{inv['id']}/einvoice-check")
    assert r.status_code == 200, r.text
    (result,) = r.json()
    assert result["summary"] == "XRechnung 3.0.2 (CII)"
    assert any("991-12345-06" in e for e in result["errors"])

    settings(api, contact_name="Erika Muster")
    api.patch(f"/api/rechnungen/invoices/{inv['id']}", json={"leitweg_id": None})
    (result,) = api.post(f"/api/rechnungen/invoices/{inv['id']}/einvoice-check").json()
    assert result["errors"] == []


def test_strenge_pruefung_und_regelverstoss(api, kosit, monkeypatch):
    real = validate.kosit

    async def with_rule_error(xml):
        report = await real(xml)
        return validate.Report(
            accepted=False,
            format_errors=(),
            rule_errors=("[BR-TEST] erfundener Verstoß",),
            warnings=(),
            engine=report.engine,
            raw=report.raw,
        )

    monkeypatch.setattr(validate, "kosit", with_rule_error)
    p = party(api, invoice_format="zugferd")
    inv = draft(api, p)
    r = finalize(api, inv)
    assert r.status_code == 422 and "BR-TEST" in r.json()["detail"]
    assert api.get(f"/api/rechnungen/invoices/{inv['id']}").json()["number"] is None

    settings(api, strict=False)
    (result,) = api.post(f"/api/rechnungen/invoices/{inv['id']}/einvoice-check").json()
    assert result["errors"] == [] and "BR-TEST" in result["warnings"][0]
    done = finalize(api, inv).json()
    assert done["number"] == number(1)
    assert [f["label"] for f in done["files"]] == ["Prüfbericht (KoSIT, mit Verstößen)"]


def test_pruefdienst_nicht_erreichbar(api, monkeypatch):
    monkeypatch.setenv("AUVO_ERECHNUNG_KOSIT_URL", "http://127.0.0.1:9/")
    p = party(api, invoice_format="zugferd")
    inv = draft(api, p)
    r = finalize(api, inv)
    assert r.status_code == 422 and "Prüfdienst nicht erreichbar" in r.json()["detail"]

    settings(api, strict=False)
    done = finalize(api, inv).json()
    assert done["number"] == number(1) and done["files"] == []  # ungeprüft, ohne Bericht
    pdf = api.get(f"/api/rechnungen/invoices/{done['id']}/pdf").content
    assert facturx.get_xml_from_pdf(io.BytesIO(pdf), check_xsd=False)[0] == "factur-x.xml"


def test_nur_pdf_ohne_haken(api, monkeypatch):
    monkeypatch.setenv("AUVO_ERECHNUNG_KOSIT_URL", "http://127.0.0.1:9/")
    inv = draft(api, party(api, invoice_format="pdf"))  # Kunde mit „Nur PDF“
    r = api.post(f"/api/rechnungen/invoices/{inv['id']}/einvoice-check")
    assert r.json() == [{"errors": [], "warnings": [], "summary": "Nur PDF (keine E-Rechnung)"}]
    assert finalize(api, inv).json()["files"] == []


def test_stand_und_beispielrechnung(api, kosit):
    r = api.get("/api/rechnungen/einvoice/status")
    assert r.status_code == 200
    assert r.json()["validator"] == "KoSIT Validator 1.6.3" and r.json()["strict"] is True

    r = api.post("/api/rechnungen/einvoice/sample", json={"format": "zugferd"})
    assert r.status_code == 200, r.text
    assert r.json()["errors"] == []
    xml = base64.b64decode(r.json()["xml_base64"])
    assert (
        etree.fromstring(xml).findtext(".//{*}SellerTradeParty/{*}Name") == COMPANY["company_name"]
    )

    r = api.post("/api/rechnungen/einvoice/sample", json={"format": "xrechnung"})
    assert any("Ansprechpartner fehlt" in e for e in r.json()["errors"])
    settings(api, contact_name="Erika Muster")
    r = api.post("/api/rechnungen/einvoice/sample", json={"format": "xrechnung"})
    assert r.json()["errors"] == [], r.json()


def test_standard_aus_den_einstellungen(api, kosit):
    """Kunde „Standard“: Format aus den Einstellungen der Rechnungen (Standard ZUGFeRD)."""
    p = party(api)
    assert p["invoice_format"] == "standard"
    inv = draft(api, p)
    (result,) = api.post(f"/api/rechnungen/invoices/{inv['id']}/einvoice-check").json()
    assert result["summary"] == "Nur PDF (keine E-Rechnung)"  # Testmandant: „Nur PDF“

    settings(api)  # Standard ZUGFeRD
    assert api.get("/api/rechnungen/einvoice/status").json()["default_format"] == "zugferd"
    (result,) = api.post(f"/api/rechnungen/invoices/{inv['id']}/einvoice-check").json()
    assert result["summary"] == "ZUGFeRD 2.5 (Profil EN 16931)"
    done = finalize(api, inv).json()
    pdf = api.get(f"/api/rechnungen/invoices/{done['id']}/pdf").content
    assert facturx.get_xml_from_pdf(io.BytesIO(pdf), check_xsd=False)[0] == "factur-x.xml"

    # „Nur PDF“ beim Kunden bleibt eine bewusste Wahl
    inv = draft(api, party(api, invoice_format="pdf"))
    (result,) = api.post(f"/api/rechnungen/invoices/{inv['id']}/einvoice-check").json()
    assert result["summary"] == "Nur PDF (keine E-Rechnung)"


def test_fehler_stoppen_auch_ohne_pflicht(api, kosit):
    """Privatkunde, Standard ZUGFeRD: Fehler in der E-Rechnung stoppen das Festschreiben, auch
    wo keine E-Rechnung vorgeschrieben ist (entschieden 12.12.2026); „Nur PDF“ hilft."""
    settings(api)
    assert api.put("/api/company", json=COMPANY | {"iban": None}).status_code == 200
    p = party(
        api,
        kind="person",
        company_name=None,
        first_name="Anna",
        last_name="Meier",
        addresses=[],
    )
    inv = draft(api, p)
    r = finalize(api, inv)
    assert r.status_code == 422, r.text
    assert api.get(f"/api/rechnungen/invoices/{inv['id']}").json()["number"] is None
    api.patch(f"/api/rechnungen/invoices/{inv['id']}", json={"einvoice_format": "pdf"})
    assert finalize(api, inv).status_code == 200
