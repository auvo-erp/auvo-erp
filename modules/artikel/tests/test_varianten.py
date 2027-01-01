"""Varianten (Merkmale, Aufpreise, Generator), Staffelpreise und die Schnittstelle für Belege."""

from test_artikel import create


def attribute(api, name: str, values: list[tuple[str, str]], position: int = 0) -> dict:
    r = api.post(
        "/api/artikel/attributes",
        json={
            "name": name,
            "position": position,
            "values": [{"label": label, "code": code} for label, code in values],
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def value_ids(attr: dict) -> dict[str, str]:
    return {v["code"]: v["id"] for v in attr["values"]}


def test_merkmale(api):
    groesse = attribute(api, "Größe", [("M", "m"), ("L", "L")])
    assert [v["code"] for v in groesse["values"]] == ["L", "M"]  # Kürzel groß, nach Name
    assert api.post("/api/artikel/attributes", json={"name": "Größe"}).status_code == 409
    r = api.post(
        "/api/artikel/attributes",
        json={"name": "Farbe", "values": [{"label": "Rot", "code": "RT"}] * 2},
    )
    assert r.status_code == 422
    url = f"/api/artikel/attributes/{groesse['id']}/values"
    assert api.post(url, json={"label": "XL", "code": "xl", "position": 3}).status_code == 201
    assert api.post(url, json={"label": "Extra", "code": "XL"}).status_code == 409
    assert api.post(url, json={"label": "X", "code": "X-L"}).status_code == 422


def test_varianten_erzeugen_und_preise(api):
    groesse = value_ids(attribute(api, "Größe", [("M", "M"), ("XL", "XL")], position=1))
    farbe = value_ids(attribute(api, "Farbe", [("Rot", "RT"), ("Blau", "BL")], position=2))
    base = create(api, price_gross="20")
    url = f"/api/artikel/items/{base['id']}"

    r = api.post(f"{url}/variants/generate")
    assert r.status_code == 422  # noch keine Ausprägungen gewählt

    r = api.put(
        f"{url}/options",
        json=[
            {"value_id": groesse["M"]},
            {"value_id": groesse["XL"], "surcharge_kind": "amount", "surcharge": "2.5"},
            {"value_id": farbe["RT"], "surcharge_kind": "percent", "surcharge": "10"},
        ],
    )
    assert r.status_code == 200, r.text
    r = api.post(f"{url}/variants/generate")
    assert r.json() == {"created": 2, "existing": 0}
    item = api.get(url).json()
    variants = {v["number"]: v for v in item["variants"]}
    assert set(variants) == {"10001-M-RT", "10001-XL-RT"}
    assert variants["10001-XL-RT"]["variant_label"] == "XL / Rot"
    assert variants["10001-XL-RT"]["price_gross"] == "24.5000"  # 20 + 2,50 + 10 %
    assert variants["10001-M-RT"]["price_gross"] == "22.0000"

    # weitere Ausprägung: erneut erzeugen legt nur die fehlenden an
    api.put(
        f"{url}/options",
        json=[
            {"value_id": groesse["M"]},
            {"value_id": groesse["XL"], "surcharge_kind": "amount", "surcharge": "2.5"},
            {"value_id": farbe["RT"], "surcharge_kind": "percent", "surcharge": "10"},
            {"value_id": farbe["BL"]},
        ],
    )
    assert api.post(f"{url}/variants/generate").json() == {"created": 2, "existing": 2}

    # einzelne Variante abschalten: bleibt beim erneuten Erzeugen abgeschaltet
    mbl = next(v for v in api.get(url).json()["variants"] if v["number"] == "10001-M-BL")
    vurl = f"/api/artikel/items/{mbl['id']}"
    api.patch(vurl, json={"archived": True})
    assert api.post(f"{url}/variants/generate").json() == {"created": 0, "existing": 4}

    listed = api.get("/api/artikel/items").json()["items"]
    assert [(i["number"], i["variant_count"]) for i in listed] == [("10001", 3)]
    assert api.get("/api/artikel/items", params={"q": "10001-XL"}).json()["total"] == 1
    flat = api.get("/api/artikel/items", params={"variants": True}).json()
    assert flat["total"] == 4  # Grundartikel und drei aktive Varianten

    # Grundpreis ändern: Varianten folgen; Preis von Hand bleibt
    xlrt = next(v for v in api.get(url).json()["variants"] if v["number"] == "10001-XL-RT")
    r = api.patch(f"/api/artikel/items/{xlrt['id']}", json={"price_gross": "30"})
    assert r.json()["price_manual"] is True and r.json()["parent_number"] == "10001"
    api.patch(url, json={"price_gross": "40", "name": "T-Shirt Neu", "tax_rate": 7})
    variants = {v["number"]: v for v in api.get(url).json()["variants"]}
    assert variants["10001-M-RT"]["price_gross"] == "44.0000"
    assert variants["10001-XL-RT"]["price_gross"] == "30.0000"
    child = api.get(f"/api/artikel/items/{xlrt['id']}").json()
    assert child["name"] == "T-Shirt Neu" and child["tax_rate"] == "7.00"
    r = api.patch(f"/api/artikel/items/{xlrt['id']}", json={"price_manual": False})
    assert r.json()["price_gross"] == "46.5000" and r.json()["price_manual"] is False

    # Varianten übernehmen Bezeichnung und Steuersatz vom Grundartikel
    r = api.patch(f"/api/artikel/items/{xlrt['id']}", json={"name": "Anders", "unit": "HUR"})
    assert r.status_code == 422
    assert {tuple(d["loc"]) for d in r.json()["detail"]} == {("body", "name"), ("body", "unit")}
    assert api.patch(url, json={"price_manual": True}).status_code == 422


def test_staffeln_und_schnittstelle_fuer_belege(api):
    groesse = value_ids(attribute(api, "Größe", [("S", "S"), ("XL", "XL")]))
    base = create(api, price_gross="20")
    single = create(api, name="Wimpel", price_gross="8.5")
    url = f"/api/artikel/items/{base['id']}"
    api.put(
        f"{url}/options",
        json=[{"value_id": groesse["S"]}, {"value_id": groesse["XL"], "surcharge": "3"}],
    )
    api.post(f"{url}/variants/generate")
    variants = {v["number"]: v["id"] for v in api.get(url).json()["variants"]}

    r = api.put(f"{url}/tiers", json=[{"min_qty": "1", "price_gross": "19"}])
    assert r.status_code == 422
    r = api.put(
        f"{url}/tiers",
        json=[{"min_qty": "50", "price_gross": "15"}, {"min_qty": "10", "price_gross": "18"}],
    )
    assert [t["min_qty"] for t in r.json()["tiers"]] == ["10.000", "50.000"]
    r = api.put(f"/api/artikel/items/{variants['10001-S']}/tiers", json=[])
    assert r.status_code == 422  # Staffeln nur am Grundartikel

    def price(item_id, qty):
        r = api.get(f"/api/artikel/items/{item_id}/price", params={"quantity": qty})
        assert r.status_code == 200, r.text
        return r.json()["unit_price_gross"]

    assert price(base["id"], 1) == "20.0000"
    assert price(base["id"], 10) == "18.0000"
    assert price(variants["10001-XL"], 50) == "18.0000"  # 15 + 3

    # Belegzeilen: Menge zählt über alle Varianten desselben Grundartikels
    r = api.post(
        "/api/pruef/prices",
        json=[[variants["10001-S"], "6"], [variants["10001-XL"], "4"], [single["id"], "10"]],
    )
    assert r.json() == ["18.0000", "21.0000", "8.5000"]

    found = api.get("/api/pruef/search", params={"q": ""}).json()
    # Grundartikel mit Varianten ist selbst nicht verkaufbar, seine Varianten schon
    assert [f["number"] for f in found] == ["10001-S", "10001-XL", "10002"]
    assert found[0] == {"number": "10001-S", "name": "T-Shirt Basic (S)", "unit": "Stück"}
    assert api.get(f"/api/pruef/item/{single['id']}").json() == {
        "number": "10002",
        "name": "Wimpel",
    }


def test_globale_suche(api):
    groesse = value_ids(attribute(api, "Größe", [("S", "S"), ("XL", "XL")]))
    base = create(api, name="Polo")
    url = f"/api/artikel/items/{base['id']}"
    api.put(f"{url}/options", json=[{"value_id": v} for v in groesse.values()])
    api.post(f"{url}/variants/generate")
    service = create(api, name="Polo besticken", kind="service")

    def find(q: str) -> dict[str, list[dict]]:
        groups = api.post("/api/search", json={"q": q}).json()["groups"]
        return {g["key"]: g["hits"] for g in groups}

    hits = find("polo")
    assert [h["path"] for h in hits["artikel.product"]] == [f"/artikel/{base['id']}"]
    assert [h["path"] for h in hits["artikel.service"]] == [f"/artikel/leistungen/{service['id']}"]
    # genaue Nummer einer Variante: diese zuerst, danach der Grundartikel
    first, second = find("10001-xl")["artikel.product"]
    assert first["number"] == "10001-XL" and first["exact"] is True and first["subtitle"] == "XL"
    assert second["id"] == base["id"]
