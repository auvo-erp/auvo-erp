"""Skonto an Rechnungen und Ausbuchen von Restbeträgen (0.4)."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from test_rechnungen import FIRMA, TODAY, company, draft, finalized, party, sql  # noqa: F401

from auvo_erp_rechnungen import service
from auvo_erp_rechnungen.models import Invoice


def settings(api, **values):
    r = api.put("/api/modules/rechnungen/settings", json={"values": values})
    assert r.status_code == 200, r.text


def test_vorgabe_aus_einstellungen_und_kunde(api):
    # ohne Standard und ohne Kundenangabe: kein Skonto
    p = party(api)
    assert draft(api, p)["skonto_percent"] is None

    # Standard nur gemeinsam
    r = api.put("/api/modules/rechnungen/settings", json={"values": {"skonto_percent": "2"}})
    assert r.status_code == 422 and r.json()["detail"][0]["loc"] == ["body", "values"]
    settings(api, skonto_percent="2", skonto_days=10)
    inv = draft(api, p)
    assert (inv["skonto_percent"], inv["skonto_days"]) == ("2.00", 10)
    assert inv["skonto_amount"] == "2.38"  # 2 % von 119,00
    assert inv["skonto_until"] == str(TODAY + timedelta(days=10))

    # Kunde mit eigenem Skonto geht vor; sofort fällig: kein Skonto
    eigen = party(api, FIRMA | {"skonto_percent": "3", "skonto_days": 7})
    assert draft(api, eigen)["skonto_percent"] == "3.00"
    assert draft(api, p, payment_terms_days=0)["skonto_percent"] is None
    # ausdrücklich ohne
    assert draft(api, p, skonto_percent=None, skonto_days=None)["skonto_percent"] is None

    # Kundenwechsel im Entwurf übernimmt dessen Skonto
    d = draft(api, p)
    r = api.patch(f"/api/rechnungen/invoices/{d['id']}", json={"party_id": eigen["id"]})
    assert r.json()["skonto_percent"] == "3.00"


def test_pruefregeln(api):
    p = party(api)
    d = draft(api, p, payment_terms_days=14)
    url = f"/api/rechnungen/invoices/{d['id']}"
    r = api.patch(url, json={"skonto_percent": "2", "skonto_days": 14})
    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"] == ["body", "skonto_days"]
    assert api.patch(url, json={"skonto_percent": "2"}).status_code == 422
    assert api.patch(url, json={"skonto_percent": "2", "skonto_days": 7}).status_code == 200
    # Zahlungsziel kürzen, Frist passt nicht mehr
    assert api.patch(url, json={"payment_terms_days": 7}).status_code == 422


def test_festgeschrieben_mit_text(api, db_url):
    p = party(api)
    inv = finalized(api, p, skonto_percent="2", skonto_days=10, payment_terms_days=30)
    url = f"/api/rechnungen/invoices/{inv['id']}"
    assert api.patch(url, json={"skonto_percent": None, "skonto_days": None}).status_code == 409
    with pytest.raises(Exception, match="unveränderbar"):
        sql(
            db_url, "UPDATE rechnungen_invoices SET skonto_days = 5 WHERE id = :i", {"i": inv["id"]}
        )


def test_zahlungstext_und_platzhalter():
    inv = Invoice(
        kind="invoice",
        invoice_date=date(2026, 12, 6),
        due_date=date(2027, 1, 5),
        payment_terms_days=30,
        amount_due=Decimal("1190.00"),
        skonto_percent=Decimal("2.00"),
        skonto_days=10,
    )
    assert service.payment_text(inv, "R202600010", None) == (
        "Bitte überweisen Sie den Betrag von 1.190,00 € bis zum 05.01.2027 unter Angabe der "
        "Rechnungsnummer R202600010. Bei Zahlung bis zum 16.12.2026 gewähren wir 2 % Skonto "
        "(23,80 €), Sie überweisen dann 1.166,20 €."
    )
    assert service.skonto_values(inv) == {
        "object_skonto_percent": "2",
        "object_skonto_date": "16.12.2026",
        "object_skonto_amount": "23,80",
        "object_skonto_total": "1.166,20",
    }
    inv.skonto_percent = inv.skonto_days = None
    assert service.skonto_values(inv)["object_skonto_amount"] == ""


def test_rest_ausbuchen(api):
    p = party(api)
    inv = finalized(api, p, skonto_percent="2", skonto_days=10, payment_terms_days=30)
    url = f"/api/rechnungen/invoices/{inv['id']}"

    # Zahlung mit Skontoabzug, Rest gleich als Skonto ausgebucht
    r = api.post(
        f"{url}/payments",
        json={"paid_on": str(TODAY), "amount": "116.62", "write_off_rest": "skonto"},
    )
    assert r.status_code == 201, r.text
    inv = r.json()
    assert inv["status"] == "paid" and inv["paid_amount"] == "119.00"
    [skonto] = [x for x in inv["payments"] if x["method"] == "skonto"]
    assert (skonto["method"], skonto["amount"]) == ("skonto", "2.38")

    # entfernen: wieder teilweise bezahlt, dann von Hand mit anderem Grund
    inv = api.delete(f"{url}/payments/{skonto['id']}").json()
    assert inv["status"] == "partial"
    r = api.post(f"{url}/write-off", json={"reason": "write_off"})
    assert r.status_code == 422 and r.json()["detail"][0]["loc"] == ["body", "note"]
    r = api.post(f"{url}/write-off", json={"reason": "bad_debt", "note": "Insolvenz"})
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "paid"
    assert api.post(f"{url}/write-off", json={"reason": "skonto"}).status_code == 409

    events = [
        e["summary"]
        for e in api.get("/api/audit").json()["items"]
        if e["action"] == "rechnungen.invoice.written_off"
    ]
    assert any("2,38 € ausgebucht (Skonto)" in s for s in events)
    assert any("ausgebucht (Forderungsausfall)" in s for s in events)
