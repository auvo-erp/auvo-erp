"""Produktion: Stücklisten, Prüfungen, Fertigmeldung mit Lagerbuchung, Kalkulation."""

from datetime import date, timedelta
from decimal import Decimal

TODAY = date.today()


def item(api, **values):
    data = {"name": "Artikel", "price_gross": "10.00", "unit": "C62"} | values
    r = api.post("/api/artikel/items", json=data)
    assert r.status_code == 201, r.text
    return r.json()


def stock_of(api, item_id):
    r = api.get(f"/api/lager/items/{item_id}").json()
    return Decimal(str(r["stock"]))


def seed_stock(api, item_id, quantity):
    r = api.post(
        "/api/lager/corrections",
        json={"item_id": item_id, "quantity": str(quantity), "reason_kind": "correction"},
    )
    assert r.status_code == 201, r.text


def setup_world(api):
    raw1 = item(
        api, name="Folie", purchase_price_net="2.00", is_raw_material=True, can_process=True
    )
    raw2 = item(
        api, name="Kleber", purchase_price_net="1.00", is_raw_material=True, can_process=True
    )
    finished = item(
        api,
        name="Schild",
        price_gross="119.00",
        is_finished_product=True,
        can_produce=True,
    )
    r = api.put(
        "/api/modules/produktion/settings",
        json={
            "values": {"labor_rate_per_hour": "50.00", "overhead_percent": "10", "hours_per_day": 8}
        },
    )
    assert r.status_code == 200, r.text
    recipe = api.put(
        "/api/produktion/recipes",
        json={
            "item_id": finished["id"],
            "lines": [
                {
                    "kind": "material",
                    "item_id": raw1["id"],
                    "quantity_per_unit": "2",
                    "waste_percent": "10",
                },
                {"kind": "material", "item_id": raw2["id"], "quantity_per_unit": "1"},
                {"kind": "labor", "quantity_per_unit": "0.5"},
            ],
        },
    )
    assert recipe.status_code == 200, recipe.text
    return raw1, raw2, finished, recipe.json()


def test_artikel_eigenschaften_defaults(api):
    plain = item(api, name="Normal")
    assert plain["can_sell"] is True and plain["can_order"] is True and plain["can_process"] is True
    assert plain["can_produce"] is False and plain["is_raw_material"] is False
    patched = api.patch(
        f"/api/artikel/items/{plain['id']}",
        json={"can_produce": True, "is_finished_product": True, "can_sell": False},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["can_produce"] is True and patched.json()["can_sell"] is False
    assert api.get(f"/api/artikel/items/{plain['id']}").json()["is_finished_product"] is True
    leistung = item(api, name="Montage", kind="service")
    assert leistung["can_sell"] is True
    assert leistung["can_order"] is False and leistung["can_process"] is False


def test_rezept_und_pruefung_materialmangel(api):
    raw1, raw2, finished, recipe = setup_world(api)
    seed_stock(api, raw1["id"], 10)
    seed_stock(api, raw2["id"], 3)
    r = api.post(
        "/api/produktion/orders",
        json={
            "recipe_id": recipe["id"],
            "quantity": "4",
            "due_date": (TODAY + timedelta(days=1)).isoformat(),
        },
    )
    assert r.status_code == 201, r.text
    order = r.json()
    assert order["number"].startswith("P")
    checks = order["checks"]
    # Kleber: Bedarf 4 (1 × 4, kein Verschnitt), Bestand 3 → 1 fehlt. Folie: 8,8 ≤ 10 ok.
    assert len(checks["shortages"]) == 1
    short = checks["shortages"][0]
    assert short["number"] == raw2["number"] and Decimal(short["missing"]) == 1
    assert any("Termin nicht haltbar" in w for w in checks["warnings"])
    # Kalkulation: Material 17,60 + 4,00; Arbeit 2 h × 50; Gemeinkosten 10 %
    assert Decimal(order["material_cost"]) == Decimal("21.6000")
    assert Decimal(order["labor_cost"]) == Decimal("100.0000")
    assert Decimal(order["total_cost"]) == Decimal("133.7600")
    assert Decimal(order["cost_per_unit"]) == Decimal("33.4400")
    assert Decimal(order["sell_price_net"]) == Decimal("100.00") or Decimal(
        order["sell_price_net"]
    ).quantize(Decimal("0.01")) == Decimal("100.00")


def test_termin_zu_knapp_und_vergangenheit(api):
    _raw1, _raw2, _finished, recipe = setup_world(api)
    r = api.post(
        "/api/produktion/orders",
        json={
            "recipe_id": recipe["id"],
            "quantity": "40",
            "due_date": TODAY.isoformat(),
        },
    )
    assert r.status_code == 201, r.text
    warnings = r.json()["checks"]["warnings"]
    # 20 Arbeitsstunden bei 8 h/Tag = 3 Arbeitstage, heute fällig → zu knapp
    assert any("zu knapp" in w for w in warnings)


def test_fertigmeldung_bucht_lager_und_kalkulation(api):
    raw1, raw2, finished, recipe = setup_world(api)
    seed_stock(api, raw1["id"], 10)
    seed_stock(api, raw2["id"], 3)
    order = api.post(
        "/api/produktion/orders",
        json={"recipe_id": recipe["id"], "quantity": "4"},
    ).json()
    by_item = {line["item_id"]: line for line in order["lines"] if line["item_id"]}
    actuals = {
        by_item[raw1["id"]]["id"]: "9",  # mehr Verschnitt als geplant
        by_item[raw2["id"]]["id"]: "4",
        next(line["id"] for line in order["lines"] if line["kind"] == "labor"): "2.5",
    }
    r = api.post(
        f"/api/produktion/orders/{order['id']}/complete",
        json={"finished_quantity": "4", "completion_date": TODAY.isoformat(), "actuals": actuals},
    )
    assert r.status_code == 200, r.text
    done = r.json()
    assert done["status"] == "done"
    assert Decimal(done["completed_quantity"]) == 4
    assert stock_of(api, raw1["id"]) == Decimal("1")  # 10 - 9
    assert stock_of(api, raw2["id"]) == Decimal("-1")  # 3 - 4 (nur Warnung, kein Block)
    assert stock_of(api, finished["id"]) == Decimal("4")
    # Kalkulation mit Ist: Material 9×2 + 4×1 = 22; Arbeit 2,5×50 = 125; +10 % = 161,70
    assert Decimal(done["total_cost"]) == Decimal("161.7000")
    assert Decimal(done["cost_per_unit"]) == Decimal("40.4250")

    # Fertigmeldung stornieren: alles zurück
    completion_id = done["completions"][0]["id"]
    r = api.post(
        f"/api/produktion/completions/{completion_id}/cancel",
        json={"reason": "Falsch gemeldet"},
    )
    assert r.status_code == 200, r.text
    assert stock_of(api, raw1["id"]) == Decimal("10")
    assert stock_of(api, raw2["id"]) == Decimal("3")
    assert stock_of(api, finished["id"]) == Decimal("0")
    assert r.json()["status"] == "planned"


def test_materialmangel_liste(api):
    raw1, raw2, _finished, recipe = setup_world(api)
    seed_stock(api, raw1["id"], 100)
    seed_stock(api, raw2["id"], 1)
    api.post("/api/produktion/orders", json={"recipe_id": recipe["id"], "quantity": "4"})
    rows = api.get("/api/produktion/shortages").json()
    assert len(rows) == 1
    assert rows[0]["number"] == raw2["number"]
    assert Decimal(rows[0]["missing"]) == 3


def test_nicht_produzierbar_verweigert(api):
    plain = item(api, name="Kein Endprodukt")
    r = api.put(
        "/api/produktion/recipes",
        json={"item_id": plain["id"], "lines": [{"kind": "labor", "quantity_per_unit": "1"}]},
    )
    assert r.status_code == 422 and "produzierbar" in r.text


def test_migration_entspricht_dem_modell(db_url):
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext
    from auvo_erp import core_api
    from sqlalchemy import create_engine

    import auvo_erp_produktion.models  # noqa: F401

    engine = create_engine(db_url)
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), core_api.Base.metadata)
    engine.dispose()
    assert [d for d in diff if "produktion_" in repr(d)] == [], diff


# ---------- Reservierung im Lager (seit 0.48) und Storno ----------


def _order(api, recipe, quantity="4"):
    r = api.post("/api/produktion/orders", json={"recipe_id": recipe["id"], "quantity": quantity})
    assert r.status_code == 201, r.text
    return r.json()


def _complete(api, order, quantity):
    actuals = {line["id"]: "1" for line in order["lines"]}
    r = api.post(
        f"/api/produktion/orders/{order['id']}/complete",
        json={
            "finished_quantity": quantity,
            "completion_date": TODAY.isoformat(),
            "actuals": actuals,
        },
    )
    assert r.status_code == 200, r.text
    return r.json()


def lager_item(api, item_id):
    return api.get(f"/api/lager/items/{item_id}").json()


def test_auftrag_reserviert_material(api):
    raw1, raw2, _finished, recipe = setup_world(api)
    seed_stock(api, raw1["id"], 20)
    seed_stock(api, raw2["id"], 10)
    first = _order(api, recipe)  # 4 Stück: Folie 4 × 2 × 1,1 = 8,8; Kleber 4
    assert first["checks"]["shortages"] == []  # der eigene Bedarf zählt nicht gegen sich selbst
    folie = lager_item(api, raw1["id"])
    assert Decimal(folie["reserved"]) == Decimal("8.8")
    assert Decimal(folie["available"]) == Decimal("11.2")
    [res] = folie["reservations"]
    assert (res["kind"], res["number"], res["link"]) == (
        "Produktion", first["number"], f"/produktion/{first['id']}",
    )  # fmt: skip

    # zweiter Auftrag: nur noch 11,2 Folie frei → Mangel 6,4 statt keiner
    second = _order(api, recipe, "8")  # Folie 17,6
    [short] = [s for s in second["checks"]["shortages"] if s["item_id"] == raw1["id"]]
    assert Decimal(short["missing"]) == Decimal("6.4")
    # die Mangelliste zählt beide Aufträge: 8,8 + 17,6 = 26,4 gegen 20
    rows = {r["item_id"]: r for r in api.get("/api/produktion/shortages").json()}
    assert Decimal(rows[raw1["id"]]["missing"]) == Decimal("6.4")

    # Teil-Fertigmeldung gibt anteilig frei, Storno des Auftrags den Rest
    _complete(api, first, "2")
    assert Decimal(lager_item(api, raw1["id"])["reserved"]) == Decimal("4.4") + Decimal("17.6")
    api.post(f"/api/produktion/orders/{second['id']}/cancel", json={"reason": "abgesagt"})
    assert Decimal(lager_item(api, raw1["id"])["reserved"]) == Decimal("4.4")


def test_stornierter_auftrag_bleibt_storniert(api):
    raw1, raw2, _finished, recipe = setup_world(api)
    seed_stock(api, raw1["id"], 50)
    seed_stock(api, raw2["id"], 50)
    order = _order(api, recipe)
    part = _complete(api, order, "2")
    r = api.post(f"/api/produktion/orders/{order['id']}/cancel", json={"reason": "abgebrochen"})
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    r = api.post(
        f"/api/produktion/completions/{part['completions'][0]['id']}/cancel",
        json={"reason": "falsch gemeldet"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "cancelled"
    assert stock_of(api, raw1["id"]) == Decimal("50")  # Buchungen trotzdem zurück
    assert Decimal(lager_item(api, raw1["id"])["reserved"]) == 0


def test_globale_suche(api):
    _, _, finished, recipe = setup_world(api)
    r = api.post("/api/produktion/orders", json={"recipe_id": recipe["id"], "quantity": "1"})
    assert r.status_code == 201, r.text
    order = r.json()
    for q in ("schild", order["number"], finished["number"]):
        groups = {g["key"]: g for g in api.post("/api/search", json={"q": q}).json()["groups"]}
        (hit,) = groups["produktion.order"]["hits"]
        assert hit["path"] == f"/produktion/{order['id']}" and hit["status"] == "Geplant"
        assert hit["exact"] is (q == order["number"])
        assert [o["id"] for o in api.get("/api/produktion/orders", params={"q": q}).json()] == [
            order["id"]
        ]
