"""Rechnungen 0.10: Auswertungen für die Widgets auf dem Dashboard."""

from datetime import date, timedelta

from auvo_erp.testing import CSRF, add_user, login, make_app
from fastapi.testclient import TestClient
from test_rechnungen import (  # noqa: F401 – company: Firmendaten (autouse)
    FIRMA,
    TODAY,
    YEAR,
    _candidates,
    company,
    confirmed_order,
    draft,
    finalized,
    party,
)

from auvo_erp_rechnungen import service

BASE = "/api/rechnungen/dashboard"


def test_zeitraeume():
    on = date(2026, 5, 20)
    assert service.period_range("month", on) == (date(2026, 5, 1), on)
    assert service.period_range("quarter", on) == (date(2026, 4, 1), on)
    assert service.period_range("year", on) == (date(2026, 1, 1), on)
    assert service.period_range("12m", on) == (date(2025, 6, 1), on)
    assert service.period_range("quarter", date(2026, 12, 31))[0] == date(2026, 10, 1)
    assert service.period_range("12m", date(2026, 1, 31))[0] == date(2025, 2, 1)
    assert service.months_between(date(2025, 11, 1), date(2026, 2, 3)) == [
        (2025, 11),
        (2025, 12),
        (2026, 1),
        (2026, 2),
    ]


def test_offene_rechnungen(api):
    p = party(api)
    other = party(api, FIRMA | {"company_name": "Andere GmbH"})
    # Rechnungsdaten müssen aufsteigen: in zeitlicher Reihenfolge festschreiben
    oldest = finalized(
        api, other, invoice_date=str(TODAY - timedelta(days=60)), payment_terms_days=14
    )
    late = finalized(api, p, invoice_date=str(TODAY - timedelta(days=30)), payment_terms_days=14)
    paid = finalized(api, p, invoice_date=str(TODAY - timedelta(days=20)), payment_terms_days=7)
    api.post(
        f"/api/rechnungen/invoices/{paid['id']}/payments",
        json={"paid_on": str(TODAY), "amount": "119"},
    )
    current = finalized(api, p)  # noch nicht fällig, teilweise bezahlt
    api.post(
        f"/api/rechnungen/invoices/{current['id']}/payments",
        json={"paid_on": str(TODAY), "amount": "19"},
    )
    draft(api, p)

    r = api.get(f"{BASE}/open")
    assert r.status_code == 200, r.text
    s = r.json()
    assert (s["open_total"], s["open_count"]) == ("338.00", 3)
    assert (s["overdue_total"], s["overdue_count"]) == ("238.00", 2)
    assert [(x["id"], x["days_overdue"]) for x in s["items"]] == [
        (oldest["id"], 46),
        (late["id"], 16),
    ]
    assert s["items"][0]["party_name"] == "Andere GmbH" and s["items"][0]["rest"] == "119.00"

    s = api.get(f"{BASE}/open", params={"overdue_only": False, "limit": 10}).json()
    assert [x["id"] for x in s["items"]] == [oldest["id"], late["id"], current["id"]]
    assert s["items"][2]["rest"] == "100.00" and s["items"][2]["days_overdue"] <= 0
    assert len(api.get(f"{BASE}/open", params={"limit": 1}).json()["items"]) == 1
    assert api.get(f"{BASE}/open", params={"limit": 21}).status_code == 422


def test_umsatz(api):
    p = party(api)
    # Vorjahr: 1. Januar liegt immer im Vorjahreszeitraum des laufenden Jahres
    finalized(api, p, invoice_date=str(date(YEAR - 1, 1, 1)))
    # Abschlag 30 % und Schlussrechnung über 1.000 € netto: zusammen 1.000, nicht 1.300
    o = confirmed_order(api, p)
    from_order = f"/api/rechnungen/invoices/from-order/{o['id']}"
    advance = api.post(from_order, json={"kind": "advance", "advance_percent": 30}).json()
    api.post(f"/api/rechnungen/invoices/{advance['id']}/finalize")
    final = api.post(from_order, json={"kind": "final"}).json()
    api.post(f"/api/rechnungen/invoices/{final['id']}/finalize")
    finalized(api, p)  # 100
    cancelled = finalized(api, p)  # Storno hebt auf
    assert api.post(f"/api/rechnungen/invoices/{cancelled['id']}/cancel").status_code == 201
    draft(api, p)  # zählt nicht

    r = api.get(f"{BASE}/revenue", params={"period": "year"})
    assert r.status_code == 200, r.text
    s = r.json()
    assert (s["date_from"], s["date_to"]) == (str(date(YEAR, 1, 1)), str(TODAY))
    assert s["net"] == "1100.00"
    assert s["previous_from"] == str(date(YEAR - 1, 1, 1)) and s["previous_net"] == "100.00"
    assert len(s["months"]) == TODAY.month
    assert s["months"][-1] == {"year": YEAR, "month": TODAY.month, "net": "1100.00"}
    assert all(m["net"] == "0.00" for m in s["months"][:-1])

    s = api.get(f"{BASE}/revenue", params={"period": "month"}).json()
    assert s["net"] == "1100.00" and len(s["months"]) == 1
    # Stichtag vor allen Rechnungen dieses Jahres
    s = api.get(
        f"{BASE}/revenue", params={"period": "12m", "on": str(date(YEAR - 1, 6, 30))}
    ).json()
    assert s["net"] == "100.00" and len(s["months"]) == 12
    assert s["previous_net"] == "0.00"
    assert api.get(f"{BASE}/revenue", params={"period": "week"}).status_code == 422


def test_nur_mit_leserecht(api, db_url, tenant_id):
    add_user(db_url, tenant_id, "ohne@example.com", password="Ein-sicheres-Passwort-42")
    with TestClient(make_app(db_url, _candidates()), headers=CSRF) as c:
        login(c, "ohne@example.com", "Ein-sicheres-Passwort-42")
        assert c.get(f"{BASE}/open").status_code == 403
        assert c.get(f"{BASE}/revenue").status_code == 403
