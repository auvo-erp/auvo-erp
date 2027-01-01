"""Mahnwesen: Verzugszinsen über Zeiträume, Mahnlauf und Stufen, Mahnsperre, Privatkunden,
Sperre nach dem Ausstellen, Storno, Versand mit Rechnungen, Rechte."""

import json
from datetime import date, timedelta
from decimal import Decimal

import psycopg
import pytest
from auvo_erp.testing import CSRF, add_user, assign_role, login, make_app
from fastapi.testclient import TestClient
from sqlalchemy import exc
from test_rechnungen import (  # noqa: F401 – company: Firmendaten für jeden Test
    _candidates,
    company,
    finalized,
    party,
    sql,
)

from auvo_erp_rechnungen import dunning, service
from auvo_erp_rechnungen.models import Invoice
from auvo_erp_rechnungen.template import dunning_template

PRIVAT = {"kind": "person", "first_name": "Max", "last_name": "Muster", "payment_terms_days": 14}
RATES = [(date(2026, 1, 1), Decimal("1.27")), (date(2026, 7, 1), Decimal("1.52"))]
BASE = "/api/rechnungen"


def proposals(api, on: date) -> list[dict]:
    r = api.get(f"{BASE}/dunning/proposals", params={"on": str(on)})
    assert r.status_code == 200, r.text
    return r.json()


def create(api, invoice_ids: list[str], on: date) -> list[dict]:
    r = api.post(f"{BASE}/dunnings", json={"invoice_ids": invoice_ids, "dunning_date": str(on)})
    assert r.status_code == 201, r.text
    return r.json()


def issue(api, d: dict) -> dict:
    r = api.post(f"{BASE}/dunnings/{d['id']}/issue")
    assert r.status_code == 200, r.text
    return r.json()


def test_zinsen_ueber_zeitraeume_mit_wechselndem_basiszins():
    # 20 Tage: 10 Tage zu 1,27 % + Aufschlag, 10 Tage zu 1,52 % + Aufschlag
    start, end = date(2026, 6, 21), date(2026, 7, 10)
    assert dunning.interest(Decimal(1000), start, end, RATES, consumer=False) == (
        20,
        Decimal("5.70"),  # 1000 · (10,27 % · 10 + 10,52 % · 10) / 365
    )
    assert dunning.interest(Decimal(1000), start, end, RATES, consumer=True) == (
        20,
        Decimal("3.50"),  # 6,27 % und 6,52 %
    )
    assert dunning.interest(Decimal(1000), end, start, RATES, consumer=False) == (0, Decimal(0))
    assert dunning.interest(Decimal(0), start, end, RATES, consumer=False) == (0, Decimal(0))
    with pytest.raises(service.Invalid):
        dunning.interest(Decimal(1000), date(2025, 12, 1), end, RATES, consumer=False)


def test_hinweis_auf_verzug_nur_fuer_privatkunden():
    inv = Invoice(
        kind="invoice",
        due_date=date(2026, 12, 19),
        payment_terms_days=14,
        total_gross=Decimal("119.00"),
        amount_due=Decimal("119.00"),
        small_business=False,
    )
    assert "§ 286 Abs. 3 BGB" in service.payment_text(inv, "R202600001", None, consumer=True)
    assert "§ 286" not in service.payment_text(inv, "R202600001", None)


def test_mahnlauf_stufen_zinsen_und_pauschale(api, db_url):
    p = party(api)
    inv = finalized(api, p)  # 119 €, fällig nach 30 Tagen
    due = date.fromisoformat(inv["due_date"])
    assert proposals(api, due + timedelta(days=6)) == []

    # Stufe 1: Zahlungserinnerung 7 Tage nach Fälligkeit, ohne Zinsen
    d1 = due + timedelta(days=7)
    [group] = proposals(api, d1)
    assert group["level"] == 1 and group["level_name"] == "Zahlungserinnerung"
    assert group["consumer"] is False and group["total"] == "119.00"
    [draft] = create(api, [inv["id"]], d1)
    assert draft["status"] == "draft" and draft["number"] is None
    assert draft["deadline"] == str(d1 + timedelta(days=7))
    assert proposals(api, d1) == []  # steht im Entwurf
    first = issue(api, draft)
    assert first["status"] == "issued" and first["number"].endswith("00001")
    assert len(first["pdf_sha256"]) == 64
    invoice = api.get(f"{BASE}/invoices/{inv['id']}").json()
    assert invoice["dunning_level"] == 1 and invoice["last_dunned_at"] == str(d1)

    # Stufe 2: 14 Tage nach der Erinnerung, Zinsen ab dem Tag nach der ersten Mahnung
    d2 = d1 + timedelta(days=14)
    assert proposals(api, d2 - timedelta(days=1)) == []
    second = issue(api, create(api, [inv["id"]], d2)[0])
    [item] = second["items"]
    assert item["interest_from"] == str(d1 + timedelta(days=1))
    assert item["interest_days"] == 14
    assert item["interest"] == "0.48"  # 119 € · 10,52 % · 14 / 365
    assert second["total"] == "119.48"

    # Stufe 3 mit Gebühr und Pauschale (Firma: § 288 Abs. 5 BGB)
    levels = api.get(f"{BASE}/dunning-levels").json()
    levels[2] |= {"fee": "5.00", "flat_fee": True}
    r = api.put(
        f"{BASE}/dunning-levels", json=[{k: v for k, v in x.items() if k != "id"} for x in levels]
    )
    assert r.status_code == 200, r.text
    d3 = d2 + timedelta(days=14)
    third = issue(api, create(api, [inv["id"]], d3)[0])
    assert third["items"][0]["interest_days"] == 28
    assert third["interest_total"] == "0.96"
    assert third["flat_fee_total"] == "40.00" and third["fee"] == "5.00"
    assert third["total"] == "164.96"
    assert proposals(api, d3 + timedelta(days=365)) == []  # letzte Stufe erreicht

    invoice = api.get(f"{BASE}/invoices/{inv['id']}").json()
    assert [x["level"] for x in invoice["dunnings"]] == [1, 2, 3]

    # ausgestellt: unveränderbar, nur Notizen
    url = f"{BASE}/dunnings/{third['id']}"
    assert api.patch(url, json={"fee": "0"}).status_code == 409
    assert api.patch(url, json={"notes": "telefoniert"}).status_code == 200
    assert api.delete(url).status_code == 409
    assert api.get(f"{url}/preview").status_code == 409
    assert api.get(f"{url}/pdf").status_code == 200
    for query in (
        "UPDATE rechnungen_dunnings SET total = 1",
        "UPDATE rechnungen_dunning_items SET interest = 0",
        "DELETE FROM rechnungen_dunnings",
    ):
        with pytest.raises(exc.DBAPIError) as caught:
            sql(db_url, query)
        assert isinstance(caught.value.orig, psycopg.errors.RaiseException), query

    # Storno: Rechnung fällt auf Stufe 2 zurück
    r = api.post(f"{url}/cancel")
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    invoice = api.get(f"{BASE}/invoices/{inv['id']}").json()
    assert invoice["dunning_level"] == 2 and invoice["last_dunned_at"] == str(d2)
    events = api.get("/api/audit", params={"entity_id": third["id"]}).json()["items"]
    assert {"rechnungen.dunning.issued", "rechnungen.dunning.cancelled"} <= {
        e["action"] for e in events
    }


def test_sammelmahnung_mahnsperre_und_privatkunde(api):
    firma = party(api)
    a, b = finalized(api, firma), finalized(api, firma)
    late = date.fromisoformat(b["due_date"]) + timedelta(days=30)
    [group] = proposals(api, late)
    assert len(group["items"]) == 2 and group["total"] == "238.00"

    # Mahnsperre an der Rechnung
    r = api.put(f"{BASE}/invoices/{a['id']}/dunning-block", json={"reason": "Reklamation"})
    assert r.status_code == 200 and r.json()["dunning_block"] == "Reklamation"
    [group] = proposals(api, late)
    assert [i["invoice_number"] for i in group["items"]] == [b["number"]]
    r = api.post(f"{BASE}/dunnings", json={"invoice_ids": [a["id"]]})
    assert r.status_code == 422 and "Mahnsperre" in r.json()["detail"]
    api.put(f"{BASE}/invoices/{a['id']}/dunning-block", json={"reason": None})
    assert len(proposals(api, late)[0]["items"]) == 2

    # Mahnsperre für den Kunden über das eigene Feld „mahnsperre“
    r = api.post(
        "/api/fields",
        json={
            "entity": "party",
            "key": "mahnsperre",
            "label": "Nicht mahnen",
            "field_type": "boolean",
        },
    )
    assert r.status_code == 201, r.text
    api.patch(f"/api/parties/{firma['id']}", json={"custom": {"mahnsperre": True}})
    assert proposals(api, late) == []
    api.patch(f"/api/parties/{firma['id']}", json={"custom": {"mahnsperre": None}})

    # Privatkunde: 5 Prozentpunkte, keine Pauschale
    privat = party(api, PRIVAT)
    c = finalized(api, privat)
    on = date.fromisoformat(c["due_date"]) + timedelta(days=7)
    issue(api, create(api, [c["id"]], on)[0])
    levels = api.get(f"{BASE}/dunning-levels").json()
    levels[1]["flat_fee"] = True
    api.put(
        f"{BASE}/dunning-levels", json=[{k: v for k, v in x.items() if k != "id"} for x in levels]
    )
    second = create(api, [c["id"]], on + timedelta(days=14))[0]
    assert second["consumer"] is True
    assert second["flat_fee_total"] == "0.00"
    assert second["items"][0]["interest"] == "0.30"  # 119 € · 6,52 % · 14 / 365


def test_mahnstufen_pruefen(api):
    levels = api.get(f"{BASE}/dunning-levels").json()
    assert [x["name"] for x in levels] == ["Zahlungserinnerung", "1. Mahnung", "Letzte Mahnung"]
    body = [{k: v for k, v in x.items() if k != "id"} for x in levels]
    r = api.put(f"{BASE}/dunning-levels", json=[body[0], body[2]])
    assert r.status_code == 422  # Lücke
    r = api.put(f"{BASE}/dunning-levels", json=body[:2])
    assert r.status_code == 200 and len(r.json()) == 2

    rates = api.get(f"{BASE}/base-rates").json()
    assert [(x["valid_from"], x["rate"]) for x in rates] == [
        ("2026-01-01", "1.27"),
        ("2026-07-01", "1.52"),
    ]
    r = api.post(f"{BASE}/base-rates", json={"valid_from": "2027-01-01", "rate": "1.40"})
    assert r.status_code == 201
    added = r.json()["id"]
    r = api.post(f"{BASE}/base-rates", json={"valid_from": "2027-01-01", "rate": "1.50"})
    assert r.status_code == 409
    assert api.delete(f"{BASE}/base-rates/{added}").status_code == 204
    assert len(api.get(f"{BASE}/base-rates").json()) == 2


def test_versand_mit_rechnungen_im_anhang(api, db_url):
    inv = finalized(api, party(api))
    on = date.fromisoformat(inv["due_date"]) + timedelta(days=7)
    [d] = create(api, [inv["id"]], on)
    r = api.post(
        "/api/mail/accounts",
        json={
            "purpose": "invoice",
            "host": "127.0.0.1",
            "port": 2525,
            "security": "starttls",
            "username": "test",
            "password": "geheim-genug-123",
            "from_name": "Buchhaltung",
            "from_address": "rechnung@example.com",
        },
    )
    assert r.status_code == 201, r.text
    body = {"to": ["jana@brandt.example.com"], "subject": "Zahlungserinnerung", "body": "Hallo"}
    sent = api.post(f"{BASE}/dunnings/{d['id']}/send", json=body)
    assert sent.status_code == 200, sent.text
    assert sent.json()["number"] and sent.json()["sent_at"]
    rows = sql(
        db_url,
        "SELECT f.filename FROM mail_outbox o "
        "JOIN mail_attachments a ON a.mail_id = o.id JOIN files f ON f.id = a.file_id "
        "ORDER BY f.filename",
    )
    assert [r[0] for r in rows] == [
        f"Mahnung_{sent.json()['number']}.pdf",
        f"Rechnung_{inv['number']}.pdf",
    ]


def test_mahnwesen_braucht_eigenes_recht(db_url, tenant_id, api):
    inv = finalized(api, party(api))
    user = add_user(db_url, tenant_id, "leser@example.com", name="Leser")
    assign_role(db_url, tenant_id, user, "readonly")
    with TestClient(make_app(db_url, _candidates()), headers=CSRF) as c:
        login(c, "leser@example.com")
        assert c.get(f"{BASE}/dunnings").status_code == 200
        assert c.get(f"{BASE}/dunning-levels").status_code == 200
        assert c.get(f"{BASE}/dunning/proposals").status_code == 403
        r = c.post(f"{BASE}/dunnings", json={"invoice_ids": [inv["id"]]})
        assert r.status_code == 403
        r = c.put(f"{BASE}/invoices/{inv['id']}/dunning-block", json={"reason": "x"})
        assert r.status_code == 403


def test_mahnvorlage_ohne_unbekannte_platzhalter(api):
    kinds = {k["key"]: k for k in api.get("/api/document-kinds").json()}
    assert kinds["rechnungen.mahnung"]["has_builtin_template"] is True
    r = api.post(
        "/api/document-templates",
        data={"data": json.dumps({"kind": "rechnungen.mahnung", "name": "Mahnung"})},
        files={"file": ("m.odt", dunning_template(), "application/vnd.oasis.opendocument.text")},
    )
    assert r.status_code == 201, r.text
    check = r.json()["check"]
    assert check["unknown"] == [] and check["unknown_blocks"] == []
