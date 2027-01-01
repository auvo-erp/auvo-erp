"""Rechnungen 0.6/0.7: Zusammenfassung für die Kundenakte (offen, überfällig, Mahnsperren,
Umsatz je Jahr, Zahlungsverhalten, letzte Mahnung)."""

import uuid
from datetime import date, timedelta

from auvo_erp.testing import CSRF, add_user, login, make_app
from fastapi.testclient import TestClient
from test_mahnwesen import create, issue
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
    sql,
)

from auvo_erp_rechnungen import service

BASE = "/api/rechnungen"


def test_zusammenfassung_fuer_die_kundenakte(api):
    p = party(api)
    other = party(api, FIRMA | {"company_name": "Andere GmbH"})

    # Vorjahr, bezahlt: zählt nur im Umsatz des Vorjahres
    last = finalized(api, p, invoice_date=str(date(YEAR - 1, 1, 15)))
    api.post(
        f"{BASE}/invoices/{last['id']}/payments", json={"paid_on": str(TODAY), "amount": "119"}
    )
    # überfällig, mit Mahnsperre
    past = TODAY - timedelta(days=40)
    a = finalized(api, p, invoice_date=str(past), payment_terms_days=14)
    r = api.put(f"{BASE}/invoices/{a['id']}/dunning-block", json={"reason": "Reklamation"})
    assert r.status_code == 200
    # offen, teilweise bezahlt
    b = finalized(api, p)
    api.post(f"{BASE}/invoices/{b['id']}/payments", json={"paid_on": str(TODAY), "amount": "19"})
    draft(api, p)  # Entwurf zählt nirgends
    # Abschlag 30 % und Schlussrechnung über 1.000 € netto
    o = confirmed_order(api, p)
    from_order = f"{BASE}/invoices/from-order/{o['id']}"
    advance = api.post(from_order, json={"kind": "advance", "advance_percent": 30}).json()
    api.post(f"{BASE}/invoices/{advance['id']}/finalize")
    final = api.post(from_order, json={"kind": "final"}).json()
    api.post(f"{BASE}/invoices/{final['id']}/finalize")
    # storniert: Original und Storno heben sich auf
    d = finalized(api, p)
    assert api.post(f"{BASE}/invoices/{d['id']}/cancel").status_code == 201
    finalized(api, other)  # anderer Kunde

    r = api.get(f"{BASE}/parties/{p['id']}/summary")
    assert r.status_code == 200, r.text
    s = r.json()
    # offen: a 119 + b 100 + Abschlag 357 + Schlussrechnung 833
    assert s["open_total"] == "1409.00" and s["open_count"] == 4
    assert s["overdue_total"] == "119.00" and s["overdue_count"] == 1
    assert s["blocked_count"] == 1

    # Umsatz netto: Abschlag 300 + Schluss 1.000 − abgezogener Abschlag 300, Storno hebt auf
    this_year, prev_year = 100 + 300 + 1000 - 300, 100
    if past.year == YEAR:
        this_year += 100
    else:
        prev_year += 100
    assert s["revenue"] == [
        {"year": YEAR, "net": f"{this_year}.00"},
        {"year": YEAR - 1, "net": f"{prev_year}.00"},
        *({"year": YEAR - i, "net": "0.00"} for i in range(2, 5)),
    ]

    items = api.get(f"{BASE}/invoices", params={"party_id": p["id"], "limit": 10}).json()["items"]
    assert {x["id"]: x["dunning_block"] for x in items}[a["id"]] == "Reklamation"

    empty = party(api, FIRMA | {"company_name": "Neu GmbH"})
    s = api.get(f"{BASE}/parties/{empty['id']}/summary").json()
    assert s["open_total"] == "0.00" and s["open_count"] == 0
    assert [x["net"] for x in s["revenue"]] == ["0.00"] * 5
    assert (s["paid_count"], s["payment_days_median"], s["on_time_percent"]) == (0, None, None)
    assert s["slowest_invoice"] is None
    assert s["last_dunning"] is None
    assert api.get(f"{BASE}/parties/{uuid.uuid4()}/summary").status_code == 404


def test_zusammenfassung_nur_mit_leserecht(api, db_url, tenant_id):
    p = party(api)
    add_user(db_url, tenant_id, "ohne@example.com", password="Ein-sicheres-Passwort-42")
    with TestClient(make_app(db_url, _candidates()), headers=CSRF) as c:
        login(c, "ohne@example.com", "Ein-sicheres-Passwort-42")
        assert c.get(f"{BASE}/parties/{p['id']}/summary").status_code == 403


def test_monate_zurueck():
    assert service.months_ago(date(2026, 12, 8), 24) == date(2024, 12, 8)
    assert service.months_ago(date(2026, 3, 31), 1) == date(2026, 2, 28)
    assert service.months_ago(date(2026, 1, 15), 13) == date(2024, 12, 15)


def test_zahlungsverhalten_und_letzte_mahnung(api, db_url):
    p = party(api)

    def paid(days_ago: int, paid_days_ago: int, **values) -> dict:
        inv = finalized(api, p, invoice_date=str(TODAY - timedelta(days=days_ago)), **values)
        r = api.post(
            f"{BASE}/invoices/{inv['id']}/payments",
            json={"paid_on": str(TODAY - timedelta(days=paid_days_ago)), "amount": "119"},
        )
        assert r.status_code == 201, r.text
        return inv

    # Rechnungsdaten müssen aufsteigen: in zeitlicher Reihenfolge festschreiben
    paid(800, 700)  # älter als 24 Monate: zählt nicht
    # Forderungsausfall zählt nicht
    lost = finalized(api, p, invoice_date=str(TODAY - timedelta(days=60)))
    url = f"{BASE}/invoices/{lost['id']}"
    api.post(f"{url}/payments", json={"paid_on": str(TODAY), "amount": "19"})
    r = api.post(f"{url}/write-off", json={"reason": "bad_debt", "note": "Insolvenz"})
    assert r.status_code == 201, r.text
    # offen und überfällig: wird gemahnt
    late = finalized(api, p, invoice_date=str(TODAY - timedelta(days=40)), payment_terms_days=14)
    fast = paid(30, 20, payment_terms_days=14)  # nach 10 Tagen, pünktlich
    # später Abzug und Ausbuchung (wie „als Abzug verrechnet“ aus Dolibarr): Datum bleibt
    sql(
        db_url,
        "INSERT INTO rechnungen_payments (id, invoice_id, paid_on, amount, method) VALUES "
        "(gen_random_uuid(), :i, :d, -5, 'other'), (gen_random_uuid(), :i, :d, 5, 'skonto')",
        {"i": fast["id"], "d": TODAY - timedelta(days=1)},
    )
    slow = paid(30, 5, payment_terms_days=14)  # nach 25 Tagen, zu spät
    # mit Skonto nach 5 Tagen: zählt als pünktlich
    inv = finalized(
        api,
        p,
        invoice_date=str(TODAY - timedelta(days=20)),
        skonto_percent="2",
        skonto_days=10,
        payment_terms_days=30,
    )
    r = api.post(
        f"{BASE}/invoices/{inv['id']}/payments",
        json={
            "paid_on": str(TODAY - timedelta(days=15)),
            "amount": "116.62",
            "write_off_rest": "skonto",
        },
    )
    assert r.status_code == 201, r.text
    [d] = create(api, [late["id"]], TODAY)
    d = issue(api, d)

    s = api.get(f"{BASE}/parties/{p['id']}/summary").json()
    assert s["paid_count"] == 3
    assert s["payment_days_median"] == 10  # 5, 10, 25
    assert s["on_time_percent"] == 67
    assert s["slowest_invoice"] == {"id": slow["id"], "number": slow["number"], "days": 25}
    assert s["last_dunning"]["id"] == d["id"]
    assert s["last_dunning"]["level"] == 1 and s["last_dunning"]["dunning_date"] == str(TODAY)
