"""Datenschutz (0.70): was das Modul für Auskunft und Löschung meldet."""

from test_shop import (  # noqa: F401 – shop: nachgebildeter Shop
    connection,
    item,
    order,
    seed_stock,
    shop,
    shop_orders,
    sync,
)

from auvo_erp_shop.clients import ProductData


def plan(api, p: dict, **params) -> dict:
    r = api.get(f"/api/privacy/parties/{p['id']}/erasure", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def erase(api, p: dict, **params) -> dict:
    data = plan(api, p, **params)
    body = {"fingerprint": data["fingerprint"], "number": p["number"]} | params
    r = api.post(f"/api/privacy/parties/{p['id']}/erasure", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def items(data: dict, label: str) -> list[dict]:
    return [i for s in data["sections"] if s["label"] == label for i in s["items"]]


def access(api, p: dict, label: str) -> list[dict]:
    r = api.get(f"/api/privacy/parties/{p['id']}/access")
    assert r.status_code == 200, r.text
    return items(r.json(), label)


def test_kunde_aus_dem_shop(api, shop):  # noqa: F811
    seed_stock(api, item(api, number="TASSE")["id"], 10)
    shop.products = [ProductData("p-TASSE", sku="TASSE", name="Tasse")]
    shop.orders = [order()]
    conn = connection(api)
    sync(api, conn)
    [row] = shop_orders(api)
    o = api.get(f"/api/auftraege/orders/{row['order_id']}").json()
    p = api.get(f"/api/parties/{o['party_id']}").json()
    r = api.post(f"/api/auftraege/orders/{o['id']}/status", json={"status": "done"})
    assert r.status_code == 200, r.text
    assert {e["title"].split()[0] for e in access(api, p, "Shop")} == {"Kundenkonto", "Bestellung"}
    assert erase(api, p)["kind"] == "locked"
    assert [x["customer_name"] for x in shop_orders(api)] == [None]

    # bestellt derselbe Shop-Kunde wieder, entsteht ein neuer Kunde
    shop.orders = [order(), order("o2")]
    sync(api, conn)
    new = next(x for x in shop_orders(api) if x["order_id"] != o["id"])
    again = api.get(f"/api/auftraege/orders/{new['order_id']}").json()
    assert again["party_id"] != p["id"]
