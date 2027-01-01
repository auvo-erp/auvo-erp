"""Einkaufskonto am Artikel (Modul Buchhaltung, optional)."""

import pytest
from test_artikel import create
from test_varianten import attribute, value_ids

from auvo_erp_artikel import ArtikelModul


def test_ohne_modul_konten(api):
    """Ohne Konten gibt es keine Konten zur Auswahl und kein Einkaufskonto."""
    assert api.get("/api/artikel/accounts").json() == []
    r = api.post("/api/artikel/items", json={"name": "Folie", "purchase_account": "3400"})
    assert r.status_code == 422
    assert r.json()["detail"][0]["msg"] == "Modul Buchhaltung ist nicht aktiv"
    r = api.post("/api/artikel/items", json={"name": "Folie", "purchase_account": ""})
    assert r.status_code == 201 and r.json()["purchase_account"] is None


class TestMitKonten:
    @pytest.fixture
    def module_candidates(self):
        konten = pytest.importorskip("auvo_erp_buchhaltung")
        return [("artikel", lambda: ArtikelModul), ("buchhaltung", lambda: konten.BuchhaltungModul)]

    def test_einkaufskonto_pruefen_und_an_varianten(self, api):
        accounts = api.get("/api/artikel/accounts").json()
        assert {
            "number": "3400",
            "label": "Wareneingang 19 % Vorsteuer",
            "group": "expense",
            "hidden": False,
        } in accounts
        r = api.post("/api/artikel/items", json={"name": "Folie", "purchase_account": "1234"})
        assert r.status_code == 422
        assert r.json()["detail"][0]["loc"] == ["body", "purchase_account"]
        assert r.json()["detail"][0]["msg"] == "Konto 1234 gibt es nicht"
        r = api.post("/api/artikel/items", json={"name": "Folie", "purchase_account": "x"})
        assert r.status_code == 422

        item = create(api, name="T-Shirt", purchase_account="3400")
        assert item["purchase_account"] == "3400"
        r = api.patch(f"/api/artikel/items/{item['id']}", json={"purchase_account": "3200"})
        assert r.status_code == 200 and r.json()["purchase_account"] == "3200"
        r = api.patch(f"/api/artikel/items/{item['id']}", json={"purchase_account": "9999"})
        assert r.status_code == 422
        # ausgeblendete Konten bleiben gültig (bestehende Zuordnungen)
        api.patch("/api/konten/accounts/3200", json={"hidden": True})
        r = api.patch(f"/api/artikel/items/{item['id']}", json={"notes": "x"})
        assert r.status_code == 200 and r.json()["purchase_account"] == "3200"

    def test_varianten_uebernehmen_das_konto(self, api):
        groesse = value_ids(attribute(api, "Größe", [("M", "M"), ("L", "L")]))
        base = create(api, purchase_account="3400")
        url = f"/api/artikel/items/{base['id']}"
        api.put(f"{url}/options", json=[{"value_id": v} for v in groesse.values()])
        api.post(f"{url}/variants/generate")
        variant = api.get(url).json()["variants"][0]
        vurl = f"/api/artikel/items/{variant['id']}"
        assert api.get(vurl).json()["purchase_account"] == "3400"
        assert api.patch(vurl, json={"purchase_account": "3200"}).status_code == 422
        api.patch(url, json={"purchase_account": "3200"})
        assert api.get(vurl).json()["purchase_account"] == "3200"
