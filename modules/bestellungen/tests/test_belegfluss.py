"""Belegfluss im Einkauf und vom Auftrag in den Einkauf, offene Enden (seit 0.75)."""

from datetime import date, timedelta

import pytest
from auvo_erp_rechnungen import RechnungenModul
from conftest import deliver, item, ok, order, place, sales_order, sql, supplier
from test_rechnungen import ER, bill, book, link


@pytest.fixture
def module_candidates(module_candidates):
    return [*module_candidates, ("rechnungen", lambda: RechnungenModul)]


def flow(api, kind: str, id_: str) -> dict:
    return ok(api.get(f"/api/flow/{kind}/{id_}"))


def docs(data: dict) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for g in data["groups"]:
        for d in g["docs"]:
            out.setdefault(d["kind"], []).append(d["id"])
    return out


def steps(data: dict) -> dict[str, str | None]:
    return {s["label"]: s["state"] for s in data["steps"]}


def open_ends(api) -> dict[str, list[str]]:
    r = ok(api.get("/api/flow/open-ends", params={"since": str(date.today())}))
    assert r["failed"] == []
    return {g["key"]: [d["id"] for d in g["docs"]] for g in r["groups"]}


@pytest.fixture
def shared(api):
    """Sammelbestellung für zwei Kunden; beide Aufträge sind schon berechnet."""
    folie = item(api)
    a, b = sales_order(api, [(folie["id"], 2)]), sales_order(api, [(folie["id"], 3)])
    for so in (a, b):
        r = api.post(f"/api/rechnungen/invoices/from-order/{so['id']}", json={"kind": "invoice"})
        ok(r, 201)
    line = {"item_id": folie["id"], "price_net": "4.00"}
    lines = [
        line | {"quantity": 2, "sales_order_id": a["id"]},
        line | {"quantity": 3, "sales_order_id": b["id"]},
    ]
    s = supplier(api)
    return a, b, s, folie, place(api, order(api, s, lines))


def test_sammelbestellung_zeigt_keine_fremden_belege(api, shared):
    a, b, _s, _folie, po = shared
    product = item(api, "Beklebtes Schild", is_finished_product=True, can_produce=True)
    raw = item(api, "Klebefilm", is_raw_material=True, can_process=True)
    recipe = {
        "item_id": product["id"],
        "lines": [{"kind": "material", "item_id": raw["id"], "quantity_per_unit": "1"}],
    }
    recipe_id = ok(api.put("/api/produktion/recipes", json=recipe))["id"]
    body = {"recipe_id": recipe_id, "quantity": 1, "external_order_id": a["id"]}
    made = ok(api.post("/api/produktion/orders", json=body), 201)

    found = docs(flow(api, "auftraege.order", a["id"]))
    assert found["auftraege.order"] == [a["id"]] and len(found["rechnungen.invoice"]) == 1
    assert found["bestellungen.order"] == [po["id"]]
    assert found["produktion.order"] == [made["id"]]
    row = next(
        d
        for g in flow(api, "auftraege.order", a["id"])["groups"]
        for d in g["docs"]
        if d["kind"] == "bestellungen.order"
    )
    assert row["hint"] == "für mehrere Aufträge" and row["net"] is True

    # an der Bestellung: beide Aufträge, aber weder deren Rechnungen noch die Produktion
    data = flow(api, "bestellungen.order", po["id"])
    assert set(docs(data)) == {"auftraege.order", "bestellungen.order"}
    assert set(docs(data)["auftraege.order"]) == {a["id"], b["id"]}
    assert steps(data) == {
        "Bestellung": "Bestellt",
        "Wareneingang": None,
        "Rechnung": None,
        "Zahlung": None,
    }


def test_lieferung_rechnung_zahlung(api, shared):
    a, _b, s, folie, po = shared
    assert open_ends(api) == {}
    receipt = deliver(api, po)
    assert open_ends(api) == {"bestellungen.invoice": [po["id"]]}
    text = "Ware ist da, aber die Lieferantenrechnung fehlt"
    for kind, id_ in (("auftraege.order", a["id"]), ("bestellungen.order", po["id"])):
        hints = flow(api, kind, id_)["hints"]
        assert [(h["text"], h["number"]) for h in hints] == [(text, po["number"])]

    line = {"name": "Folie", "item_id": folie["id"], "quantity": 5, "unit_price": "4.00"}
    inv = bill(api, s, [line])
    link(api, inv, po)
    assert open_ends(api) == {}  # der Entwurf reicht
    inv = book(api, inv)
    paid = {"paid_on": str(date.today()), "amount": inv["total_gross"], "method": "transfer"}
    ok(api.post(f"{ER}/{inv['id']}/payments", json=paid), 201)
    for kind, id_ in (
        ("eingangsrechnungen.invoice", inv["id"]),
        ("bestellungen.order", po["id"]),
        ("auftraege.order", a["id"]),
    ):
        data = flow(api, kind, id_)
        found = docs(data)
        assert found["bestellungen.order"] == [po["id"]]
        assert found["lager.receipt"] == [receipt["id"]]
        assert found["eingangsrechnungen.invoice"] == [inv["id"]]
        assert len(found["eingangsrechnungen.payment"]) == 1
        if kind != "auftraege.order":
            assert steps(data) == {
                "Bestellung": "Geliefert",
                "Wareneingang": "Gebucht",
                "Rechnung": "Gebucht",
                "Zahlung": "bezahlt",
            }
            assert "rechnungen.invoice" not in found

    # stornierte Rechnung zählt nicht
    other = place(api, order(api, s, [{"item_id": folie["id"], "quantity": 1}]))
    deliver(api, other)
    wrong = bill(api, s, [line], number="RE-2")
    link(api, wrong, other)
    book(api, wrong)
    ok(api.post(f"{ER}/{wrong['id']}/cancel", json={"reason": "falsch erfasst"}))
    assert open_ends(api) == {"bestellungen.invoice": [other["id"]]}


def test_rechnung_ohne_bestellung(api):
    """Eine Telefonrechnung hat keine Bestellung: Die Schritte davor erscheinen nicht."""
    inv = bill(api, supplier(api), [{"name": "Telefon", "unit_price": "30.00"}])
    assert steps(flow(api, "eingangsrechnungen.invoice", inv["id"])) == {
        "Rechnung": "Entwurf",
        "Zahlung": None,
    }


def test_wareneingang_ohne_bestellung(api):
    s, folie = supplier(api), item(api)
    body = {
        "party_id": s,
        "receipt_date": str(date.today()),
        "lines": [{"item_id": folie["id"], "quantity": 2}],
    }
    r = ok(api.post("/api/lager/receipts", json=body), 201)
    assert open_ends(api) == {}  # Entwurf
    ok(api.post(f"/api/lager/receipts/{r['id']}/book"))
    assert open_ends(api) == {"lager.invoice": [r["id"]]}
    inv = bill(api, s, [{"name": "Folie", "unit_price": "8.00"}])
    book(api, inv)
    ok(api.put(f"/api/lager/receipts/{r['id']}/invoice", json={"invoice_id": inv["id"]}))
    assert open_ends(api) == {}
    assert docs(flow(api, "eingangsrechnungen.invoice", inv["id"])) == {
        "lager.receipt": [r["id"]],
        "eingangsrechnungen.invoice": [inv["id"]],
    }


def test_von_hand_geliefert(api):
    """Ohne Wareneingang geliefert: Der Schritt entfällt, die Rechnung fehlt trotzdem."""
    o = place(api, order(api, supplier(api), [{"name": "Karton", "quantity": 5}]))
    assert steps(flow(api, "bestellungen.order", o["id"]))["Wareneingang"] is None
    url = f"/api/bestellungen/orders/{o['id']}/lines/{o['lines'][0]['id']}/received"
    ok(api.put(url, json={"quantity": "5"}))
    assert "Wareneingang" not in steps(flow(api, "bestellungen.order", o["id"]))
    assert open_ends(api) == {"bestellungen.invoice": [o["id"]]}


def test_alter_bestellentwurf_und_ausblenden(api, db_url):
    s, folie = supplier(api), item(api)
    o = order(api, s, [{"item_id": folie["id"], "quantity": 1}])
    since = {"since": str(date.today() - timedelta(days=30))}

    def keys() -> list[str]:
        r = ok(api.get("/api/flow/open-ends", params=since))
        assert r["failed"] == []
        return [g["key"] for g in r["groups"]]

    for days, expected in ((7, []), (9, ["bestellungen.draft"])):
        sql(
            db_url,
            f"UPDATE bestellungen_orders SET created_at = now() - interval '{days} days' "
            "RETURNING id",
        )
        assert keys() == expected
    placed = place(api, o)
    deliver(api, placed)
    assert open_ends(api) == {"bestellungen.invoice": [o["id"]]}
    body = {"rule": "bestellungen.invoice", "doc_id": o["id"], "reason": "Kleinteile"}
    ok(api.post("/api/flow/open-ends/hidden", json=body), 204)
    assert open_ends(api) == {} and flow(api, "bestellungen.order", o["id"])["hints"] == []
