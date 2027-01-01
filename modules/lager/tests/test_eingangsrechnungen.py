"""Lager 0.3 mit dem Modul Eingangsrechnungen: Wareneingang mit der Rechnung verknüpfen, aus ihr
anlegen, Abgleich je Artikel, Storno der Rechnung."""

import itertools

import pytest
from conftest import CANDIDATES, PruefModul, item, receive, stock, supplier

eingangsrechnungen = pytest.importorskip("auvo_erp_eingangsrechnungen")

from auvo_erp_lager import invoices  # noqa: E402

if not invoices.installed():
    pytest.skip("Eingangsrechnungen vor 0.8 (ohne Haken)", allow_module_level=True)

EI = "/api/eingangsrechnungen/invoices"
_files = itertools.count(1)


@pytest.fixture
def module_candidates():
    return [
        *CANDIDATES,
        ("eingangsrechnungen", lambda: eingangsrechnungen.EingangsrechnungenModul),
        ("pruef", lambda: PruefModul),
    ]


def purchase(api, party_id: str | None, lines: list[dict], *, book=True) -> dict:
    """Eingangsrechnung erfassen, Belegdatei anhängen und buchen."""
    n = next(_files)
    body = {"invoice_date": "2026-12-01", "supplier_number": f"RE-{n}", "lines": lines}
    if party_id:
        body["party_id"] = party_id
    r = api.post(EI, json=body)
    assert r.status_code == 201, r.text
    inv = r.json()
    if book:
        files = {"file": ("rechnung.pdf", f"%PDF-1.4 Rechnung {n}".encode(), "application/pdf")}
        assert api.post(f"{EI}/{inv['id']}/files", files=files).status_code == 201
        r = api.post(f"{EI}/{inv['id']}/book")
        assert r.status_code == 200, r.text
        inv = r.json()
    return inv


def line(item_id: str | None, quantity, name="Ware", unit=None, **extra) -> dict:
    return (
        {"name": name, "quantity": quantity, "unit_price": "4.00", "item_id": item_id}
        | ({"unit": unit} if unit else {})
        | extra
    )


def card(api, invoice_id: str) -> dict:
    r = api.get(f"/api/lager/invoices/{invoice_id}")
    assert r.status_code == 200, r.text
    return r.json()


def rows(c: dict) -> list[tuple]:
    return [(x["item_number"], x["invoiced"], x["received"], x["open"]) for x in c["lines"]]


def test_wareneingang_aus_rechnung_und_teillieferung(api):
    p = supplier(api)
    shirt, cap = item(api), item(api, name="Cap")
    off = item(api, name="Muster")  # nicht geführt
    api.put(f"/api/lager/items/{off['id']}", json={"tracked": False})
    service = api.post(
        "/api/artikel/items", json={"name": "Druck", "kind": "service", "price_gross": "5"}
    ).json()
    inv = purchase(
        api,
        p,
        [
            line(shirt["id"], 10),
            line(shirt["id"], 2),
            line(cap["id"], 5),
            line(off["id"], 1),
            line(service["id"], 1),
            line(None, 1, name="Versand", no_item=True),
            line(cap["id"], 1, name="Cap Karton", unit="SET"),
        ],
    )
    assert inv["notices"] == [
        "Lager: 2 Artikel aus der Rechnung. Wareneingang über die Karte „Lager“ anlegen oder "
        "zuordnen."
    ]
    c = card(api, inv["id"])
    assert c["linkable"] and c["receipts"] == []
    assert rows(c) == [
        (shirt["number"], "12.000", "0.000", "12.000"),
        (cap["number"], "5.000", "0.000", "5.000"),
    ]
    assert c["hints"] == [
        "Position 7 (Cap Karton): Einheit passt nicht zum Artikel, bitte von Hand einbuchen"
    ]

    # Entwurf mit den offenen Mengen, dann weniger Caps eingegangen
    r = api.post(f"/api/lager/invoices/{inv['id']}/receipt")
    assert r.status_code == 201, r.text
    draft = r.json()
    assert draft["status"] == "draft" and draft["party_id"] == p
    assert draft["invoice_id"] == inv["id"] and draft["invoice_number"] == inv["number"]
    assert [(x["item_id"], x["quantity"]) for x in draft["lines"]] == [
        (shirt["id"], "12.000"),
        (cap["id"], "5.000"),
    ]
    body = {
        "party_id": p,
        "receipt_date": "2026-12-02",
        "invoice_id": inv["id"],
        "lines": [
            {"item_id": shirt["id"], "quantity": "12"},
            {"item_id": cap["id"], "quantity": 3},
        ],
    }
    r = api.put(f"/api/lager/receipts/{draft['id']}", json=body)
    assert r.status_code == 200 and r.json()["invoice_hints"] == []
    assert rows(card(api, inv["id"]))[1] == (
        cap["number"],
        "5.000",
        "0.000",
        "5.000",
    )  # Entwurf zählt nicht
    r = api.post(f"/api/lager/receipts/{draft['id']}/book")
    assert r.status_code == 200, r.text
    assert stock(api, shirt["id"]) == "12.000" and stock(api, cap["id"]) == "3.000"
    assert rows(card(api, inv["id"])) == [
        (shirt["number"], "12.000", "12.000", "0.000"),
        (cap["number"], "5.000", "3.000", "2.000"),
    ]

    # zweiter Entwurf nur mit dem Rest
    first_number = r.json()["number"]
    second = api.post(f"/api/lager/invoices/{inv['id']}/receipt").json()
    assert [(x["item_id"], x["quantity"]) for x in second["lines"]] == [(cap["id"], "2.000")]
    second = api.post(f"/api/lager/receipts/{second['id']}/book").json()
    c = card(api, inv["id"])
    assert [x["open"] for x in c["lines"]] == ["0.000", "0.000"]
    assert [x["number"] for x in c["receipts"]] == [first_number, second["number"]]
    r = api.post(f"/api/lager/invoices/{inv['id']}/receipt")
    assert r.status_code == 409 and "nichts mehr offen" in r.json()["detail"]
    listed = api.get("/api/lager/receipts").json()["items"]
    assert {x["invoice_number"] for x in listed} == {inv["number"]}


def test_zuordnen_nach_dem_buchen_und_hinweise(api):
    p, other = supplier(api), supplier(api, name="Andere GmbH")
    shirt, cap = item(api), item(api, name="Cap")
    received = receive(api, [(shirt["id"], "4"), (cap["id"], "1")], party_id=p)
    inv = purchase(api, p, [line(shirt["id"], 3)])
    purchase(api, p, [line(shirt["id"], 1)], book=False)  # Entwurf: nicht wählbar
    foreign = purchase(api, other, [line(shirt["id"], 1)])

    choices = api.get("/api/lager/invoices", params={"party_id": p}).json()
    assert [c["id"] for c in choices] == [inv["id"]]
    free = api.get("/api/lager/receipts", params={"without_invoice": True, "party_id": p})
    assert [x["id"] for x in free.json()["items"]] == [received["id"]]

    url = f"/api/lager/receipts/{received['id']}/invoice"
    r = api.put(url, json={"invoice_id": foreign["id"]})
    assert r.status_code == 422
    assert r.json()["detail"][0]["msg"] == "Die Rechnung gehört zu einem anderen Lieferanten"
    r = api.put(url, json={"invoice_id": inv["id"]})
    assert r.status_code == 200, r.text
    assert r.json()["invoice_number"] == inv["number"]
    assert r.json()["invoice_hints"] == [
        f"{shirt['number']} T-Shirt Basic: mehr als berechnet (berechnet 3, eingegangen 4)",
        f"{cap['number']} Cap: nicht in der Rechnung {inv['number']}",
    ]
    assert stock(api, shirt["id"]) == "4.000"  # Verknüpfen bucht nichts
    assert rows(card(api, inv["id"]))[0] == (shirt["number"], "3.000", "4.000", "0.000")
    assert api.get("/api/lager/receipts", params={"without_invoice": True}).json()["total"] == 0

    r = api.put(url, json={"invoice_id": None})
    assert r.status_code == 200 and r.json()["invoice_id"] is None
    log = api.get("/api/audit", params={"entity_type": "lager.receipt"})
    assert "Eingangsrechnung" in log.text


def test_storno_der_rechnung_loest_die_verknuepfung(api):
    p = supplier(api)
    shirt = item(api)
    inv = purchase(api, p, [line(shirt["id"], 2)])
    draft = api.post(f"/api/lager/invoices/{inv['id']}/receipt").json()
    booked = api.post(f"/api/lager/receipts/{draft['id']}/book").json()
    r = api.post(f"{EI}/{inv['id']}/cancel", json={"reason": "falsch erfasst"})
    assert r.status_code == 200, r.text
    assert r.json()["notices"] == [
        f"Wareneingang {booked['number']} bleibt gebucht; die Verknüpfung mit der Rechnung ist "
        "gelöst"
    ]
    r = api.get(f"/api/lager/receipts/{draft['id']}").json()
    assert r["invoice_id"] is None and r["status"] == "booked"
    assert stock(api, shirt["id"]) == "2.000"
    c = card(api, inv["id"])
    assert not c["linkable"] and c["receipts"] == []
    assert api.post(f"/api/lager/invoices/{inv['id']}/receipt").status_code == 409
    other = receive(api, [(shirt["id"], "1")], party_id=p)
    r = api.put(f"/api/lager/receipts/{other['id']}/invoice", json={"invoice_id": inv["id"]})
    assert r.status_code == 422


def test_ohne_aktives_modul(api):
    p = supplier(api)
    shirt = item(api)
    inv = purchase(api, p, [line(shirt["id"], 2)])
    r = api.post("/api/modules/eingangsrechnungen/deactivate", json={"confirm": True})
    assert r.status_code == 200, r.text
    assert api.get(f"/api/lager/invoices/{inv['id']}").status_code == 404
    assert api.post(f"/api/lager/invoices/{inv['id']}/receipt").status_code == 404
    assert api.get("/api/lager/invoices", params={"party_id": p}).json() == []
    body = {"party_id": p, "receipt_date": "2026-12-01", "invoice_id": inv["id"], "lines": []}
    r = api.post("/api/lager/receipts", json=body)
    assert r.status_code == 422
    assert r.json()["detail"][0]["msg"] == "Das Modul Eingangsrechnungen ist nicht aktiv"
    assert api.get("/api/lager/receipts").json()["items"] == []
