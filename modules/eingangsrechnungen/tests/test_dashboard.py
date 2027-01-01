"""Eingangsrechnungen 0.7: Widget „Fällige Eingangsrechnungen“."""

from datetime import timedelta

from test_eingangsrechnungen import BASE, TODAY, booked, draft, pay, supplier, upload

URL = "/api/eingangsrechnungen/dashboard"


def test_faellige_rechnungen_skonto_und_gutschriften(api):
    p = supplier(api)
    # je 29,15 € brutto
    late = booked(api, p, supplier_number="A-1", due_date=str(TODAY - timedelta(days=3)))
    soon = booked(
        api,
        p,
        b"%PDF-1.4 b",
        supplier_number="A-2",
        due_date=str(TODAY + timedelta(days=20)),
        skonto_percent=2,
        skonto_days=5,
    )
    later = booked(
        api, p, b"%PDF-1.4 c", supplier_number="A-3", due_date=str(TODAY + timedelta(days=30))
    )
    # ohne Fälligkeit: beim Buchen gilt das Rechnungsdatum (heute)
    kiosk = booked(api, None, b"%PDF-1.4 d", supplier_number="A-4", supplier_name="Kiosk")
    assert pay(api, later, "9.15").status_code == 201
    credit = draft(
        api,
        p,
        kind="credit_note",
        supplier_number="GS-1",
        lines=[{"name": "Bonus", "unit_price": "5.00", "tax_rate": 19}],
    )
    upload(api, credit, b"%PDF-1.4 gs")
    assert api.post(f"{BASE}/{credit['id']}/book").status_code == 200

    r = api.get(URL)
    assert r.status_code == 200, r.text
    d = r.json()
    # offen wie in der Lieferantenakte: nur Rechnungen, Gutschrift extra
    assert (d["open_count"], d["open_total"]) == (4, "107.45")
    assert (d["overdue_count"], d["overdue_total"]) == (1, "29.15")
    assert (d["skonto_count"], d["skonto_total"]) == (1, "0.58")
    assert (d["credit_count"], d["credit_total"]) == (1, "5.95")
    summary = api.get(f"/api/eingangsrechnungen/parties/{p['id']}/summary").json()
    assert (summary["open_total"], summary["overdue_total"]) == ("78.30", "29.15")

    # 14 Tage: überfällige vorne, Skonto-Frist statt Fälligkeit, später fällige nicht
    items = d["items"]
    assert [x["id"] for x in items] == [late["id"], kiosk["id"], soon["id"]]
    assert items[0]["days_left"] == -3 and items[0]["skonto_until"] is None
    assert (items[1]["supplier"], items[1]["days_left"]) == ("Kiosk", 0)
    assert items[2]["deadline"] == str(TODAY + timedelta(days=5))
    assert (items[2]["skonto_amount"], items[2]["days_left"]) == ("0.58", 5)
    assert items[2]["supplier"] == "Textil Großhandel Nord GmbH"

    d = api.get(URL, params={"days": 60}).json()
    assert [x["supplier_number"] for x in d["items"]] == ["A-1", "A-4", "A-2", "A-3"]
    assert d["items"][3]["open_amount"] == "20.00"

    # Teilzahlung beendet Skonto
    assert pay(api, soon, "10.00").status_code == 201
    d = api.get(URL, params={"limit": 1}).json()
    assert (d["skonto_count"], [x["id"] for x in d["items"]]) == (0, [late["id"]])
