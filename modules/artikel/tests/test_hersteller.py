"""Seit 0.55: Hersteller (eigene Liste), UVP, Materialeigenschaften und Druckdetails."""

from test_artikel import create
from test_varianten import attribute, value_ids

URL = "/api/artikel/manufacturers"


def manufacturer(api, name: str) -> dict:
    r = api.post(URL, json={"name": name})
    assert r.status_code == 201, r.text
    return r.json()


def test_herstellerliste(api):
    fotl = manufacturer(api, " Fruit of the Loom ")
    assert fotl["name"] == "Fruit of the Loom"
    manufacturer(api, "B&C")
    assert api.post(URL, json={"name": "Fruit of the Loom"}).status_code == 409
    assert api.post(URL, json={"name": ""}).status_code == 422
    assert [m["name"] for m in api.get(URL).json()] == ["B&C", "Fruit of the Loom"]

    r = api.patch(f"{URL}/{fotl['id']}", json={"name": "Fruit of the Loom (Russell)"})
    assert r.status_code == 200 and r.json()["name"] == "Fruit of the Loom (Russell)"
    api.patch(f"{URL}/{fotl['id']}", json={"archived": True})
    assert [m["name"] for m in api.get(URL).json()] == ["B&C"]
    assert len(api.get(URL, params={"archived": True}).json()) == 2


def test_felder_am_artikel(api):
    fotl = manufacturer(api, "Fruit of the Loom")
    item = create(
        api,
        manufacturer_id=fotl["id"],
        msrp_gross="9.99",
        material="100 % Baumwolle, 165 g/m²\nRingspinn",
        print_details=" Siebdruck bis 30 × 40 cm, DTF ",
    )
    assert item["manufacturer_id"] == fotl["id"] and item["msrp_gross"] == "9.9900"
    assert item["material"].startswith("100 % Baumwolle")
    assert item["print_details"] == "Siebdruck bis 30 × 40 cm, DTF"

    url = f"/api/artikel/items/{item['id']}"
    r = api.patch(url, json={"msrp_gross": None, "material": "", "manufacturer_id": None})
    assert r.status_code == 200, r.text
    assert (r.json()["msrp_gross"], r.json()["material"], r.json()["manufacturer_id"]) == (
        None,
        None,
        None,
    )

    # unbekannter Hersteller, negative UVP
    r = api.patch(url, json={"manufacturer_id": "00000000-0000-0000-0000-000000000000"})
    assert r.status_code == 422 and "Hersteller" in r.text
    assert api.patch(url, json={"msrp_gross": "-1"}).status_code == 422

    # Liste nach Hersteller filtern
    api.patch(url, json={"manufacturer_id": fotl["id"]})
    create(api, name="Hoodie")
    hits = api.get("/api/artikel/items", params={"manufacturer_id": fotl["id"]}).json()
    assert [i["id"] for i in hits["items"]] == [item["id"]]


def test_varianten_uebernehmen_vom_grundartikel(api):
    fotl = manufacturer(api, "Fruit of the Loom")
    groesse = value_ids(attribute(api, "Größe", [("M", "M"), ("L", "L")]))
    base = create(api, manufacturer_id=fotl["id"], msrp_gross="12.00", material="Baumwolle")
    url = f"/api/artikel/items/{base['id']}"
    api.put(f"{url}/options", json=[{"value_id": v} for v in groesse.values()])
    assert api.post(f"{url}/variants/generate").status_code == 200

    variant_id = api.get(url).json()["variants"][0]["id"]
    variant = api.get(f"/api/artikel/items/{variant_id}").json()
    assert (variant["manufacturer_id"], variant["msrp_gross"], variant["material"]) == (
        fotl["id"],
        "12.0000",
        "Baumwolle",
    )
    # Änderung am Grundartikel geht an die Varianten, an der Variante selbst nicht
    api.patch(url, json={"print_details": "DTF", "msrp_gross": "14.00"})
    variant = api.get(f"/api/artikel/items/{variant_id}").json()
    assert (variant["print_details"], variant["msrp_gross"]) == ("DTF", "14.0000")
    r = api.patch(f"/api/artikel/items/{variant_id}", json={"material": "Polyester"})
    assert r.status_code == 422 and "Grundartikel" in r.text
