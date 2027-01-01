"""Shopware 6: Antworten lesen und Anfragen bauen (ohne Netz, erfundene Daten)."""

from decimal import Decimal

import pytest

from auvo_erp_shop.clients import CatalogItem, CategoryWrite, ConnConf, ShopError
from auvo_erp_shop.shopware import ShopwareClient, parse_order, parse_product

CONF = ConnConf("shopware", "https://shop.example.com", client_id="SWIAKEY", secret="geheim")


def test_produkt_mit_variante_lesen():
    p = parse_product(
        {
            "id": "v1",
            "parentId": "p1",
            "productNumber": "POLO-XL",
            "name": "Polo",
            "price": [{"gross": 24.9, "net": 20.92, "currencyId": "c"}],
            "stock": 3,
            "ean": "4006381333931",
            "active": True,
            "tax": {"taxRate": 19.0},
            "options": [
                {"name": "XL", "group": {"name": "Größe"}},
                {"name": "Blau", "group": {"name": "Farbe"}},
            ],
        }
    )
    assert (p.parent_id, p.sku, p.price_gross, p.tax_rate, p.stock) == (
        "p1",
        "POLO-XL",
        Decimal("24.9"),
        Decimal("19.0"),
        Decimal("3"),
    )
    assert p.options == (("Farbe", "Blau"), ("Größe", "XL"))


def _order(tax_status="gross", **over):
    return {
        "id": "o1",
        "orderNumber": "10042",
        "orderDateTime": "2026-12-15T10:00:00.000+00:00",
        "updatedAt": "2026-12-15T10:05:00.000+00:00",
        "amountTotal": 46.70,
        "price": {"taxStatus": tax_status},
        "billingAddressId": "a1",
        "orderCustomer": {"email": "anna@example.com", "customerId": "c1", "firstName": "Anna"},
        "addresses": [
            {
                "id": "a1",
                "firstName": "Anna",
                "lastName": "Muster",
                "company": "Muster GmbH",
                "street": "Hauptstraße 1",
                "zipcode": "12345",
                "city": "Musterstadt",
                "vatId": "DE123456789",
                "country": {"iso": "DE"},
            }
        ],
        "deliveries": [
            {
                "shippingOrderAddress": {
                    "firstName": "Anna",
                    "lastName": "Muster",
                    "street": "Lager 5",
                    "zipcode": "54321",
                    "city": "Nebenort",
                    "country": {"iso": "AT"},
                }
            }
        ],
        "lineItems": [
            {
                "type": "product",
                "position": 1,
                "label": "Polo",
                "quantity": 2,
                "unitPrice": 20.0,
                "productId": "v1",
                "payload": {"productNumber": "POLO-XL"},
                "price": {"calculatedTaxes": [{"taxRate": 19, "price": 40.0}]},
            },
            {
                "type": "promotion",
                "position": 2,
                "label": "Gutschein",
                "quantity": 1,
                "unitPrice": -5.0,
                "price": {"calculatedTaxes": [{"taxRate": 19, "price": -5.0}]},
            },
        ],
        "shippingCosts": {"totalPrice": 4.9, "calculatedTaxes": [{"taxRate": 19, "price": 4.9}]},
        "stateMachineState": {"technicalName": "open"},
        "transactions": [
            {"createdAt": "2026-12-15", "stateMachineState": {"technicalName": "paid"}}
        ],
        **over,
    }


def test_bestellung_lesen():
    o = parse_order(_order())
    assert (o.number, o.email, o.customer_id, o.vat_id) == (
        "10042",
        "anna@example.com",
        "c1",
        "DE123456789",
    )
    assert o.billing.company == "Muster GmbH" and o.billing.zip_code == "12345"
    assert o.shipping.lines() == ["Anna Muster", "Lager 5", "54321 Nebenort", "AT"]
    assert [(x.kind, x.quantity, x.unit_price_gross, x.tax_rate) for x in o.lines] == [
        ("product", Decimal("2"), Decimal("20.0"), Decimal("19")),
        ("discount", Decimal("1"), Decimal("-5.0"), Decimal("19")),
        ("shipping", Decimal("1"), Decimal("4.9"), Decimal("19")),
    ]
    assert o.lines[0].sku == "POLO-XL" and o.lines[0].external_id == "v1"
    assert (o.state, o.payment_state, o.total_gross) == ("open", "paid", Decimal("46.7"))


def test_bestellung_netto_wird_brutto():
    o = parse_order(_order("net"))
    assert o.lines[0].unit_price_gross == Decimal("23.8000")
    assert o.lines[2].unit_price_gross == Decimal("5.8310")


class Recorder(ShopwareClient):
    """Shopware-Adapter mit aufgezeichneten Anfragen und vorgegebenen Antworten."""

    def __init__(self, answers=None):
        super().__init__(CONF)
        self.calls: list[tuple] = []
        self.answers = answers or {}
        self.fail_once: set[str] = set()

    def request(self, method, url, *, headers=None, json_data=None, **_kw):
        path = url.split("/api/", 1)[1]
        self.calls.append((method, path, json_data, dict(headers or {})))
        if path == "oauth/token":
            return 200, {"access_token": f"tok{len(self.calls)}"}
        if path in self.fail_once:
            self.fail_once.discard(path)
            raise ShopError("abgelaufen", 401)
        answer = self.answers.get(path)
        if callable(answer):
            answer = answer(json_data)
        return 200, answer if answer is not None else {"data": []}


def test_anmeldung_und_einfaches_json():
    c = Recorder()
    c.fail_once.add("search/sales-channel")
    c.answers["search/sales-channel"] = {"data": [{"id": "sc1", "name": "Storefront"}]}
    assert c.test() == {"sales_channels": [{"id": "sc1", "name": "Storefront"}]}
    token = [x for x in c.calls if x[1] == "oauth/token"]
    assert len(token) == 2  # nach 401 einmal neu angemeldet
    assert token[0][2] == {
        "grant_type": "client_credentials",
        "client_id": "SWIAKEY",
        "client_secret": "geheim",
    }
    search = [x for x in c.calls if x[1] == "search/sales-channel"][-1]
    assert search[3]["Accept"] == "application/json"


def test_andere_fehler_nicht_wiederholen():
    c = Recorder(_catalog_answers())

    def boom(_payload):
        raise ShopError("Fehler 500", 500)

    c.answers["product/x"] = boom
    with pytest.raises(ShopError):
        c.update_product("x", CatalogItem("A-1", "A", Decimal(1), Decimal(19)), is_variant=False)
    assert len([x for x in c.calls if x[1] == "oauth/token"]) == 1


def _catalog_answers():
    return {
        "search/currency": {"data": [{"id": "eur"}]},
        "search/tax": {"data": [{"id": "tax19"}]},
        "search/property-group": lambda q: {
            "data": [{"id": "g-groesse", "options": [{"id": "o-m", "name": "M"}]}]
            if q["filter"][0]["value"] == "Größe"
            else []
        },
    }


def test_artikel_mit_varianten_anlegen():
    c = Recorder(_catalog_answers())
    parent = CatalogItem("POLO", "Polo", Decimal("23.80"), Decimal(19), description="Baumwolle")
    variants = [
        CatalogItem("POLO-M", "Polo", Decimal("23.80"), Decimal(19), options=(("Größe", "M"),)),
        CatalogItem("POLO-XL", "Polo", Decimal("26.18"), Decimal(19), options=(("Größe", "XL"),)),
    ]
    parent_id, ids = c.create_product(parent, variants, sales_channel_id="sc1", active=False)
    created = [x for x in c.calls if x[0] == "POST" and x[1] == "product"]
    assert len(created) == 1
    body = created[0][2]
    assert body["id"] == parent_id and body["productNumber"] == "POLO"
    assert body["active"] is False and body["taxId"] == "tax19"
    assert body["price"] == [{"currencyId": "eur", "gross": 23.8, "net": 20.0, "linked": True}]
    assert body["visibilities"] == [{"salesChannelId": "sc1", "visibility": 30}]
    # Ausprägung XL fehlte und wurde angelegt; M gab es schon
    new_option = next(x for x in c.calls if x[1] == "property-group-option")
    assert new_option[2]["groupId"] == "g-groesse" and new_option[2]["name"] == "XL"
    options = {s["optionId"] for s in body["configuratorSettings"]}
    assert options == {"o-m", new_option[2]["id"]}
    children = {ch["productNumber"]: ch for ch in body["children"]}
    assert set(ids) == {"POLO-M", "POLO-XL"}
    assert children["POLO-XL"]["id"] == ids["POLO-XL"]
    assert children["POLO-XL"]["options"] == [{"id": new_option[2]["id"]}]
    assert children["POLO-XL"]["price"][0]["gross"] == 26.18


def test_pflege_ueberschreibt_keine_leeren_felder():
    c = Recorder(_catalog_answers())
    c.update_product(
        "p1", CatalogItem("A-1", "Tasse", Decimal("11.90"), Decimal(19)), is_variant=False
    )
    body = next(x for x in c.calls if x[0] == "PATCH")[2]
    assert body["name"] == "Tasse" and "description" not in body and "ean" not in body
    assert "active" not in body  # aktiv schaltet der Shop
    c.update_product(
        "v1",
        CatalogItem("A-1-M", "Tasse", Decimal("11.90"), Decimal(19), active=False),
        is_variant=True,
    )
    body = [x for x in c.calls if x[0] == "PATCH"][-1][2]
    assert body["active"] is False and "name" not in body


def test_bestand_und_erledigt_melden():
    c = Recorder(
        {
            "search/order": {
                "data": [
                    {
                        "id": "o1",
                        "stateMachineState": {"technicalName": "open"},
                        "deliveries": [
                            {"id": "d1", "stateMachineState": {"technicalName": "open"}}
                        ],
                    }
                ]
            }
        }
    )
    c.set_stock("v1", Decimal("-2"))
    assert ("PATCH", "product/v1", {"stock": 0}) == c.calls[-1][:3]
    c.set_fulfilled("o1")
    posts = [x[1] for x in c.calls if x[0] == "POST" and x[1].startswith("_action")]
    assert posts == [
        "_action/order_delivery/d1/state/ship",
        "_action/order/o1/state/process",
        "_action/order/o1/state/complete",
    ]


def test_nur_https():
    c = ShopwareClient(ConnConf("shopware", "http://shop.example.com", client_id="k", secret="s"))
    with pytest.raises(ShopError, match="https"):
        c.test()


def test_kategorien_unter_der_startkategorie():
    client = Recorder(
        {
            "search/sales-channel": {"data": [{"id": "sc1", "navigationCategoryId": "root"}]},
            "search/category": {
                "data": [
                    {"id": "root", "parentId": None, "name": "Home"},
                    {"id": "a", "parentId": "root", "name": "Küche", "active": True},
                    {
                        "id": "b",
                        "parentId": "a",
                        "translated": {"name": "Tassen"},
                        "active": False,
                        "afterCategoryId": "x",
                    },
                ]
            },
        }
    )
    root = client.category_root("sc1")
    cats = client.list_categories(root)
    assert root == "root"
    assert [(c.external_id, c.parent_id, c.name, c.active) for c in cats] == [
        ("a", None, "Küche", True),
        ("b", "a", "Tassen", False),
    ]
    criteria = next(c[2] for c in client.calls if c[1] == "search/category")
    assert criteria["filter"] == [{"type": "contains", "field": "path", "value": "root"}]

    client.calls.clear()
    new_id = client.create_category(root, CategoryWrite("Teller", None, after_id="a"))
    client.update_category(root, "b", CategoryWrite("Becher", "a"))
    client.delete_category("a")
    client.set_product_categories("p1", ["a"], ["b"])
    calls = [(m, p, d) for m, p, d, _h in client.calls if p != "oauth/token"]
    assert calls == [
        (
            "POST",
            "category",
            {
                "id": new_id,
                "parentId": "root",
                "name": "Teller",
                "active": True,
                "afterCategoryId": "a",
            },
        ),
        (
            "PATCH",
            "category/b",
            {"parentId": "a", "name": "Becher", "active": True, "afterCategoryId": None},
        ),
        ("DELETE", "category/a", None),
        ("PATCH", "product/p1", {"categories": [{"id": "a"}]}),
        ("DELETE", "product/p1/categories/b", None),
    ]


def test_produkt_bringt_seine_kategorien_mit():
    assert parse_product({"id": "p", "categoryIds": ["a", "b"]}).category_ids == ("a", "b")
