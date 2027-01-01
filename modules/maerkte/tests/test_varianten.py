"""Varianten eines Artikels als ein Produkt der App."""

from itertools import count

from test_maerkte import M, connect, detail, item, market, ok, product, purchase
from test_sortiment import push, put, rows

from auvo_erp_maerkte import pos

CODES = count(1)


def shirt(api, number="S-1", **attributes) -> tuple[str, dict[str, str]]:
    """Grundartikel mit allen Kombinationen; Rückgabe: ID und Varianten nach Bezeichnung."""
    base = item(api, number, "20.00")
    chosen = []
    for name, labels in attributes.items():
        values = [
            {"label": v, "code": f"C{next(CODES)}", "position": i} for i, v in enumerate(labels)
        ]
        made = ok(api.post("/api/artikel/attributes", json={"name": name, "values": values}), 201)
        chosen += [{"value_id": v["id"]} for v in made["values"]]
    url = f"/api/artikel/items/{base}"
    ok(api.put(f"{url}/options", json=chosen))
    ok(api.post(f"{url}/variants/generate"))
    return base, {v["variant_label"]: v["id"] for v in ok(api.get(url))["variants"]}


def quantities(api, m, items: dict, code=204):
    body = {"items": [{"item_id": k, "quantity": v} for k, v in items.items()]}
    return ok(api.put(f"{M}/markets/{m['id']}/assortment", json=body), code)


def state(api, m) -> dict:
    return {r["variant_label"] or r["number"]: r["app"] for r in rows(api, m)}


def shirts(fake) -> list[dict]:
    return [p for p in fake.products.values() if p["name"] == "Artikel S-1"]


def test_ein_produkt_mit_merkmalen(api, fake):
    m = market(api)
    base, v = shirt(api, Farbe=["Rot", "Blau"], Größe=["M", "L"])
    connect(api, fake)
    put(api, m, item(api, "T-1"))
    quantities(api, m, {i: 3 for i in v.values()})
    put(api, m, v["Rot / L"], price="25.00")
    assert push(api, m) == {"created": 4, "updated": 0, "unchanged": 0}
    [p] = shirts(fake)
    # Reihenfolge wie im ERP, nicht alphabetisch
    assert p["variantOptionDefinitions"]["definitions"] == [
        {"name": "Farbe", "properties": [{"value": "Rot"}, {"value": "Blau"}]},
        {"name": "Größe", "properties": [{"value": "M"}, {"value": "L"}]},
    ]
    by = {x["name"]: x for x in p["variants"]}
    assert set(by) == set(v)
    assert by["Rot / L"]["options"] == [
        {"name": "Farbe", "value": "Rot"},
        {"name": "Größe", "value": "L"},
    ]
    assert {n: x["price"]["amount"] for n, x in by.items()} == {
        "Rot / M": 2000, "Rot / L": 2500, "Blau / M": 2000, "Blau / L": 2000,
    }  # fmt: skip
    assert len({x["sku"] for x in by.values()}) == len({x["uuid"] for x in by.values()}) == 4
    assert push(api, m)["unchanged"] == 4
    assert set(state(api, m).values()) == {"current"}
    row = next(r for r in rows(api, m) if r["variant_label"] == "Rot / L")
    assert (row["parent_id"], row["parent_name"], row["single"]) == (base, "Artikel S-1", None)
    # Verkauf ohne Nummer: über die Kennung der Variante
    line = product(2500, variantUuid=by["Rot / L"]["uuid"], variantName="Rot / L")
    fake.purchases = [purchase(1, "2026-10-03T10:00:00", [line])]
    ok(api.post(f"{M}/markets/{m['id']}/fetch"))
    assert detail(api, m)["sales"][0]["lines"][0]["item_id"] == v["Rot / L"]


def test_variante_entfernt_und_wieder_dabei(api, fake):
    m = market(api)
    _, v = shirt(api, Größe=["S", "M", "L"])
    connect(api, fake)
    quantities(api, m, {v["S"]: 1, v["M"]: 1})
    push(api, m)
    before = {x["name"]: x["uuid"] for x in shirts(fake)[0]["variants"]}
    assert set(before) == {"S", "M"}
    quantities(api, m, {v["S"]: None, v["L"]: 2})
    assert state(api, m) == {"M": "changed", "L": "missing"}
    assert push(api, m)["updated"] == 1
    [p] = shirts(fake)
    assert [x["name"] for x in p["variants"]] == ["M", "L"]
    assert [r["variant_label"] for r in rows(api, m)] == ["M", "L"]  # nicht nach Nummer
    assert p["variantOptionDefinitions"]["definitions"][0]["properties"] == [
        {"value": "M"},
        {"value": "L"},
    ]
    # ein Verkauf der entfernten Variante gehört weiter zu ihr
    line = product(2000, variantUuid=before["S"])
    fake.purchases = [purchase(1, "2026-10-03T10:00:00", [line])]
    ok(api.post(f"{M}/markets/{m['id']}/fetch"))
    assert detail(api, m)["sales"][0]["lines"][0]["item_id"] == v["S"]
    # wieder dabei: dieselbe Kennung
    quantities(api, m, {v["S"]: 1})
    push(api, m)
    assert {x["name"]: x["uuid"] for x in shirts(fake)[0]["variants"]}["S"] == before["S"]
    # archiviert: fehlt beim nächsten Übertragen
    ok(api.patch(f"/api/artikel/items/{v['S']}", json={"archived": True}))
    assert push(api, m)["updated"] == 1
    assert {x["name"] for x in shirts(fake)[0]["variants"]} == {"M", "L"}


def test_abbruch_legt_nichts_doppelt_an(api, fake):
    m = market(api)
    _, v = shirt(api, Größe=["S", "M"])
    connect(api, fake)
    quantities(api, m, {i: 1 for i in v.values()})
    fake.refuse = "Artikel S-1"
    assert "Artikel S-1" in push(api, m, 409)["detail"]
    assert set(state(api, m).values()) == {"missing"}
    fake.refuse = None
    assert push(api, m)["created"] == 3
    # Antwort verloren: Die App hat das Produkt, das ERP weiß es nicht
    [p] = shirts(fake)
    quantities(api, m, {v["S"]: None})
    del fake.products[p["uuid"]]
    assert push(api, m)["updated"] == 1
    assert [x["uuid"] for x in shirts(fake)] == [p["uuid"]]


def test_grenzen_der_app(api, fake, monkeypatch):
    m = market(api)
    _, v = shirt(api, A=["1"], B=["2"], C=["3"], D=["4", "5"])
    connect(api, fake)
    quantities(api, m, {i: 1 for i in v.values()})
    assert {r["single"] for r in rows(api, m)} == {"Die App erlaubt höchstens 3 Merkmale"}
    assert push(api, m)["created"] == 4  # zwei einzelne, dazu „Sonstiges“ und „Anzahlung“
    assert set(state(api, m).values()) == {"current"}
    n = market(api, name="Nächster", date_from="2027-10-01", date_to="2027-10-02")
    _, w = shirt(api, "S-2", Größe=["S", "M"])
    quantities(api, n, {i: 1 for i in w.values()})
    monkeypatch.setattr(pos, "MAX_VARIANTS", 1)
    assert {r["single"] for r in rows(api, n)} == {"Die App erlaubt höchstens 1 Varianten"}


def test_frueher_einzeln_uebertragen(api, fake, monkeypatch):
    m = market(api)
    _, v = shirt(api, Größe=["S", "M"])
    connect(api, fake)
    quantities(api, m, {i: 1 for i in v.values()})
    with monkeypatch.context() as c:
        c.setattr(pos, "MAX_OPTIONS", 0)  # wie vor 0.82: jede Variante einzeln
        assert push(api, m)["created"] == 4
    old = next(p for p in fake.products.values() if p["name"] == "Artikel S-1 (S)")
    url = f"{M}/leftovers"
    assert ok(api.get(url)) == []  # das gemeinsame Produkt gibt es noch nicht
    assert set(state(api, m).values()) == {"missing"}
    assert push(api, m) == {"created": 1, "updated": 0, "unchanged": 2}
    assert {x["name"] for x in ok(api.get(url))} == {"Artikel S-1 (S)", "Artikel S-1 (M)"}
    ok(api.delete(url), 204)
    assert ok(api.get(url)) == []
    assert set(state(api, m).values()) == {"current"}
    # alte Kennung zählt weiter
    line = product(2000, variantUuid=old["variants"][0]["uuid"])
    fake.purchases = [purchase(1, "2026-10-03T10:00:00", [line])]
    ok(api.post(f"{M}/markets/{m['id']}/fetch"))
    assert detail(api, m)["sales"][0]["lines"][0]["item_id"] == v["S"]


def test_einzeln_uebertragen_und_nicht_mehr_dabei(api, fake, monkeypatch):
    m = market(api)
    _, v = shirt(api, Größe=["S", "M"])
    connect(api, fake)
    quantities(api, m, {i: 1 for i in v.values()})
    with monkeypatch.context() as c:
        c.setattr(pos, "MAX_OPTIONS", 0)
        push(api, m)
    # „S“ kommt nie in das gemeinsame Produkt, steht aber noch einzeln in der App
    quantities(api, m, {v["S"]: None})
    push(api, m)
    found = {x["name"] for x in ok(api.get(f"{M}/leftovers"))}
    assert found == {"Artikel S-1 (S)", "Artikel S-1 (M)"}


def test_kleinunternehmer(api, fake):
    ok(api.put("/api/company", json={"company_name": "Muster", "small_business": True}))
    m = market(api)
    _, v = shirt(api, Größe=["S", "M"])
    connect(api, fake)
    quantities(api, m, {i: 1 for i in v.values()})
    push(api, m)
    [p] = shirts(fake)
    assert {p["vatPercentage"], *(x["vatPercentage"] for x in p["variants"])} == {"0"}


def test_mengen_und_auswahl(api, fake):
    m = market(api)
    base, v = shirt(api, Größe=["S", "M", "L"])
    cup = item(api, "T-1")
    found = ok(api.get(f"{M}/items/{base}/variants"))
    assert [(x["id"], x["label"]) for x in found] == [(v[k], k) for k in ("S", "M", "L")]
    assert ok(api.get(f"{M}/items/{cup}/variants")) == []

    def search(q, **params):
        hits = ok(api.get(f"{M}/items", params={"q": q} | params))
        return [(h["id"], h["has_variants"]) for h in hits]

    # Sortiment: mehrere passende Varianten als ein Treffer, eine einzelne direkt
    assert search("Artikel", grouped=True) == [(base, True), (cup, False)]
    assert search(found[0]["number"], grouped=True) == [(v["S"], False)]
    # Zuordnung von Verkäufen: weiter jede Variante
    assert {i for i, _ in search("Artikel")} == {cup, *v.values()}
    put(api, m, v["S"], quantity=1, price="9.00", packed=True)
    quantities(api, m, {v["S"]: 4, v["M"]: 2, v["L"]: None})
    by = {r["variant_label"]: r for r in rows(api, m)}
    assert set(by) == {"S", "M"}
    assert (by["S"]["quantity"], by["S"]["price"], by["S"]["packed"]) == ("4.000", "9.00", True)
    # alles oder nichts; der Grundartikel selbst geht nicht
    assert "Variante" in str(quantities(api, m, {v["L"]: 1, base: 1}, 422))
    quantities(api, m, {v["S"]: 0}, 422)
    assert {r["variant_label"] for r in rows(api, m)} == {"S", "M"}
