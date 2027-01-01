"""Rechnungen ohne Umsatzsteuer (seit 0.96) über die API: Pflichtangaben, Text auf dem PDF,
Kette Angebot → Auftrag → Abschlag → Schlussrechnung → Storno, Kleinunternehmer."""

from io import BytesIO

import pdfplumber
import pytest
from test_rechnungen import COMPANY, FIRMA, draft, finalized, party

INV = "/api/rechnungen/invoices"
OWN = "DE123456789"
WIEN = FIRMA | {
    "company_name": "Wiener Beispiel GmbH",
    "vat_id": "ATU12345678",
    "addresses": [
        {
            "kind": "billing",
            "street": "Ring 1",
            "postal_code": "1010",
            "city": "Wien",
            "country": "AT",
        }
    ],
}
GOODS = {"kind": "free", "name": "Shirts", "quantity": 2, "unit_price_gross": "119.00"}
SERVICE = {"kind": "free", "name": "Montage", "unit_price_gross": "59.50", "is_service": True}


@pytest.fixture(autouse=True)
def company(api):
    assert api.put("/api/company", json=COMPANY | {"vat_id": OWN}).status_code == 200


def pdf_text(api, url: str) -> str:
    r = api.get(url)
    assert r.status_code == 200, r.text
    with pdfplumber.open(BytesIO(r.content)) as pdf:
        return " ".join((" ".join(p.extract_text() or "" for p in pdf.pages)).split())


def refused(api, inv: dict) -> str:
    r = api.post(f"{INV}/{inv['id']}/finalize")
    assert r.status_code == 422, r.text
    assert api.get(f"{INV}/{inv['id']}").json()["number"] is None
    return str(r.json()["detail"])


def test_eu_rechnung_mit_storno(api):
    p = party(api, WIEN)
    inv = finalized(api, p, lines=[GOODS, SERVICE], tax_case="eu")
    assert (inv["total_gross"], inv["total_net"], inv["total_vat"]) == ("250.00", "250.00", "0.00")
    assert inv["amount_due"] == "250.00"
    assert [x["is_service"] for x in inv["lines"]] == [False, True]
    assert inv["lines"][0]["unit_price_gross"] == "119.0000"  # Preis bleibt mit seinem Satz
    text = pdf_text(api, f"{INV}/{inv['id']}/pdf")
    for part in (
        "innergemeinschaftliche Lieferung",
        "Steuerschuldnerschaft",
        "ATU12345678",
        OWN,
        "Österreich",
    ):
        assert part in text, text
    assert "250,00" in text and "119,00" not in text
    # Korrektur übernimmt den Fall, eine andere Berechnung geht nicht hinaus
    r = api.post(f"{INV}/{inv['id']}/credit-note")
    assert r.status_code == 201, r.text
    credit = r.json()
    assert credit["tax_case"] == "eu"
    assert api.patch(f"{INV}/{credit['id']}", json={"tax_case": None}).status_code == 200
    assert "behandelt die Umsatzsteuer anders" in refused(api, credit)
    assert api.delete(f"{INV}/{credit['id']}").status_code == 204
    # Fassung ist gesperrt, auch der Steuerfall
    assert api.patch(f"{INV}/{inv['id']}", json={"tax_case": None}).status_code == 409
    r = api.post(f"{INV}/{inv['id']}/cancel")
    assert r.status_code == 201, r.text
    storno = r.json()
    assert storno["tax_case"] == "eu" and storno["total_gross"] == "-250.00"
    assert [x["is_service"] for x in storno["lines"]] == [False, True]


def test_pflichtangaben_sperren(api):
    p = party(api, WIEN | {"vat_id": None})
    assert "USt-IdNr. des Kunden fehlt" in refused(api, draft(api, p, tax_case="eu"))
    assert "Grund der Steuerbefreiung" in refused(api, draft(api, p, tax_case="exempt"))
    assert "nicht außerhalb der EU" in refused(api, draft(api, p, tax_case="export"))
    zero = [GOODS | {"tax_rate": 0}]
    assert "Kunde im Ausland" in refused(api, draft(api, p, lines=zero))
    # mit deutscher Umsatzsteuer geht die Rechnung ins Ausland weiter wie bisher
    assert finalized(api, p)["total_vat"] == "19.00"
    inv = finalized(api, p, lines=zero, tax_case="exempt", tax_reason="Steuerfrei nach § 4 UStG")
    assert inv["tax_reason"] == "Steuerfrei nach § 4 UStG"
    assert "Steuerfrei nach § 4 UStG" in pdf_text(api, f"{INV}/{inv['id']}/pdf")
    r = api.post(INV, json={"party_id": p["id"], "tax_case": "sonstwas"})
    assert r.status_code == 422


def test_vorgabe_des_kunden_13b(api):
    p = party(api, FIRMA | {"reverse_charge": True})
    inv = draft(api, p)
    assert inv["tax_case"] == "reverse" and inv["total_gross"] == "100.00"
    assert draft(api, p, tax_case=None)["total_gross"] == "119.00"
    r = api.patch(f"{INV}/{inv['id']}", json={"tax_case": None})
    assert r.json()["tax_case"] is None and r.json()["total_gross"] == "119.00"
    for url in ("/api/angebote/quotes", "/api/auftraege/orders"):
        r = api.post(url, json={"party_id": p["id"], "lines": [GOODS]})
        assert r.status_code == 201, r.text
        assert r.json()["tax_case"] == "reverse" and r.json()["total_gross"] == "200.00"


def test_kette_vom_angebot_bis_zur_schlussrechnung(api):
    p = party(api, WIEN)
    data = {"party_id": p["id"], "lines": [GOODS, SERVICE], "tax_case": "eu"}
    quote = api.post("/api/angebote/quotes", json=data).json()
    url = f"/api/angebote/quotes/{quote['id']}"
    assert api.post(f"{url}/finalize").status_code == 200
    assert "innergemeinschaftliche Lieferung" in pdf_text(api, f"{url}/pdf")
    r = api.post(f"/api/auftraege/orders/from-quote/{quote['id']}")
    assert r.status_code == 201, r.text
    order = r.json()
    assert order["tax_case"] == "eu" and order["total_gross"] == "250.00"
    assert [x["is_service"] for x in order["lines"]] == [False, True]
    assert api.post(f"/api/auftraege/orders/{order['id']}/confirm").status_code == 200

    start = f"{INV}/from-order/{order['id']}"
    r = api.post(start, json={"kind": "advance", "advance_percent": 40})
    assert r.status_code == 201, r.text
    advance = r.json()
    assert advance["tax_case"] == "eu" and advance["total_gross"] == "100.00"
    assert [(x["total_gross"], x["is_service"]) for x in advance["lines"]] == [
        ("80.00", False),
        ("20.00", True),
    ]
    assert api.post(f"{INV}/{advance['id']}/finalize").status_code == 200
    final = api.post(start, json={"kind": "final"}).json()
    assert final["tax_case"] == "eu" and final["amount_due"] == "150.00"
    # Abschlag und Schlussrechnung brauchen denselben Steuerfall
    r = api.patch(f"{INV}/{final['id']}", json={"tax_case": None})
    if r.status_code == 200:
        assert "behandelt die Umsatzsteuer anders" in refused(api, final)
        api.patch(f"{INV}/{final['id']}", json={"tax_case": "eu"})
    else:
        assert "behandelt die Umsatzsteuer anders" in r.text
    r = api.post(f"{INV}/{final['id']}/finalize")
    assert r.status_code == 200, r.text


def test_kleinunternehmer_ohne_steuerfall(api):
    assert api.put("/api/company", json=COMPANY | {"small_business": True}).status_code == 200
    p = party(api, WIEN | {"reverse_charge": True})
    for values in ({}, {"tax_case": "eu"}):
        inv = finalized(api, p, **values)
        assert inv["tax_case"] is None and inv["total_gross"] == "119.00"


def test_korrektur_nach_wechsel_zum_kleinunternehmer(api):
    inv = finalized(api, party(api, WIEN), lines=[GOODS], tax_case="eu")
    assert api.put("/api/company", json=COMPANY | {"small_business": True}).status_code == 200
    credit = api.post(f"{INV}/{inv['id']}/credit-note").json()
    r = api.post(f"{INV}/{credit['id']}/finalize")
    assert r.status_code == 200, r.text
    assert r.json()["tax_case"] == "eu" and r.json()["total_gross"] == "-200.00"


def test_auftrag_aendern_behaelt_ware_und_leistung(api):
    p = party(api, WIEN)
    lines = [{"kind": "heading", "name": "Los 1"}, GOODS, SERVICE]
    r = api.post("/api/auftraege/orders", json={"party_id": p["id"], "lines": lines})
    assert r.status_code == 201, r.text
    order = r.json()
    changed = [ln | {"id": old["id"]} for ln, old in zip(lines, order["lines"], strict=True)]
    url = f"/api/auftraege/orders/{order['id']}"
    r = api.patch(url, json={"lines": changed, "tax_case": "eu"})
    assert r.status_code == 200, r.text
    assert [x["is_service"] for x in r.json()["lines"]] == [False, False, True]
    assert r.json()["total_gross"] == "250.00"


def test_nachweis(api):
    """Steuerfreie Lieferung (seit 0.98): fehlende Nachweise in der Liste, Datei an der Rechnung."""

    def missing() -> list[str]:
        found = api.get(INV, params={"status": "proof"}).json()
        assert found["proofs_missing"] == len(found["items"])
        return [i["id"] for i in found["items"]]

    p = party(api, WIEN)
    before = missing()
    inv = finalized(api, p, lines=[GOODS], tax_case="eu")
    url = f"{INV}/{inv['id']}"
    assert inv["proof_needed"] and inv["proofs"] == []
    assert not finalized(api, p, lines=[SERVICE], tax_case="eu")["proof_needed"]
    assert missing() == [inv["id"], *before]

    pdf = {"file": ("bestätigung.pdf", b"%PDF-1.4 x", "application/pdf")}
    r = api.post(f"{url}/proofs", files=pdf, data={"kind": "entry"})
    assert r.status_code == 201, r.text
    assert api.post(f"{url}/proofs", files=pdf, data={"kind": "entry"}).status_code == 409
    assert api.post(f"{url}/proofs", files=pdf, data={"kind": "x"}).status_code == 422
    empty = {"file": ("leer.pdf", b"", "application/pdf")}
    assert api.post(f"{url}/proofs", files=empty, data={"kind": "entry"}).status_code == 422
    assert [x["filename"] for x in api.get(url).json()["proofs"]] == ["bestätigung.pdf"]
    assert missing() == before
    content = api.get(f"/api/rechnungen/proofs/{r.json()['id']}/content")
    assert content.content == b"%PDF-1.4 x"
    assert content.headers["content-disposition"].startswith("attachment")
    assert api.delete(f"/api/rechnungen/proofs/{r.json()['id']}").status_code == 204
    assert missing() == [inv["id"], *before]
    # storniert: kein Nachweis nötig
    assert api.post(f"{url}/cancel").status_code == 201
    assert missing() == before
    other = draft(api, p, tax_case="eu")
    r = api.post(f"{INV}/{other['id']}/proofs", files=pdf, data={"kind": "entry"})
    assert r.status_code == 409
