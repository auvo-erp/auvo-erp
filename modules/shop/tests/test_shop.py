"""Shop: Abgleich gegen einen nachgebildeten Shop (ERP führt die Artikel, Bestellungen werden
Aufträge), Verbindungen und Migration."""

from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from auvo_erp import core_api
from sqlalchemy import create_engine, text

import auvo_erp_shop.models  # noqa: F401 – Tabellen in den Metadaten
from auvo_erp_shop import service
from auvo_erp_shop.clients import (
    CategoryData,
    Http,
    OrderData,
    OrderLine,
    ProductData,
    ShopAddress,
)

TABLES = [
    "shop_connections",
    "shop_products",
    "shop_customers",
    "shop_orders",
    "shop_categories",
    "shop_product_categories",
]
TODAY = date.today()


class FakeShop(Http):
    """Nachgebildeter Shop mit der Schnittstelle der Adapter."""

    catalog = True

    def __init__(self):
        self.products: list[ProductData] = []
        self.orders: list[OrderData] = []
        self.categories: dict[str, CategoryData] = {}
        self.calls: list[tuple] = []

    def test(self):
        return {"sales_channels": [{"id": "sc1", "name": "Storefront"}]}

    def list_products(self):
        return list(self.products)

    def list_orders(self, since, changed_after):
        self.calls.append(("list_orders", since, changed_after))
        return [o for o in self.orders if since is None or o.ordered_at[:10] >= since.isoformat()]

    def create_product(self, parent, variants, *, sales_channel_id, active):
        self.calls.append(("create_product", parent, variants, sales_channel_id, active))
        pid = f"p-{parent.sku}"
        self.products.append(ProductData(pid, sku=parent.sku, name=parent.name))
        ids = {}
        for v in variants:
            ids[v.sku] = f"v-{v.sku}"
            self.products.append(
                ProductData(ids[v.sku], parent_id=pid, sku=v.sku, name=v.name, options=v.options)
            )
        return pid, ids

    def add_variant(self, parent_id, variant):
        self.calls.append(("add_variant", parent_id, variant))
        self.products.append(ProductData(f"v-{variant.sku}", parent_id=parent_id, sku=variant.sku))
        return f"v-{variant.sku}"

    def update_product(self, external_id, item, *, is_variant):
        self.calls.append(("update_product", external_id, item, is_variant))

    def set_stock(self, external_id, quantity):
        self.calls.append(("set_stock", external_id, quantity))

    def set_fulfilled(self, external_id):
        self.calls.append(("set_fulfilled", external_id))

    def category_root(self, sales_channel_id):
        return f"root-{sales_channel_id}"

    def list_categories(self, root_id):
        self.calls.append(("list_categories", root_id))
        return list(self.categories.values())

    def create_category(self, root_id, category):
        ext = f"c-{category.name}"
        self.calls.append(("create_category", ext, category))
        self.categories[ext] = CategoryData(
            ext, category.parent_id, category.name, category.active, category.after_id
        )
        return ext

    def update_category(self, root_id, external_id, category):
        self.calls.append(("update_category", external_id, category))
        self.categories[external_id] = CategoryData(
            external_id, category.parent_id, category.name, category.active, category.after_id
        )

    def delete_category(self, external_id):
        self.calls.append(("delete_category", external_id))
        doomed = {external_id}
        while True:
            more = {c.external_id for c in self.categories.values() if c.parent_id in doomed}
            if more <= doomed:
                break
            doomed |= more
        for ext in doomed:
            self.categories.pop(ext, None)

    def set_product_categories(self, external_id, add, remove):
        self.calls.append(("set_product_categories", external_id, sorted(add), sorted(remove)))
        for p in self.products:
            if p.external_id == external_id:
                p.category_ids = tuple(sorted((set(p.category_ids) | set(add)) - set(remove)))

    def cats_of(self, external_id):
        return next(p.category_ids for p in self.products if p.external_id == external_id)

    def made(self, kind):
        return [c for c in self.calls if c[0] == kind]


@pytest.fixture
def shop(monkeypatch):
    fake = FakeShop()
    monkeypatch.setattr(service, "make_client", lambda app_settings, conn: fake)
    return fake


def connection(api, **over):
    body = {
        "name": "Testshop",
        "system": "shopware",
        "base_url": "https://shop.example.com",
        "client_id": "SWIAKEY",
        "secret": "geheim",
    } | over
    r = api.post("/api/shop/connections", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def sync(api, conn) -> dict:
    r = api.post(f"/api/shop/connections/{conn['id']}/sync")
    assert r.status_code == 200, r.text
    return r.json()


def item(api, **values):
    data = {"name": "Tasse", "price_gross": "11.90", "unit": "C62"} | values
    r = api.post("/api/artikel/items", json=data)
    assert r.status_code == 201, r.text
    return r.json()


def with_variants(api, name="Polo", **values):
    r = api.post(
        "/api/artikel/attributes",
        json={
            "name": "Größe",
            "values": [{"label": "M", "code": "M"}, {"label": "XL", "code": "XL"}],
        },
    )
    assert r.status_code == 201, r.text
    base = item(api, name=name, **values)
    url = f"/api/artikel/items/{base['id']}"
    api.put(f"{url}/options", json=[{"value_id": v["id"]} for v in r.json()["values"]])
    assert api.post(f"{url}/variants/generate").json()["created"] == 2
    return base, sorted(api.get(url).json()["variants"], key=lambda v: v["number"])


def seed_stock(api, item_id, quantity):
    r = api.post(
        "/api/lager/corrections",
        json={"item_id": item_id, "quantity": str(quantity), "reason_kind": "correction"},
    )
    assert r.status_code == 201, r.text


def products(api, conn, **params):
    params.setdefault("limit", 200)
    return api.get(f"/api/shop/connections/{conn['id']}/products", params=params).json()["items"]


def order(external_id="o1", lines=None, total="26.70", **over) -> OrderData:
    data = dict(
        external_id=external_id,
        number=f"SW-{external_id}",
        ordered_at=f"{TODAY.isoformat()}T09:00:00+00:00",
        email="einkauf@muster.example",
        customer_id="c1",
        billing=ShopAddress(
            company="Muster GmbH",
            first_name="Anna",
            last_name="Muster",
            street="Hauptstraße 1",
            zip_code="12345",
            city="Musterstadt",
            country="DE",
        ),
        shipping=ShopAddress(
            first_name="Anna",
            last_name="Muster",
            street="Lager 5",
            zip_code="54321",
            city="Nebenort",
        ),
        lines=lines
        if lines is not None
        else [
            OrderLine(
                "product", "Tasse", Decimal(2), Decimal("11.90"), Decimal(19), "p-TASSE", "TASSE"
            ),
            OrderLine("discount", "Gutschein", Decimal(1), Decimal("-2.00"), Decimal(19)),
            OrderLine("shipping", "Versandkosten", Decimal(1), Decimal("4.90"), Decimal(19)),
        ],
        total_gross=Decimal(total),
    )
    return OrderData(**(data | over))


def shop_orders(api, **params):
    return api.get("/api/shop/orders", params=params).json()["items"]


# ---------- Verbindungen ----------


def test_verbindung_nur_https_und_geheimnis_verschluesselt(api):
    r = api.post(
        "/api/shop/connections",
        json={"name": "X", "system": "shopware", "base_url": "http://x.example", "secret": "s"},
    )
    assert r.status_code == 422 and "https://" in r.text
    r = api.post(
        "/api/shop/connections",
        json={"name": "X", "system": "shopware", "base_url": "https://x.example"},
    )
    assert r.status_code == 422
    conn = connection(api)
    assert conn["has_secret"] and "secret" not in conn and conn["orders_since"] == TODAY.isoformat()


def test_neue_adresse_verlangt_schluessel(api):
    conn = connection(api)
    url = f"/api/shop/connections/{conn['id']}"
    body = {"name": "Neu", "system": "shopware", "base_url": "https://shop.example.com"}
    assert api.put(url, json=body).status_code == 200
    r = api.put(url, json=body | {"base_url": "https://boese.example.net"})
    assert r.status_code == 422 and "neu eingeben" in r.text
    assert api.put(url, json=body | {"system": "shopify"}).status_code == 422
    r = api.put(url, json=body | {"base_url": "https://neu.example.com", "secret": "neu"})
    assert r.status_code == 200 and r.json()["base_url"] == "https://neu.example.com"


def test_verbindung_testen_liefert_verkaufskanaele(api, shop):
    conn = connection(api)
    r = api.post(f"/api/shop/connections/{conn['id']}/test")
    assert r.json()["sales_channels"] == [{"id": "sc1", "name": "Storefront"}]


# ---------- Artikel: ERP führt ----------


def test_artikel_mit_varianten_in_den_shop(api, shop):
    base, (m, xl) = with_variants(api, "Polo", price_gross="23.80", description="Baumwolle")
    seed_stock(api, m["id"], 5)
    conn = connection(api, sales_channel_id="sc1")
    r = api.post(f"/api/shop/connections/{conn['id']}/products", json={"item_id": m["id"]})
    assert r.json() == {"added": 3}  # Grundartikel mit allen Varianten
    assert {p["state"] for p in products(api, conn)} == {"pending"}

    counts = sync(api, conn)
    assert counts["products_created"] == 1
    [(_, parent, variants, channel, active)] = shop.made("create_product")
    assert (parent.sku, parent.name, parent.description, channel, active) == (
        base["number"],
        "Polo",
        "Baumwolle",
        "sc1",
        False,  # neue Artikel standardmäßig inaktiv
    )
    assert [(v.sku, v.options) for v in variants] == [
        (m["number"], (("Größe", "M"),)),
        (xl["number"], (("Größe", "XL"),)),
    ]
    assert {p["state"] for p in products(api, conn)} == {"linked"}
    # Bestand nur je Variante, nicht für den Grundartikel
    stock = {c[1]: c[2] for c in shop.made("set_stock")}
    assert stock == {f"v-{m['number']}": Decimal(5), f"v-{xl['number']}": Decimal(0)}

    shop.calls.clear()
    sync(api, conn)
    assert shop.made("update_product") == [] and shop.made("set_stock") == []

    api.patch(f"/api/artikel/items/{base['id']}", json={"name": "Polo Premium"})
    sync(api, conn)
    updated = {c[1]: c[2] for c in shop.made("update_product")}
    assert updated[f"p-{base['number']}"].name == "Polo Premium"


def test_vorhandene_produkte_zuordnen_und_uebernehmen(api, shop):
    tasse = item(api, number="TASSE")
    shop.products = [
        ProductData("p-TASSE", sku="TASSE", name="Tasse alt"),
        ProductData(
            "p-SHIRT", sku="SHIRT", name="Shirt", price_gross=Decimal("19.90"), tax_rate=Decimal(19)
        ),
        ProductData(
            "v-1",
            parent_id="p-SHIRT",
            sku="SHIRT-S",
            price_gross=Decimal("19.90"),
            options=(("Größe", "S"),),
        ),
        ProductData(
            "v-2",
            parent_id="p-SHIRT",
            sku="SHIRT-L",
            price_gross=Decimal("21.90"),
            options=(("Größe", "L"),),
        ),
    ]
    conn = connection(api)
    sync(api, conn)
    # über die Artikelnummer zugeordnet; das ERP schreibt seine Daten in den Shop
    [(_, ext, data, _v)] = shop.made("update_product")
    assert ext == "p-TASSE" and data.name == "Tasse" and data.price_gross == Decimal("11.9")
    rows = {p["sku"]: p for p in products(api, conn)}
    assert rows["TASSE"]["state"] == "linked" and rows["TASSE"]["item_id"] == tasse["id"]
    assert {rows[s]["state"] for s in ("SHIRT", "SHIRT-S", "SHIRT-L")} == {"unmatched"}
    page = api.get(
        f"/api/shop/connections/{conn['id']}/products", params={"limit": 2, "offset": 2}
    ).json()
    assert page["total"] == 4 and [p["sku"] for p in page["items"]] == ["SHIRT-S", "TASSE"]

    r = api.post(f"/api/shop/products/{rows['SHIRT-S']['id']}/import")
    assert r.status_code == 422  # Varianten nur mit dem Produkt
    r = api.post(f"/api/shop/products/{rows['SHIRT']['id']}/import")
    assert r.status_code == 200, r.text
    shirt = next(
        i
        for i in api.get("/api/artikel/items", params={"q": "SHIRT"}).json()["items"]
        if i["number"] == "SHIRT"
    )
    detail = api.get(f"/api/artikel/items/{shirt['id']}").json()
    prices = {v["number"]: Decimal(v["price_gross"]) for v in detail["variants"]}
    assert prices == {"SHIRT-S": Decimal("19.90"), "SHIRT-L": Decimal("21.90")}
    assert {p["state"] for p in products(api, conn)} == {"linked"}

    shop.calls.clear()
    sync(api, conn)
    assert shop.made("update_product") == []  # frisch übernommen: nichts zurückschreiben


def test_von_hand_zuordnen_und_loesen(api, shop):
    tasse = item(api, number="BECHER-1")
    shop.products = [ProductData("p-x", sku="ANDERS", name="Becher")]
    conn = connection(api)
    sync(api, conn)
    [row] = products(api, conn, state="unmatched")
    r = api.put(f"/api/shop/products/{row['id']}/item", json={"item_id": tasse["id"]})
    assert r.status_code == 200, r.text
    assert products(api, conn)[0]["item_number"] == "BECHER-1"
    assert api.delete(f"/api/shop/products/{row['id']}").status_code == 204
    assert products(api, conn)[0]["state"] == "unmatched"  # im Shop bleibt es


# ---------- Bestellungen ----------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2026-01-14T23:30:00.000+00:00", "2026-01-15T00:30"),  # Shopware: Weltzeit
        ("2026-07-14T22:30:00Z", "2026-07-15T00:30"),  # Shopify, Sommerzeit
        ("2026-01-14 23:30:00", "2026-01-14T23:30"),  # PrestaShop: Ortszeit ohne Zone
    ],
)
def test_bestelldatum_in_deutscher_zeit(value, expected):
    assert f"{service._when(value):%Y-%m-%dT%H:%M}" == expected


def test_bestellung_wird_bestaetigter_auftrag(api, shop):
    tasse = item(api, number="TASSE")
    seed_stock(api, tasse["id"], 10)
    shop.products = [ProductData("p-TASSE", sku="TASSE", name="Tasse")]
    old = order("alt", ordered_at=f"{(TODAY - timedelta(days=3)).isoformat()}T09:00:00+00:00")
    shop.orders = [order(), old]
    conn = connection(api)

    counts = sync(api, conn)
    assert counts["orders_imported"] == 1 and counts["orders_confirmed"] == 1
    assert shop.made("list_orders")[0][1] == TODAY  # nur ab dem Stichtag
    [row] = shop_orders(api)
    assert (row["state"], row["order_status"], row["message"]) == ("imported", "confirmed", None)
    detail = api.get(f"/api/auftraege/orders/{row['order_id']}").json()
    assert Decimal(detail["total_gross"]) == Decimal("26.70")
    assert detail["customer_reference"] == "SW-o1"
    assert detail["delivery_address"] == "Anna Muster\nLager 5\n54321 Nebenort"
    assert [(x["kind"], x["name"]) for x in detail["lines"]] == [
        ("item", "Tasse"),
        ("free", "Gutschein"),
        ("free", "Versandkosten"),
    ]
    party = api.get(f"/api/parties/{detail['party_id']}").json()
    assert party["company_name"] == "Muster GmbH" and party["is_customer"]

    # zweiter Lauf: keine Dublette; Reservierung mindert den Bestand im Shop
    shop.calls.clear()
    counts = sync(api, conn)
    assert counts.get("orders_imported", 0) == 0 and len(shop_orders(api)) == 1
    assert shop.made("set_stock") == [("set_stock", "p-TASSE", Decimal(8))]
    assert shop.made("list_orders")[0][2] is not None  # nur noch geänderte

    # erledigt im ERP: einmal an den Shop melden
    r = api.post(f"/api/auftraege/orders/{row['order_id']}/status", json={"status": "done"})
    assert r.status_code == 200, r.text
    sync(api, conn)
    sync(api, conn)
    assert shop.made("set_fulfilled") == [("set_fulfilled", "o1")]


def test_klaerung_summe_und_storno(api, shop):
    item(api, number="TASSE")
    conn = connection(api)
    unknown = order(
        "o2",
        lines=[
            OrderLine(
                "product", "Kissen", Decimal(1), Decimal("9.90"), Decimal(19), "p-?", "KISSEN"
            )
        ],
        total="9.90",
    )
    wrong_sum = order("o3", total="99.00")
    cancelled = order("o4", state="cancelled")
    shop.orders = [unknown, wrong_sum, cancelled]
    sync(api, conn)
    rows = {r["number"]: r for r in shop_orders(api)}
    assert rows["SW-o2"]["state"] == "review" and "KISSEN" in rows["SW-o2"]["message"]
    assert rows["SW-o2"]["order_id"] is None
    assert rows["SW-o3"]["state"] == "imported" and rows["SW-o3"]["order_status"] == "draft"
    assert "Summe weicht ab" in rows["SW-o3"]["message"]
    assert rows["SW-o4"]["state"] == "skipped"

    # Artikel im ERP anlegen, dann erneut versuchen
    item(api, number="KISSEN", name="Kissen", price_gross="9.90")
    r = api.post(f"/api/shop/orders/{rows['SW-o2']['id']}/retry")
    assert r.json()["state"] == "imported", r.text
    assert len({r["order_id"] for r in shop_orders(api) if r["order_id"]}) == 2


def test_gast_wird_ueber_email_erkannt(api, shop):
    r = api.post(
        "/api/parties",
        json={
            "kind": "person",
            "first_name": "Ben",
            "last_name": "Gast",
            "email": "ben@example.com",
        },
    )
    known = r.json()
    item(api, number="TASSE")
    conn = connection(api)
    shop.orders = [
        order(
            "g1", customer_id=None, email="Ben@Example.com", billing=ShopAddress(last_name="Gast")
        )
    ]
    sync(api, conn)
    [row] = shop_orders(api)
    detail = api.get(f"/api/auftraege/orders/{row['order_id']}").json()
    assert detail["party_id"] == known["id"]


def test_bestellung_ohne_namen_wartet_auf_kunden(api, shop):
    item(api, number="TASSE")
    conn = connection(api)
    shop.orders = [order("n1", customer_id=None, email="x@example.com", billing=ShopAddress())]
    sync(api, conn)
    [row] = shop_orders(api)
    assert row["state"] == "review" and row["message"] == "Kunde ohne Namen"
    party = api.post("/api/parties", json={"kind": "company", "company_name": "Neu GmbH"}).json()
    r = api.put(f"/api/shop/orders/{row['id']}/customer", json={"party_id": party["id"]})
    assert r.json()["state"] == "imported", r.text


# ---------- Datenbank ----------


def categories(api, conn):
    rows = api.get(f"/api/shop/connections/{conn['id']}/categories").json()
    return {c["name"]: c for c in rows}


def set_cats(api, conn, product_ids, add=(), remove=()):
    r = api.post(
        f"/api/shop/connections/{conn['id']}/product-categories",
        json={"product_ids": product_ids, "add": list(add), "remove": list(remove)},
    )
    assert r.status_code == 200, r.text


def test_kategorien_erst_aus_dem_shop_dann_fuehrt_das_erp(api, shop):
    item(api, number="TASSE")
    item(api, number="TELLER", name="Teller")
    shop.categories = {
        "k-a": CategoryData("k-a", None, "Küche"),
        "k-b": CategoryData("k-b", None, "Bad", after_id="k-a"),
        "k-a1": CategoryData("k-a1", "k-a", "Tassen"),
    }
    shop.products = [
        ProductData("p-T", sku="TASSE", name="Tasse", category_ids=("k-a1", "k-x")),
        ProductData("p-U", sku="TELLER", name="Teller"),
    ]
    conn = connection(api)
    sync(api, conn)
    assert shop.made("list_categories") == []  # ohne Verkaufskanal keine Kategorien

    api.put(f"/api/shop/connections/{conn['id']}", json=conn | {"sales_channel_id": "sc1"})
    counts = sync(api, conn)
    assert shop.made("list_categories") == [("list_categories", "root-sc1")]
    cats = categories(api, conn)
    assert [cats[n]["position"] for n in ("Küche", "Bad")] == [0, 1]
    assert cats["Tassen"]["parent_id"] == cats["Küche"]["id"]
    assert all(c["managed"] for c in cats.values()) and "categories_found" not in counts
    rows = {p["sku"]: p for p in products(api, conn)}
    # Kategorien des Produkts übernommen (unbekannte bleiben im Shop unberührt)
    assert rows["TASSE"]["category_ids"] == [cats["Tassen"]["id"]]
    assert shop.made("set_product_categories") == [] and shop.made("update_category") == []

    # im ERP: umbenennen, neu anlegen (unter Küche), Bad nach vorn, Teller zuordnen
    base = f"/api/shop/categories/{cats['Tassen']['id']}"
    assert api.patch(base, json={"name": "Becher"}).status_code == 200
    r = api.post(
        f"/api/shop/connections/{conn['id']}/categories",
        json={"name": "Teller", "parent_id": cats["Küche"]["id"]},
    )
    assert r.status_code == 201, r.text
    teller_cat = r.json()
    r = api.put(f"/api/shop/categories/{cats['Bad']['id']}/position", json={"position": 0})
    assert r.status_code == 200, r.text
    set_cats(api, conn, [rows["TELLER"]["id"]], add=[teller_cat["id"]])
    set_cats(
        api, conn, [rows["TASSE"]["id"]], add=[teller_cat["id"]], remove=[cats["Tassen"]["id"]]
    )
    shop.calls.clear()
    counts = sync(api, conn)
    assert counts["categories_created"] == 1
    assert shop.categories["c-Teller"].parent_id == "k-a"
    assert shop.categories["c-Teller"].after_id == "k-a1"  # hinter „Becher“
    assert shop.categories["k-a1"].name == "Becher"
    assert shop.categories["k-b"].after_id is None and shop.categories["k-a"].after_id == "k-b"
    assert shop.cats_of("p-U") == ("c-Teller",)
    assert shop.cats_of("p-T") == ("c-Teller", "k-x")  # fremde Kategorie bleibt
    shop.calls.clear()
    assert sync(api, conn).get("categories_updated") is None  # nichts mehr zu tun
    assert shop.made("set_product_categories") == []

    # später im Shop angelegt: bleibt stehen, nur im Shop; übernehmen oder löschen
    shop.categories["k-n"] = CategoryData("k-n", None, "Neu im Shop")
    shop.categories["k-m"] = CategoryData("k-m", None, "Auch neu")
    assert sync(api, conn)["categories_found"] == 2
    cats = categories(api, conn)
    assert not cats["Neu im Shop"]["managed"] and "k-n" in shop.categories
    api.post(f"/api/shop/categories/{cats['Neu im Shop']['id']}/adopt")
    assert api.delete(f"/api/shop/categories/{cats['Auch neu']['id']}").status_code == 204
    # Küche mit Unterkategorien löschen: im Shop nur die oberste
    assert api.delete(f"/api/shop/categories/{cats['Küche']['id']}").status_code == 204
    shop.calls.clear()
    sync(api, conn)
    assert sorted(c[1] for c in shop.made("delete_category")) == ["k-a", "k-m"]
    assert set(categories(api, conn)) == {"Bad", "Neu im Shop"}
    assert set(shop.categories) == {"k-b", "k-n"}
    assert categories(api, conn)["Neu im Shop"]["managed"]


def test_kategorie_im_shop_geloescht_legt_das_erp_wieder_an(api, shop):
    shop.categories = {"k-a": CategoryData("k-a", None, "Küche")}
    conn = connection(api, sales_channel_id="sc1")
    sync(api, conn)
    del shop.categories["k-a"]
    r = api.put(
        f"/api/shop/categories/{categories(api, conn)['Küche']['id']}/position",
        json={"parent_id": categories(api, conn)["Küche"]["id"], "position": 0},
    )
    assert r.status_code == 422  # nicht unter sich selbst
    sync(api, conn)
    assert [c.name for c in shop.categories.values()] == ["Küche"]
    assert categories(api, conn)["Küche"]["in_shop"]


def test_migration_entspricht_dem_modell(db_url):
    engine = create_engine(db_url)
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), core_api.Base.metadata)
    engine.dispose()
    assert [d for d in diff if any(t in repr(d) for t in TABLES)] == [], diff


def test_alle_tabellen_mit_rls(db_url):
    engine = create_engine(db_url)
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT relname, relrowsecurity AND relforcerowsecurity FROM pg_class "
                "WHERE relname LIKE 'shop\\_%' AND relkind = 'r'"
            )
        ).all()
    engine.dispose()
    assert dict(rows) == dict.fromkeys(TABLES, True)


def test_zeitstempel_hilfe():
    assert service._when("2026-12-15T10:00:00Z") == datetime.fromisoformat(
        "2026-12-15T10:00:00+00:00"
    )
    assert service._when("kaputt") is None
