"""Bestellungen mit Lager und Aufträgen: Bedarf, Wareneingang, Ware zum Auftrag, Sammeln."""

from conftest import (
    deliver,
    get,
    item,
    minimum,
    num,
    ok,
    order,
    place,
    sales_order,
    shirt,
    supplier,
)


def needs(api) -> dict[str, dict]:
    return {n["item_id"]: n for n in ok(api.get("/api/bestellungen/needs"))}


def for_order(api, so: dict) -> dict:
    return ok(api.get(f"/api/bestellungen/sales-orders/{so['id']}"))


def collect(api, *lines: dict) -> list[dict]:
    return ok(api.post("/api/bestellungen/collect", json={"lines": list(lines)}))


def test_wareneingang_in_teilen(api):
    s = supplier(api)
    a, b = item(api, "Folie A"), item(api, "Folie B")
    lines = [{"item_id": a["id"], "quantity": 10}, {"item_id": b["id"], "quantity": 2}]
    o = place(api, order(api, s, lines))
    url = f"/api/bestellungen/orders/{o['id']}"
    # zweimal geklickt: derselbe Entwurf
    first = ok(api.post(f"{url}/receipt"))
    assert ok(api.post(f"{url}/receipt")) == first
    assert api.post(f"{url}/revise").status_code == 409
    r = deliver(api, o, {a["id"]: 6})
    assert r["purchase_order_id"] == o["id"] and r["purchase_order_number"] == o["number"]
    o = get(api, o)
    assert o["status"] == "partial"
    assert [(x["received"], x["open"]) for x in o["lines"]] == [
        ("6.000", "4.000"),
        ("0.000", "2.000"),
    ]
    assert api.post(f"{url}/cancel", json={}).status_code == 409
    # Rest: der neue Wareneingang schlägt nur das Offene vor
    rest = deliver(api, o)
    assert {x["item_id"]: x["quantity"] for x in rest["lines"]} == {
        a["id"]: "4.000",
        b["id"]: "2.000",
    }
    assert get(api, o)["status"] == "received"
    ok(api.post(f"/api/lager/receipts/{rest['id']}/cancel", json={"reason": "falsch"}))
    assert get(api, o)["status"] == "partial"


def test_gleicher_artikel_fuer_zwei_auftraege(api):
    a = item(api)
    first, second = sales_order(api, [(a["id"], 5)]), sales_order(api, [(a["id"], 3)])
    lines = [
        {"item_id": a["id"], "quantity": q, "sales_order_id": x["id"]}
        for q, x in ((5, first), (3, second))
    ]
    o = place(api, order(api, supplier(api), lines))
    deliver(api, o, {a["id"]: 6})
    assert [x["received"] for x in get(api, o)["lines"]] == ["5.000", "1.000"]
    # mehr geliefert als bestellt: steht bei der letzten Position
    deliver(api, o, {a["id"]: 4})
    o = get(api, o)
    assert o["status"] == "received"
    assert [(x["received"], x["open"]) for x in o["lines"]] == [("5.000", "0.000"), ("5.000", "0")]


def test_vorhandenen_wareneingang_zuordnen(api):
    s = supplier(api)
    a = item(api)
    o = place(api, order(api, s, [{"item_id": a["id"], "quantity": 2}]))
    body = {
        "party_id": s,
        "receipt_date": "2026-12-01",
        "lines": [{"item_id": a["id"], "quantity": 2}],
    }
    r = ok(api.post("/api/lager/receipts", json=body), 201)
    ok(api.post(f"/api/lager/receipts/{r['id']}/book"))
    url = f"/api/bestellungen/orders/{o['id']}"
    assert [x["id"] for x in ok(api.get(f"{url}/receipt-choices"))] == [r["id"]]
    linked = ok(api.post(f"{url}/receipts", json={"receipt_id": r["id"]}))
    assert linked["status"] == "received" and len(linked["receipts"]) == 1
    assert ok(api.get(f"{url}/receipt-choices")) == []
    assert ok(api.delete(f"{url}/receipts/{r['id']}"))["status"] == "ordered"
    other = place(api, order(api, supplier(api, "Andere"), [{"name": "x", "quantity": 1}]))
    wrong = api.post(
        f"/api/bestellungen/orders/{other['id']}/receipts", json={"receipt_id": r["id"]}
    )
    assert wrong.status_code == 409


def test_lagerware_nicht_von_hand(api):
    a = item(api)
    o = place(api, order(api, supplier(api), [{"item_id": a["id"], "quantity": 2}]))
    url = f"/api/bestellungen/orders/{o['id']}/lines/{o['lines'][0]['id']}/received"
    assert o["lines"][0]["via_stock"]
    assert api.put(url, json={"quantity": 2}).status_code == 409


def test_bedarf_zieht_bestelltes_ab(api):
    s = supplier(api)
    a = item(api)
    minimum(api, a["id"], 10)
    assert num(needs(api)[a["id"]], "missing") == (10,)
    collect(api, {"party_id": s, "item_id": a["id"], "quantity": 4})
    n = needs(api)[a["id"]]
    assert num(n, "draft", "ordered", "missing") == (4, 0, 6)
    [o] = ok(api.get("/api/bestellungen/orders"))["items"]
    place(api, o)
    n = needs(api)[a["id"]]
    assert num(n, "draft", "ordered", "missing") == (0, 4, 6)
    # der Bestellvorschlag im Lager rechnet genauso
    [row] = ok(api.get("/api/lager/reorder"))
    assert num(row, "on_order", "missing") == (4, 6)
    deliver(api, o)
    n = needs(api)[a["id"]]
    assert num(n, "ordered", "missing") == (0, 6)
    # storniert zählt nicht mehr
    [c] = collect(api, {"party_id": s, "item_id": a["id"], "quantity": 6})
    place(api, c)
    assert num(needs(api)[a["id"]], "missing") == (0,)
    ok(api.post(f"/api/bestellungen/orders/{c['id']}/cancel", json={}))
    assert num(needs(api)[a["id"]], "missing") == (6,)


def test_bedarf_fuer_auftraege_ohne_mindestbestand(api):
    a = item(api)
    so = sales_order(api, [(a["id"], 7)])
    n = needs(api)[a["id"]]
    assert n["missing"] == "7.000" and n["min_stock"] is None
    assert n["reasons"] == [
        {"label": f"Auftrag {so['number']}", "link": f"/auftraege/{so['id']}", "quantity": "7.000"}
    ]


def test_sammeln_je_lieferant(api):
    s, t = supplier(api), supplier(api, "Folien Süd")
    a, b = item(api, "Folie A"), item(api, "Folie B")
    first = collect(
        api,
        {"party_id": s, "item_id": a["id"], "quantity": 1},
        {"party_id": t, "item_id": b["id"], "quantity": 2},
    )
    assert [x["party_name"] for x in first] == ["Textil Nord GmbH", "Folien Süd"]
    [again] = collect(
        api,
        {"party_id": s, "item_id": a["id"], "quantity": 2},
        {"party_id": s, "item_id": b["id"], "quantity": 1},
    )
    assert again["id"] == first[0]["id"]
    assert [(x["name"], x["quantity"]) for x in get(api, again)["lines"]] == [
        ("Folie A", "3.000"),
        ("Folie B", "1.000"),
    ]
    place(api, again)
    [new] = collect(api, {"party_id": s, "item_id": a["id"], "quantity": 1})
    assert new["id"] != again["id"]


def test_ware_zum_auftrag(api):
    s = supplier(api)
    _base, v = shirt(api)
    red = v["Rot XL"]["id"]
    so = sales_order(api, [(red, 10)])
    [n] = for_order(api, so)["needs"]
    assert num(n, "quantity", "available", "missing") == (10, 0, 10)
    [c] = collect(api, {"party_id": s, "item_id": red, "quantity": 10, "sales_order_id": so["id"]})
    view = for_order(api, so)
    assert num(view["needs"][0], "missing") == (0,) and view["orders"][0]["id"] == c["id"]
    o = get(api, c)
    assert o["lines"][0]["sales_order_number"] == so["number"]
    # Speichern der Positionen behält den Auftrag
    line = {"item_id": red, "quantity": 9, "sales_order_id": so["id"]}
    ok(api.patch(f"/api/bestellungen/orders/{c['id']}", json={"lines": [line]}))
    assert num(for_order(api, so)["needs"][0], "missing") == (1,)
    place(api, c)
    deliver(api, c)
    [n] = for_order(api, so)["needs"]
    assert num(n, "available", "ordered", "missing") == (9, 0, 1)
    # Ware ist mit dem Lieferschein ausgebucht: nichts mehr zu bestellen
    # (Teillieferung: Der Rest fehlt weiter, das Gelieferte zählt nicht noch einmal)
    url = f"/api/auftraege/orders/{so['id']}/documents"
    part = {"kind": "delivery_note", "lines": [{"line_id": so["lines"][0]["id"], "quantity": 4}]}
    assert api.post(url, json=part).status_code == 200
    assert num(for_order(api, so)["needs"][0], "available", "missing") == (5, 1)
    assert api.post(url, json={"kind": "delivery_note"}).status_code == 200
    assert num(for_order(api, so)["needs"][0], "missing") == (0,)


def test_ware_zum_auftrag_ohne_bestandsfuehrung(api):
    s = supplier(api)
    a = item(api)
    ok(
        api.put(
            f"/api/lager/items/{a['id']}",
            json={"tracked": False, "min_stock": None, "bin": None, "note": None},
        )
    )
    so = sales_order(api, [(a["id"], 5)])
    line = {"party_id": s, "item_id": a["id"], "quantity": 5, "sales_order_id": so["id"]}
    [c] = collect(api, line)
    place(api, c)
    deliver(api, c)
    [n] = for_order(api, so)["needs"]
    assert num(n, "available", "ordered", "missing") == (None, 5, 0)
    assert a["id"] not in needs(api)
