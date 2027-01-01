"""Artikel 0.5: Schnittstelle für das Lager (lagerfähige Artikel, Warengruppen, Lieferanten)."""

from test_artikel import create
from test_lieferanten import learn, supplier
from test_varianten import attribute, value_ids


def test_lagerfaehige_artikel_varianten_und_lieferanten(api):
    textil = api.post("/api/artikel/categories", json={"name": "Textil"}).json()
    groesse = value_ids(attribute(api, "Größe", [("M", "M"), ("XL", "XL")]))
    shirt = create(
        api, name="T-Shirt", category_id=textil["id"], purchase_price_net="4.50", price_gross="20"
    )
    url = f"/api/artikel/items/{shirt['id']}"
    r = api.put(f"{url}/options", json=[{"value_id": groesse["M"]}, {"value_id": groesse["XL"]}])
    assert r.status_code == 200, r.text
    assert api.post(f"{url}/variants/generate").json()["created"] == 2
    create(api, name="Folie", purchase_price_net="2.00")
    create(api, name="Folierung", kind="service")

    d = api.get("/api/pruef/products").json()
    # ohne Grundartikel mit Varianten und ohne Leistungen; Varianten mit Preis und Gruppe
    # des Grundartikels
    assert d["total"] == 3
    assert [(x["name"], x["purchase_price_net"]) for x in d["items"]] == [
        ("Folie", "2.0000"),
        ("T-Shirt (M)", "4.5000"),
        ("T-Shirt (XL)", "4.5000"),
    ]
    assert d["items"][1]["category_id"] == textil["id"]
    assert d["categories"] == ["Textil"]
    by_group = api.get("/api/pruef/products", params={"category_id": textil["id"]}).json()
    assert by_group["total"] == 2
    variants = api.get("/api/pruef/products", params={"parent_id": shirt["id"]}).json()
    assert [x["name"] for x in variants["items"]] == ["T-Shirt (M)", "T-Shirt (XL)"]
    assert api.get("/api/pruef/products", params={"q": "foli"}).json()["total"] == 1

    # Lieferant am Grundartikel gilt für die Varianten
    party = supplier(api)
    learn(api, shirt, party, number="TS-100", price="4.20", day="2026-12-01")
    variant_id = api.get(url).json()["variants"][0]["id"]
    found = api.get("/api/pruef/suppliers", params={"item_id": variant_id}).json()
    assert found == [{"number": "TS-100", "price": "4.2000", "item_id": variant_id}]
