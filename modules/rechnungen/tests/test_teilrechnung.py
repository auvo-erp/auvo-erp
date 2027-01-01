"""Teilrechnungen (seit 0.100): Mengen aus Lieferscheinen, Rest, Storno, Schutz am Auftrag."""

from datetime import timedelta

import pytest
from test_rechnungen import COMPANY, TODAY, company, confirmed_order, number, party  # noqa: F401

FROM = "/api/rechnungen/invoices/from-order"
INVOICES = "/api/rechnungen/invoices"
ORDERS = "/api/auftraege/orders"
LINES = [
    {"kind": "heading", "name": "Schilder"},
    {"kind": "free", "name": "Schild", "quantity": 10, "unit_price_gross": 119},
    {"kind": "text", "name": "Aluminium"},
    {"kind": "heading", "name": "Arbeit"},
    {"kind": "free", "name": "Montage", "quantity": 1, "unit_price_gross": 238},
]
DAYS = [TODAY - timedelta(days=n) for n in (9, 5, 2)]


@pytest.fixture
def on(api, company):  # noqa: F811
    r = api.put("/api/modules/rechnungen/settings", json={"values": {"partial_invoices": True}})
    assert r.status_code == 200, r.text


def order_of(api, **values) -> dict:
    return confirmed_order(api, party(api), **({"lines": LINES} | values))


def get(api, o: dict) -> dict:
    return api.get(f"{ORDERS}/{o['id']}").json()


def ids(o: dict) -> dict:
    return {x["name"]: x["id"] for x in o["lines"]}


def deliver(api, o: dict, day, **amounts) -> dict:
    lines = [{"line_id": ids(o)[n], "quantity": q} for n, q in amounts.items()]
    body = {"kind": "delivery_note", "delivery_date": str(day), "lines": lines}
    r = api.post(f"{ORDERS}/{o['id']}/documents", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def part(api, o: dict, code: int = 201, **amounts) -> dict:
    body = {"kind": "partial"}
    if amounts:
        body["lines"] = [{"line_id": ids(o)[n], "quantity": q} for n, q in amounts.items()]
    r = api.post(f"{FROM}/{o['id']}", json=body)
    assert r.status_code == code, r.text
    return r.json()


def post(api, inv: dict, action: str, code: int = 200) -> dict:
    r = api.post(f"{INVOICES}/{inv['id']}/{action}")
    assert r.status_code == code, r.text
    return r.json()


def state(api, o: dict) -> dict:
    r = api.get(f"{FROM}/{o['id']}")
    assert r.status_code == 200, r.text
    return r.json()


def rows(api, o: dict) -> dict:
    return {
        x["name"]: tuple(float(x[k]) for k in ("delivered", "billed", "open", "suggested"))
        for x in state(api, o)["lines"]
    }


def test_ausgeschaltet_bleibt_alles_wie_bisher(api, company):  # noqa: F811
    o = order_of(api)
    assert not state(api, o)["allowed"]
    assert "ausgeschaltet" in part(api, o, 409, Schild=1)["detail"]
    r = api.post(f"{FROM}/{o['id']}", json={"kind": "invoice"})
    assert r.status_code == 201 and not r.json()["partial"]
    assert [x["name"] for x in r.json()["lines"]] == [x["name"] for x in LINES]


def test_je_lieferung_eine_rechnung(api, on):
    o = order_of(api, discount_percent=10)
    assert part(api, o, 422)  # nichts geliefert, nichts gewählt
    deliver(api, o, DAYS[0], Schild=3)
    deliver(api, o, DAYS[1], Schild=2)
    assert rows(api, o) == {"Schild": (5, 0, 10, 5), "Montage": (0, 0, 1, 0)}

    first = part(api, o)
    assert first["partial"] and first["kind"] == "invoice"
    # Überschrift und Text nur mit ihrer Position
    assert [x["name"] for x in first["lines"]] == ["Schilder", "Schild", "Aluminium"]
    assert first["total_gross"] == "535.50"  # 5 × 119 − 10 %
    assert (first["service_date"], first["service_date_end"]) == (str(DAYS[0]), str(DAYS[1]))
    assert f"{o['number']}-1" in first["intro"] and f"{o['number']}-2" in first["intro"]
    # ein Entwurf zählt gegen doppelte Entwürfe, am Auftrag erst die festgeschriebene
    assert rows(api, o)["Schild"] == (5, 5, 5, 0)
    assert float(ids_line(get(api, o), "Schild")["invoiced"]) == 0
    first = post(api, first, "finalize")
    assert first["number"] == number(1)
    now = get(api, o)
    assert now["partly_invoiced"] and not now["invoiced_at"]
    assert float(ids_line(now, "Schild")["invoiced"]) == 5
    hits = api.get(ORDERS, params={"party_id": o["party_id"]}).json()["items"]
    assert hits[0]["partly_invoiced"]

    r = api.post(f"{FROM}/{o['id']}", json={"kind": "invoice"})
    assert r.status_code == 409 and "Teilrechnung" in r.json()["detail"]

    deliver(api, o, DAYS[2], Schild=5, Montage=1)
    second = post(api, part(api, o), "finalize")
    assert (second["service_date"], second["service_date_end"]) == (str(DAYS[2]), None)
    assert second["total_gross"] == "749.70"  # (595 + 238) − 10 %
    now = get(api, o)
    assert now["invoiced_at"] and not now["partly_invoiced"]
    total = sum(float(x["total_gross"]) for x in (first, second))
    assert total == float(o["total_gross"])
    assert "abgerechnet" in state(api, o)["problem"]

    # Storno der ersten gibt nur ihre Lieferscheine wieder frei
    post(api, first, "cancel", 201)
    now = get(api, o)
    assert now["partly_invoiced"] and not now["invoiced_at"]
    again = part(api, o)
    assert (again["service_date"], again["service_date_end"]) == (str(DAYS[0]), str(DAYS[1]))
    assert again["total_gross"] == "535.50"


def ids_line(o: dict, name: str) -> dict:
    return next(x for x in o["lines"] if x["name"] == name)


def test_mehr_als_geliefert_aber_nicht_mehr_als_bestellt(api, on):
    o = order_of(api, delivery_date=str(DAYS[2]))
    first = part(api, o, Montage=0.5)
    assert first["service_date"] == str(DAYS[2]) and first["intro"] is None
    assert part(api, o, 422, Montage=1)["detail"][0]["msg"] == "Offen sind noch 0,5"
    assert part(api, o, 422, Schild=11)
    assert part(api, o, 422, Schild=-1)

    # Entwurf ändern: der Bezug bleibt über die ID, zu viel wird abgelehnt
    line = next(x for x in first["lines"] if x["name"] == "Montage")
    body = {k: line[k] for k in ("id", "kind", "name", "unit", "unit_price_gross")}
    url = f"{INVOICES}/{first['id']}"
    r = api.patch(url, json={"lines": [body | {"quantity": 2}]})
    assert r.status_code == 422, r.text
    r = api.patch(url, json={"lines": [body | {"quantity": 1}]})
    assert r.status_code == 200, r.text
    assert rows(api, o)["Montage"][1] == 1
    # ohne Position des Auftrags lässt sie sich nicht festschreiben
    r = api.patch(url, json={"lines": [body | {"id": None}]})
    assert r.status_code == 200, r.text
    assert "keine Position" in post(api, first, "finalize", 422)["detail"]


def test_auftrag_ist_geschuetzt(api, on):
    o = order_of(api)
    draft = part(api, o, Schild=4)
    lines = [
        {k: x[k] for k in ("id", "kind", "name", "unit", "quantity", "unit_price_gross")}
        for x in o["lines"]
        if x["kind"] == "free"
    ]
    # Auftrag nach dem Entwurf gekürzt: Festschreiben fällt auf
    r = api.patch(f"{ORDERS}/{o['id']}", json={"lines": [lines[0] | {"quantity": 3}, lines[1]]})
    assert r.status_code == 200, r.text
    assert "Offen sind noch 3" in post(api, draft, "finalize", 422)["detail"]
    api.patch(f"{ORDERS}/{o['id']}", json={"lines": lines})
    inv = post(api, draft, "finalize")

    r = api.patch(f"{ORDERS}/{o['id']}", json={"lines": [lines[0] | {"quantity": 3}, lines[1]]})
    assert r.status_code == 422 and "berechnet" in r.text
    r = api.patch(f"{ORDERS}/{o['id']}", json={"lines": [lines[1]]})
    assert r.status_code == 409 and "berechnet" in r.json()["detail"]
    r = api.post(f"{ORDERS}/{o['id']}/status", json={"status": "cancelled"})
    assert r.status_code == 409 and "teilweise abgerechnet" in r.json()["detail"]
    # auf das Berechnete gekürzt ist alles abgerechnet, wieder erhöht nicht mehr
    r = api.patch(f"{ORDERS}/{o['id']}", json={"lines": [lines[0] | {"quantity": 4}]})
    assert r.status_code == 200 and r.json()["invoiced_at"], r.text
    r = api.patch(f"{ORDERS}/{o['id']}", json={"lines": [lines[0] | {"quantity": 6}]})
    assert r.json()["invoiced_at"] is None and r.json()["partly_invoiced"]

    post(api, inv, "cancel", 201)
    assert not get(api, o)["partly_invoiced"]
    r = api.post(f"{ORDERS}/{o['id']}/status", json={"status": "cancelled"})
    assert r.status_code == 200


def test_rest_entfaellt_oder_gilt_als_geliefert(api, on):
    dropped, delivered = order_of(api), order_of(api)
    for o in (dropped, delivered):
        deliver(api, o, DAYS[0], Schild=4)
        post(api, part(api, o), "finalize")
    done = f"{ORDERS}/{{}}/status"
    r = api.post(done.format(dropped["id"]), json={"status": "done", "rest": "dropped"})
    assert r.json()["invoiced_at"], r.text
    r = api.post(done.format(delivered["id"]), json={"status": "done", "rest": "delivered"})
    assert r.json()["invoiced_at"] is None
    assert rows(api, delivered)["Schild"] == (4, 4, 6, 6)
    # „nicht abgerechnet“ zählt nur den Rest: 6 × 100 + 200 netto
    for params in ({}, {"list": "delivery"}):
        s = api.get("/api/auftraege/dashboard", params=params).json()
        assert (s["uninvoiced_count"], s["uninvoiced_net"]) == (1, "800.00")
    s = api.get("/api/auftraege/dashboard").json()
    assert [x["total_net"] for x in s["items"]] == ["800.00"]
    inv = post(api, part(api, delivered), "finalize")
    assert inv["total_net"] == "800.00" and get(api, delivered)["invoiced_at"]


def test_nicht_mit_abschlag(api, on):
    o = order_of(api)
    r = api.post(f"{FROM}/{o['id']}", json={"kind": "advance", "advance_percent": 30})
    assert r.status_code == 201
    assert "Schlussrechnung" in part(api, o, 409, Schild=1)["detail"]
    o = order_of(api)
    part(api, o, Schild=1)
    r = api.post(f"{FROM}/{o['id']}", json={"kind": "advance", "advance_percent": 30})
    assert r.status_code == 409


def test_kleinunternehmer_und_eu(api, on):
    api.put("/api/company", json=COMPANY | {"small_business": True})
    inv = post(api, part(api, order_of(api), Schild=1), "finalize")
    assert (inv["total_gross"], inv["total_vat"]) == ("119.00", "0.00")
    api.put("/api/company", json=COMPANY)
    o = order_of(api, tax_case="exempt", tax_reason="§ 4 Nr. 21 UStG")
    inv = part(api, o, Schild=1)
    assert (inv["tax_case"], inv["total_gross"]) == ("exempt", "100.00")


def test_storno_und_korrektur_sind_keine_teilrechnung(api, on):
    o = order_of(api)
    inv = post(api, part(api, o, Schild=2), "finalize")
    credit = post(api, inv, "credit-note", 201)
    assert not credit["partial"] and credit["subject"].startswith("Rechnungskorrektur zu Teil")
    assert rows(api, o)["Schild"][1] == 2  # die Korrektur gibt nichts frei
    api.delete(f"{INVOICES}/{credit['id']}")
    storno = post(api, inv, "cancel", 201)
    assert not storno["partial"] and storno["subject"] == f"Storno zu Teilrechnung {inv['number']}"
    assert rows(api, o)["Schild"][1] == 0
