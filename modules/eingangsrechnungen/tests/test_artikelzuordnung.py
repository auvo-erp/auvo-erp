"""Artikelzuordnung der Positionen (0.4): automatisch über Artikelnummer des Lieferanten, EAN und
gelernte Bezeichnung, von Hand, „kein Artikel“, Lernen und Einkaufspreis beim Buchen.

Braucht das Modul Artikel (ab 0.3); ohne es werden die Tests übersprungen."""

import itertools

import pytest

pytest.importorskip("auvo_erp_artikel")

from auvo_erp_artikel import ArtikelModul  # noqa: E402
from conftest import PruefModul  # noqa: E402
from test_eingangsrechnungen import BASE, PDF, TODAY, supplier, upload  # noqa: E402

from auvo_erp_eingangsrechnungen import EingangsrechnungenModul  # noqa: E402
from auvo_erp_eingangsrechnungen.items import name_key  # noqa: E402

ITEMS = "/api/artikel/items"
_numbers = itertools.count(1)


@pytest.fixture
def module_candidates():
    return [
        ("artikel", lambda: ArtikelModul),
        ("eingangsrechnungen", lambda: EingangsrechnungenModul),
        ("pruef", lambda: PruefModul),
    ]


def item(api, name: str = "T-Shirt Basic", **values) -> dict:
    r = api.post(ITEMS, json={"name": name, "price_gross": "19.99"} | values)
    assert r.status_code == 201, r.text
    return r.json()


def line(name: str, price: str = "4.00", **values) -> dict:
    return {"name": name, "quantity": 10, "unit_price": price, "tax_rate": 19} | values


def draft(api, p: dict, lines: list[dict], **values) -> dict:
    data = {
        "lines": lines,
        "invoice_date": str(TODAY),
        "party_id": p["id"],
        "supplier_number": f"RE-{next(_numbers)}",
    }
    r = api.post(BASE, json=data | values)
    assert r.status_code == 201, r.text
    return r.json()


def book(api, inv: dict, lines: list[dict] | None = None) -> dict:
    if lines is not None:
        r = api.patch(f"{BASE}/{inv['id']}", json={"lines": lines})
        assert r.status_code == 200, r.text
    assert upload(api, inv, PDF + inv["id"].encode()).status_code == 201
    r = api.post(f"{BASE}/{inv['id']}/book")
    assert r.status_code == 200, r.text
    return r.json()


def test_bezeichnung_normalisiert():
    assert name_key("Versand 12.11.2026, DHL!") == name_key("versand  DHL 3.1.")
    assert name_key("Schraube M6") != name_key("Schraube M8")
    assert name_key("Porto (2026-11-03)") == "porto"


def test_von_hand_lernen_und_beim_naechsten_mal_erkennen(api):
    p = supplier(api)
    shirt = item(api)
    inv = draft(api, p, [line("Shirt weiß M"), line("Versandkosten 03.11.2026", "6.90")])
    assert inv["items_enabled"] is True
    assert [ln["item_id"] for ln in inv["lines"]] == [None, None]

    lines = [
        line("Shirt weiß M", item_id=shirt["id"], supplier_item_number="TS-1"),
        line("Versandkosten 03.11.2026", "6.90", no_item=True),
    ]
    booked = book(api, inv, lines)
    assert booked["lines"][0]["item_source"] == "manual"
    assert booked["lines"][0]["item_label"] == f"{shirt['number']} T-Shirt Basic"
    assert booked["lines"][1]["no_item"] is True

    # Einkaufspreis und Lieferantenartikel gelernt
    got = api.get(f"{ITEMS}/{shirt['id']}").json()
    assert got["purchase_price_net"] == "4.0000" and got["purchase_price_date"] == str(TODAY)
    sup = api.get(f"{ITEMS}/{shirt['id']}/suppliers").json()
    assert [(s["party_id"], s["supplier_number"]) for s in sup] == [(p["id"], "TS-1")]

    # nächster Beleg: Nummer, gelernte Bezeichnung und „kein Artikel“ greifen von selbst
    nxt = draft(
        api,
        p,
        [
            line("anderer Text", supplier_item_number="ts-1"),
            line("Shirt weiß M"),
            line("Versandkosten 01.12.2026", "6.90"),
            line("Neu"),
        ],
    )
    got = [(ln["item_id"], ln["item_source"], ln["no_item"]) for ln in nxt["lines"]]
    assert got == [
        (shirt["id"], "number", False),
        (shirt["id"], "learned", False),
        (None, "learned", True),
        (None, None, False),
    ]


def test_ean_und_lieferant_spaeter(api):
    shirt = item(api, ean="4006381333931")
    p = supplier(api)
    other = supplier(api, company_name="Andere GmbH")
    # Regel beim ersten Lieferanten lernen
    book(api, draft(api, p, [line("Polo", item_id=shirt["id"])]))
    # ohne Lieferant: nur die EAN greift
    inv = draft(api, {"id": None}, [line("Polo"), line("X", gtin="4006381333931")])
    assert [ln["item_source"] for ln in inv["lines"]] == [None, "ean"]
    # Lieferant nachträglich gewählt: Regel gilt nur für ihn
    r = api.patch(f"{BASE}/{inv['id']}", json={"party_id": other["id"], "lines": inv["lines"]})
    assert r.json()["lines"][0]["item_id"] is None
    r = api.patch(f"{BASE}/{inv['id']}", json={"party_id": p["id"], "lines": inv["lines"]})
    assert r.json()["lines"][0]["item_source"] == "learned"


def test_preis_nur_aus_rechnungen_in_gleicher_einheit(api):
    p = supplier(api)
    shirt = item(api)
    # Brutto-Beleg: Netto je Stück
    book(api, draft(api, p, [line("Shirt", "11.90", item_id=shirt["id"])], prices_gross=True))
    assert api.get(f"{ITEMS}/{shirt['id']}").json()["purchase_price_net"] == "10.0000"
    # andere Einheit (Karton) und Gutschrift ändern den Preis nicht
    book(api, draft(api, p, [line("Shirt", "90.00", item_id=shirt["id"], unit="SET")]))
    book(api, draft(api, p, [line("Shirt", "1.00", item_id=shirt["id"])], kind="credit_note"))
    assert api.get(f"{ITEMS}/{shirt['id']}").json()["purchase_price_net"] == "10.0000"


def test_pruefung(api):
    p = supplier(api)
    shirt = item(api)
    r = api.post(BASE, json={"party_id": p["id"], "lines": [line("A", item_id=p["id"])]})
    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"] == ["body", "lines", 0, "item_id"]
    both = line("A", item_id=shirt["id"], no_item=True)
    assert api.post(BASE, json={"party_id": p["id"], "lines": [both]}).status_code == 422
    hits = api.get("/api/eingangsrechnungen/items", params={"q": "Shirt"}).json()
    assert [h["id"] for h in hits] == [shirt["id"]]


def test_ohne_modul_artikel(api):
    shirt = item(api)
    p = supplier(api)
    r = api.post("/api/modules/artikel/deactivate", json={})
    assert r.status_code == 200, r.text
    inv = draft(api, p, [line("Shirt")])
    assert inv["items_enabled"] is False
    r = api.post(BASE, json={"party_id": p["id"], "lines": [line("A", item_id=shirt["id"])]})
    assert r.status_code == 422 and "nicht aktiv" in r.text
    assert api.get("/api/eingangsrechnungen/items", params={"q": "Shirt"}).json() == []
    book(api, inv)  # Buchen geht wie bisher
