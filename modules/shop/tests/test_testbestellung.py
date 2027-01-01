"""Testbestellungen wieder entfernen (0.52): `auvo-erp shop remove-test-order`."""

from decimal import Decimal

import pytest
from auvo_erp import cli
from test_shop import ProductData, connection, item, order, seed_stock, shop, shop_orders, sync

from auvo_erp_shop import cleanup

__all__ = ["shop"]  # Fixture aus test_shop


def run(*args) -> int:
    return cli.main(["shop", "remove-test-order", *args])


def stock(api, item_id) -> Decimal:
    return Decimal(
        api.get("/api/lager/stock/items", params={"ids": item_id}).json()[item_id]["stock"]
    )


def audit(api) -> list[str]:
    return [e["action"] for e in api.get("/api/audit", params={"limit": 200}).json()["items"]]


def test_bestellung_mit_auftrag_lager_und_kunde_entfernen(api, shop, capsys):
    tasse = item(api, number="TASSE")
    seed_stock(api, tasse["id"], 10)
    shop.products = [ProductData("p-TASSE", sku="TASSE", name="Tasse")]
    shop.orders = [order()]
    conn = connection(api)
    sync(api, conn)
    [row] = shop_orders(api)
    order_id = row["order_id"]
    party_id = api.get(f"/api/auftraege/orders/{order_id}").json()["party_id"]
    r = api.post(f"/api/auftraege/orders/{order_id}/status", json={"status": "done"})
    assert r.status_code == 200, r.text
    assert stock(api, tasse["id"]) == 8  # Abgang gebucht

    # Probelauf ändert nichts
    assert run("SW-o1", "--dry-run") == 0
    out = capsys.readouterr().out
    assert "Probelauf" in out and "würde: Auftrag" in out and "Kunde" in out
    assert api.get(f"/api/auftraege/orders/{order_id}").status_code == 200
    assert stock(api, tasse["id"]) == 8

    assert run("SW-o1") == 0
    out = capsys.readouterr().out
    assert "entfernt (mit Belegen und Lagerbewegungen)" in out
    assert "Muster GmbH entfernt" in out
    assert api.get(f"/api/auftraege/orders/{order_id}").status_code == 404
    assert api.get(f"/api/parties/{party_id}").status_code == 404
    assert shop_orders(api) == []
    assert stock(api, tasse["id"]) == 10  # wie vor der Bestellung
    actions = audit(api)
    assert "shop.order.removed" in actions and "auftraege.order.removed" in actions

    # nicht mehr vorhanden
    assert run("SW-o1") == 1
    assert "nicht gefunden" in capsys.readouterr().err


def test_vorhandener_kunde_bleibt(api, shop, capsys):
    known = api.post(
        "/api/parties",
        json={"kind": "company", "company_name": "Muster GmbH", "email": "einkauf@muster.example"},
    ).json()
    item(api, number="TASSE")
    shop.orders = [order()]
    sync(api, connection(api))
    assert run("SW-o1") == 0
    out = capsys.readouterr().out
    assert "bleibt: bestand schon vorher" in out
    assert api.get(f"/api/parties/{known['id']}").status_code == 200
    assert shop_orders(api) == []


def test_kunde_mit_weiterer_bestellung_bleibt(api, shop, capsys):
    item(api, number="TASSE")
    shop.orders = [order("o1"), order("o2")]
    sync(api, connection(api))
    party_id = api.get(f"/api/auftraege/orders/{shop_orders(api)[0]['order_id']}").json()[
        "party_id"
    ]
    assert run("SW-o1") == 0
    assert "bleibt: auftraege_orders.party_id: 1" in capsys.readouterr().out
    assert api.get(f"/api/parties/{party_id}").status_code == 200
    assert [r["number"] for r in shop_orders(api)] == ["SW-o2"]


class _Invoices:
    def __init__(self, numbers):
        self.numbers = numbers

    async def invoices_for_order(self, session, order_id):
        return [type("Info", (), {"number": n})() for n in self.numbers]


def test_mit_rechnung_bricht_ab(api, shop, capsys, monkeypatch):
    item(api, number="TASSE")
    shop.orders = [order()]
    sync(api, connection(api))
    monkeypatch.setattr(cleanup, "rechnungen", _Invoices(["RE2026-0001", None]))
    assert run("SW-o1") == 1
    assert "Rechnungen (RE2026-0001, Entwurf)" in capsys.readouterr().err
    [row] = shop_orders(api)
    assert api.get(f"/api/auftraege/orders/{row['order_id']}").status_code == 200


@pytest.mark.parametrize("extra", [[], ["--connection", "Anderer"]])
def test_mehrere_shops_brauchen_die_verbindung(api, shop, capsys, extra):
    item(api, number="TASSE")
    shop.orders = [order()]
    sync(api, connection(api))
    sync(api, connection(api, name="Anderer", base_url="https://zwei.example.com"))
    if not extra:
        assert run("SW-o1") == 1
        assert "--connection" in capsys.readouterr().err
    else:
        assert run("SW-o1", *extra) == 0
        assert [r["connection_name"] for r in shop_orders(api)] == ["Testshop"]
