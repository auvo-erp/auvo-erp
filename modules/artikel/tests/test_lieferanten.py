"""Lieferantenartikel: Pflege an der Artikelseite, Erkennen und Lernen über `public`,
Einkaufspreis nach Datum."""

from auvo_erp.testing import CSRF, add_user, assign_role, login, make_app
from fastapi.testclient import TestClient
from test_artikel import create

SUPPLIER = {
    "kind": "company",
    "company_name": "Textil Großhandel Nord GmbH",
    "is_customer": False,
    "is_supplier": True,
}


def supplier(api, name: str = "Textil Großhandel Nord GmbH") -> str:
    r = api.post("/api/parties", json=SUPPLIER | {"company_name": name})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def learn(api, item: dict, party: str, **params) -> None:
    r = api.post(
        "/api/pruef/learn",
        params={"item_id": item["id"], "party_id": party, **params},
        headers=CSRF,
    )
    assert r.status_code == 200, r.text


def match(api, party: str, **params) -> dict:
    return api.get("/api/pruef/match", params={"party_id": party, **params}).json()


def suppliers(api, item: dict) -> list[dict]:
    r = api.get(f"/api/artikel/items/{item['id']}/suppliers")
    assert r.status_code == 200, r.text
    return r.json()


def test_pflegen_an_der_artikelseite(api):
    item = create(api)
    party = supplier(api)
    url = f"/api/artikel/items/{item['id']}/suppliers"
    r = api.post(url, json={"party_id": party, "supplier_number": " TS-100 "})
    assert r.status_code == 201, r.text
    row = r.json()
    assert row["supplier_number"] == "TS-100"
    assert row["party_name"] == "Textil Großhandel Nord GmbH" and row["party_number"]
    # derselbe Lieferant ein zweites Mal: Konflikt
    assert api.post(url, json={"party_id": party}).status_code == 409
    # unbekannter Lieferant: Fehler am Feld
    r = api.post(url, json={"party_id": item["id"]})
    assert r.status_code == 422 and "party_id" in r.text
    # dieselbe Nummer beim selben Lieferanten an einem anderen Artikel: Konflikt
    other = create(api, name="Polo")
    r = api.post(
        f"/api/artikel/items/{other['id']}/suppliers",
        json={"party_id": party, "supplier_number": "TS-100"},
    )
    assert r.status_code == 409 and "anderen Artikel" in r.json()["detail"]

    r = api.patch(f"/api/artikel/supplier-items/{row['id']}", json={"supplier_number": ""})
    assert r.status_code == 200 and r.json()["supplier_number"] is None
    assert api.delete(f"/api/artikel/supplier-items/{row['id']}").status_code == 204
    assert suppliers(api, item) == []


def test_erkennen_nach_nummer_und_ean(api):
    shirt = create(api, ean="4006381333931")
    polo = create(api, name="Polo")
    party, other = supplier(api), supplier(api, "Andere GmbH")
    learn(api, shirt, party, number="TS-100")
    assert match(api, party, number="ts-100") == {"number": shirt["number"], "ean": None}
    # Nummer gilt nur beim Lieferanten, der sie vergibt
    assert match(api, other, number="TS-100")["number"] is None
    # EAN eindeutig: erkannt; ungültige EAN: nichts
    assert match(api, other, ean="4006381333931")["ean"] == shirt["number"]
    assert match(api, other, ean="123")["ean"] is None
    # Nummer wandert zu einem anderen Artikel, wenn sie dort gelernt wird
    learn(api, polo, party, number="TS-100")
    assert match(api, party, number="TS-100")["number"] == polo["number"]
    assert suppliers(api, shirt)[0]["supplier_number"] is None
    # archivierte Artikel werden nicht erkannt
    api.patch(f"/api/artikel/items/{polo['id']}", json={"archived": True})
    assert match(api, party, number="TS-100")["number"] is None


def test_einkaufspreis_nur_vom_neuesten_beleg(api):
    item = create(api)
    party = supplier(api)
    learn(api, item, party, price="4.5", day="2026-11-10")
    got = api.get(f"/api/artikel/items/{item['id']}").json()
    assert (got["purchase_price_net"], got["purchase_price_date"]) == ("4.5000", "2026-11-10")
    # älterer Beleg danach gebucht: Preis bleibt, Nummer wird trotzdem gelernt
    learn(api, item, party, price="3.9", day="2026-10-01", number="TS-1")
    got = api.get(f"/api/artikel/items/{item['id']}").json()
    assert got["purchase_price_net"] == "4.5000"
    row = suppliers(api, item)[0]
    assert (row["last_price_net"], row["supplier_number"]) == ("4.5000", "TS-1")
    # neuerer Beleg eines anderen Lieferanten: Einkaufspreis folgt
    learn(api, item, supplier(api, "Andere GmbH"), price="4.1", day="2026-12-01")
    got = api.get(f"/api/artikel/items/{item['id']}").json()
    assert (got["purchase_price_net"], got["purchase_price_date"]) == ("4.1000", "2026-12-01")
    assert [r["last_price_net"] for r in suppliers(api, item)] == ["4.1000", "4.5000"]


def test_einkaufspreis_von_hand_setzt_datum(api):
    item = create(api)
    r = api.patch(f"/api/artikel/items/{item['id']}", json={"purchase_price_net": "2.5"})
    assert r.json()["purchase_price_date"] is not None
    r = api.patch(f"/api/artikel/items/{item['id']}", json={"purchase_price_net": None})
    assert r.json()["purchase_price_date"] is None


def test_rechte(api, db_url, tenant_id, module_candidates):
    item = create(api)
    party = supplier(api)
    leser = add_user(db_url, tenant_id, "leser@example.com")
    assign_role(db_url, tenant_id, leser, "readonly")
    with TestClient(make_app(db_url, module_candidates), headers=CSRF) as c:
        login(c, "leser@example.com")
        url = f"/api/artikel/items/{item['id']}/suppliers"
        assert c.get(url).status_code == 200
        assert c.post(url, json={"party_id": party}).status_code == 403


def test_datenschutz_auskunft_und_loeschung(api):
    party = supplier(api)
    item = create(api)
    r = api.post(
        f"/api/artikel/items/{item['id']}/suppliers",
        json={"party_id": party, "supplier_number": "TS-1"},
    )
    assert r.status_code == 201, r.text
    url = f"/api/privacy/parties/{party}"
    sections = {s["label"]: s["items"] for s in api.get(f"{url}/access").json()["sections"]}
    assert any("Einkaufspreise (1)" in i["title"] for x in sections.values() for i in x)
    data = api.get(f"{url}/erasure").json()
    assert data["result"] == "delete"
    body = {"fingerprint": data["fingerprint"], "number": data["number"]}
    r = api.post(f"{url}/erasure", json=body)
    assert r.status_code == 200, r.text
    assert r.json()["kind"] == "deleted"
    assert suppliers(api, item) == []
