"""Umsatzsteuer, die nicht auf dem Beleg steht (seit 0.97): Angabe je Position, Vorschlag,
Änderung nach dem Buchen, Erkennung beim Import."""

import psycopg
import pytest
from import_samples import cii_xml, make_pdf
from sqlalchemy import exc
from test_eingangsrechnungen import BASE, PDF, sql, supplier, upload

from auvo_erp_eingangsrechnungen.intake.extract import extract


def line(name="Paketmarken", price="100.00", rate=0, **more):
    return {"name": name, "quantity": "1", "unit_price": price, "tax_rate": rate} | more


def draft(api, party, lines, number="A-1"):
    data = {
        "party_id": party["id"] if party else None,
        "invoice_date": "2026-11-03",
        "supplier_number": number,
        "lines": lines,
    }
    r = api.post(BASE, json=data)
    assert r.status_code == 201, r.text
    return r.json()


def book(api, inv):
    assert upload(api, inv, PDF + inv["id"].encode()).status_code == 201
    r = api.post(f"{BASE}/{inv['id']}/book")
    assert r.status_code == 200, r.text
    return r.json()


def cases(inv):
    return [(ln["tax_case"], ln["case_rate"]) for ln in inv["lines"]]


def dutch(api):
    return supplier(api, company_name="Versand B.V.", vat_id="NL123456789B01")


def test_angabe_vorschlag_und_lernen(api):
    p = dutch(api)
    inv = draft(api, p, [line(), line("Buch", tax_case="eu_goods", case_rate=7)])
    assert cases(inv) == [(None, None), ("eu_goods", "7.00")]
    s = inv["tax_case_suggestion"]
    assert (s["tax_case"], s["case_rate"]) == ("eu_service", "19") and "(NL)" in s["reason"]
    assert any("Lieferant im Ausland" in w for w in inv["warnings"])
    assert any("schuldest du selbst" in w for w in inv["warnings"])

    inv = draft(api, p, [line(tax_case="eu_goods", case_rate=7)], "A-2")
    assert inv["tax_case_suggestion"] is None
    # Betrag und Zahlung bleiben netto
    booked = book(api, inv)
    assert (booked["total_gross"], booked["total_vat"]) == ("100.00", "0.00")
    s = draft(api, p, [line()], "A-3")["tax_case_suggestion"]
    assert (s["tax_case"], s["case_rate"]) == ("eu_goods", "7.00")
    assert booked["number"] in s["reason"]


def test_pruefungen(api):
    p = supplier(api)
    for bad in (
        line(rate=19, tax_case="domestic"),
        line(tax_case="unbekannt"),
        line(tax_case="domestic", case_rate=16),
    ):
        r = api.post(BASE, json={"party_id": p["id"], "lines": [bad]})
        assert r.status_code == 422
    # Satz fehlt: 19 %; ohne Steuerschuld kein Satz; Inland: kein Vorschlag, kein Hinweis
    inv = draft(api, p, [line(tax_case="domestic"), line(tax_case="none", case_rate=7), line()])
    assert cases(inv) == [("domestic", "19.00"), ("none", None), (None, None)]
    assert inv["tax_case_suggestion"] is None
    assert not any("Ausland" in w for w in inv["warnings"])


def test_nach_dem_buchen_aenderbar(api, db_url):
    inv = book(api, draft(api, dutch(api), [line(), line("Karton", rate=19)]))
    url = f"{BASE}/{inv['id']}/tax-cases"

    def put(**change):
        return api.put(url, json={"lines": [change]})

    r = put(position=1, tax_case="eu_service")
    assert r.status_code == 200, r.text
    assert cases(r.json()) == [("eu_service", "19.00"), (None, None)]
    assert put(position=2, tax_case="eu_service").status_code == 422
    assert put(position=9, tax_case="none").status_code == 422
    log = api.get("/api/audit", params={"entity_type": "eingangsrechnungen.invoice"}).json()
    entries = log["items"] if isinstance(log, dict) else log
    assert any(
        "Position 1: keine Angabe → Leistung aus der EU 19 %" in e["summary"] for e in entries
    )
    assert cases(put(position=1, tax_case=None).json())[0] == (None, None)

    # an der API vorbei: Beträge weiter geschützt, Satz nur mit Steuerschuld
    for change in ("tax_case = 'none', amount = 1", "case_rate = 19"):
        with pytest.raises(exc.DBAPIError):
            sql(db_url, f"UPDATE ei_lines SET {change} WHERE position = 1")
    with pytest.raises(exc.DBAPIError) as caught:
        sql(db_url, "UPDATE ei_lines SET amount = 1 WHERE position = 1")
    assert isinstance(caught.value.orig, psycopg.errors.RaiseException)

    api.post(f"{BASE}/{inv['id']}/cancel", json={"reason": "Doppelt erfasst"})
    assert put(position=1, tax_case="none").status_code == 409
    d = draft(api, None, [line()], "A-9")
    r = api.put(f"{BASE}/{d['id']}/tax-cases", json={"lines": [{"position": 1, "tax_case": None}]})
    assert r.status_code == 409


def reverse_xml(category: str, vat_id: str) -> bytes:
    xml = cii_xml(vat_id=vat_id).decode()
    xml = xml.replace("CategoryCode>S<", f"CategoryCode>{category}<")
    for rate in ("19", "7"):
        xml = xml.replace(f"RateApplicablePercent>{rate}<", "RateApplicablePercent>0<")
    return xml.encode()


@pytest.mark.parametrize(
    ("category", "vat_id", "expected"),
    [
        ("AE", "NL123456789B01", "eu_service"),
        ("AE", "DE123456789", "domestic"),
        ("K", "ATU12345678", "eu_goods"),
        ("E", "DE123456789", None),
    ],
)
def test_erkennung_e_rechnung(category, vat_id, expected):
    ex = extract(reverse_xml(category, vat_id), "x.xml")
    assert {ln.tax_case for ln in ex.lines} == {expected}


@pytest.mark.parametrize(
    ("vat_id", "text", "expected"),
    [
        ("NL123456789B01", "VAT reverse charged: Reverse Charge", "eu_service"),
        ("DE123456789", "Steuerschuldnerschaft des Leistungsempfängers", "domestic"),
        ("ATU12345678", "Steuerfreie innergemeinschaftliche Lieferung", "eu_goods"),
        ("", "Reverse Charge", None),
        ("NL123456789B01", "Vielen Dank", None),
    ],
)
def test_erkennung_text_pdf(vat_id, text, expected):
    pdf = make_pdf(
        [
            "Muster Versand",
            f"USt-IdNr.: {vat_id}" if vat_id else "",
            "Rechnung Nr. 2026-44",
            "Rechnungsdatum: 03.11.2026",
            "Nettobetrag 100,00 EUR",
            "Gesamtbetrag 100,00 EUR",
            text,
        ]
    )
    ex = extract(pdf, "t.pdf")
    assert ex.lines and {ln.tax_case for ln in ex.lines} == {expected}
