"""Shopify (GraphQL Admin-API) – vorläufig, gegen keinen echten Shop geprüft.

Liest Produkte mit Varianten und Bestellungen, schreibt Bestand und „erfüllt“. Artikel aus dem
ERP anlegen und pflegen kann der Adapter noch nicht. Zugang: Admin-API-Token einer eigenen App.
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from .clients import Http, OrderData, OrderLine, ProductData, ShopAddress, ShopError, dec, gross

API_VERSION = "2025-01"
DEFAULT_OPTION = ("Title", "Default Title")  # Produkt ohne echte Varianten


def _money(node: dict | None) -> Decimal | None:
    return dec(((node or {}).get("shopMoney") or {}).get("amount"))


def _address(raw: dict | None) -> ShopAddress | None:
    if not raw:
        return None
    return ShopAddress(
        company=raw.get("company"),
        first_name=raw.get("firstName"),
        last_name=raw.get("lastName"),
        street=raw.get("address1"),
        extra=raw.get("address2"),
        zip_code=raw.get("zip"),
        city=raw.get("city"),
        country=raw.get("countryCodeV2"),
        phone=raw.get("phone"),
    )


def parse_products(node: dict) -> list[ProductData]:
    variants = [e["node"] for e in (node.get("variants") or {}).get("edges") or []]
    active = node.get("status") in (None, "ACTIVE")
    single = len(variants) == 1 and tuple(
        (o.get("name"), o.get("value")) for o in variants[0].get("selectedOptions") or []
    ) in ((DEFAULT_OPTION,), ())
    out = []
    if not single:
        out.append(
            ProductData(
                external_id=str(node.get("id")),
                name=node.get("title") or "",
                description=node.get("description") or None,
                active=active,
            )
        )
    for var in variants:
        out.append(
            ProductData(
                external_id=str(var.get("id")),
                parent_id=None if single else str(node.get("id")),
                sku=var.get("sku") or None,
                name=node.get("title") or "",
                description=node.get("description") or None,
                price_gross=dec(var.get("price")),
                stock=dec(var.get("inventoryQuantity")),
                ean=var.get("barcode") or None,
                active=active,
                options=()
                if single
                else tuple(
                    sorted(
                        (o.get("name") or "", o.get("value") or "")
                        for o in var.get("selectedOptions") or []
                    )
                ),
            )
        )
    return out


def parse_order(raw: dict) -> OrderData:
    net = raw.get("taxesIncluded") is False
    lines: list[OrderLine] = []
    for edge in (raw.get("lineItems") or {}).get("edges") or []:
        node = edge["node"]
        rates = [dec(t.get("ratePercentage")) for t in node.get("taxLines") or []]
        rate = rates[0] if rates else None
        lines.append(
            OrderLine(
                "product",
                node.get("title") or "",
                dec(node.get("quantity")) or Decimal(1),
                gross(_money(node.get("originalUnitPriceSet")) or Decimal(0), rate, net),
                rate,
                external_id=(node.get("variant") or {}).get("id"),
                sku=node.get("sku") or None,
            )
        )
    discount = _money(raw.get("totalDiscountsSet")) or Decimal(0)
    if discount:
        lines.append(OrderLine("discount", "Rabatt", Decimal(1), -discount))
    for edge in (raw.get("shippingLines") or {}).get("edges") or []:
        node = edge["node"]
        amount = _money(node.get("originalPriceSet")) or Decimal(0)
        if amount:
            rates = [dec(t.get("ratePercentage")) for t in node.get("taxLines") or []]
            rate = rates[0] if rates else None
            lines.append(
                OrderLine(
                    "shipping",
                    node.get("title") or "Versandkosten",
                    Decimal(1),
                    gross(amount, rate, net),
                    rate,
                )
            )
    customer = raw.get("customer") or {}
    if raw.get("cancelledAt"):
        state = "cancelled"
    elif raw.get("displayFulfillmentStatus") == "FULFILLED":
        state = "completed"
    else:
        state = "open"
    billing = _address(raw.get("billingAddress")) or ShopAddress(
        first_name=customer.get("firstName"), last_name=customer.get("lastName")
    )
    shipping = _address(raw.get("shippingAddress"))
    return OrderData(
        external_id=str(raw.get("id")),
        number=raw.get("name"),
        ordered_at=raw.get("createdAt"),
        updated_at=raw.get("updatedAt"),
        email=raw.get("email") or customer.get("email"),
        customer_id=customer.get("id"),
        billing=billing,
        shipping=shipping if shipping != billing else None,
        lines=lines,
        total_gross=_money(raw.get("currentTotalPriceSet") or raw.get("totalPriceSet")),
        state=state,
        payment_state=(raw.get("displayFinancialStatus") or "").lower() or None,
    )


ADDRESS = "company firstName lastName address1 address2 zip city countryCodeV2 phone"
ORDERS = f"""query($cursor: String, $query: String) {{
  orders(first: 50, after: $cursor, query: $query, sortKey: CREATED_AT) {{
    edges {{ node {{ id name email createdAt updatedAt cancelledAt taxesIncluded
      displayFulfillmentStatus displayFinancialStatus
      totalPriceSet {{ shopMoney {{ amount }} }} currentTotalPriceSet {{ shopMoney {{ amount }} }}
      totalDiscountsSet {{ shopMoney {{ amount }} }}
      customer {{ id email firstName lastName }}
      billingAddress {{ {ADDRESS} }} shippingAddress {{ {ADDRESS} }}
      lineItems(first: 100) {{ edges {{ node {{ title sku quantity variant {{ id }}
        taxLines {{ ratePercentage }} originalUnitPriceSet {{ shopMoney {{ amount }} }} }} }} }}
      shippingLines(first: 5) {{ edges {{ node {{ title taxLines {{ ratePercentage }}
        originalPriceSet {{ shopMoney {{ amount }} }} }} }} }} }} }}
    pageInfo {{ hasNextPage endCursor }} }} }}"""
PRODUCTS = """query($cursor: String) { products(first: 50, after: $cursor) {
  edges { node { id title status description
    variants(first: 100) { edges { node { id sku price barcode inventoryQuantity
      selectedOptions { name value } } } } } }
  pageInfo { hasNextPage endCursor } } }"""


class ShopifyClient(Http):
    def _endpoint(self) -> str:
        base = self.conf.base_url.strip().rstrip("/")
        if not base.lower().startswith("https://"):
            base = "https://" + base.split("://", 1)[-1]
        return f"{base}/admin/api/{API_VERSION}/graphql.json"

    def _gql(self, query: str, variables: dict | None = None) -> dict:
        _status, data = self.request(
            "POST",
            self._endpoint(),
            headers={
                "X-Shopify-Access-Token": self.conf.secret,
                "Content-Type": "application/json",
            },
            json_data={"query": query, "variables": variables or {}},
        )
        if isinstance(data, dict) and data.get("errors"):
            raise ShopError(f"Shopify-Fehler: {str(data['errors'])[:300]}")
        return (data or {}).get("data") or {}

    def _paged(self, query: str, key: str, variables: dict | None = None) -> list[dict]:
        out: list[dict] = []
        cursor = None
        for _ in range(2000):
            section = self._gql(query, {**(variables or {}), "cursor": cursor}).get(key) or {}
            out.extend(e["node"] for e in section.get("edges") or [])
            page = section.get("pageInfo") or {}
            if not page.get("hasNextPage"):
                break
            cursor = page.get("endCursor")
        return out

    @staticmethod
    def _user_errors(data: dict, key: str, action: str) -> None:
        errors = (data.get(key) or {}).get("userErrors") or []
        if errors:
            raise ShopError(f"Shopify: {action} fehlgeschlagen: {errors[0].get('message')}")

    def test(self) -> dict[str, Any]:
        self._gql("query { shop { name } }")
        return {}

    def list_products(self) -> list[ProductData]:
        out: list[ProductData] = []
        for node in self._paged(PRODUCTS, "products"):
            out.extend(parse_products(node))
        return out

    def list_orders(self, since: date | None, changed_after: datetime | None) -> list[OrderData]:
        parts = []
        if since:
            parts.append(f"created_at:>={since.isoformat()}")
        if changed_after:
            parts.append(f"updated_at:>={changed_after.isoformat()}")
        rows = self._paged(ORDERS, "orders", {"query": " ".join(parts) or None})
        return [parse_order(r) for r in rows]

    def set_stock(self, external_id: str, quantity: Decimal) -> None:
        data = self._gql(
            "query($id: ID!) { productVariant(id: $id) { inventoryItem { id } } "
            "locations(first: 1) { edges { node { id } } } }",
            {"id": external_id},
        )
        item_id = ((data.get("productVariant") or {}).get("inventoryItem") or {}).get("id")
        edges = (data.get("locations") or {}).get("edges") or []
        if not item_id or not edges:
            raise ShopError("Shopify: Lagerartikel oder Standort nicht gefunden")
        result = self._gql(
            """mutation($input: InventorySetQuantitiesInput!) {
              inventorySetQuantities(input: $input) { userErrors { field message } } }""",
            {
                "input": {
                    "name": "available",
                    "reason": "correction",
                    "ignoreCompareQuantity": True,
                    "quantities": [
                        {
                            "inventoryItemId": item_id,
                            "locationId": edges[0]["node"]["id"],
                            "quantity": max(int(quantity), 0),
                        }
                    ],
                }
            },
        )
        self._user_errors(result, "inventorySetQuantities", "Bestand setzen")

    def set_fulfilled(self, external_id: str) -> None:
        data = self._gql(
            """query($id: ID!) { order(id: $id) { fulfillmentOrders(first: 10)
              { edges { node { id status } } } } }""",
            {"id": external_id},
        )
        edges = ((data.get("order") or {}).get("fulfillmentOrders") or {}).get("edges") or []
        for edge in edges:
            node = edge["node"]
            if node.get("status") in ("OPEN", "IN_PROGRESS"):
                result = self._gql(
                    """mutation($fulfillment: FulfillmentInput!) {
                      fulfillmentCreate(fulfillment: $fulfillment) {
                        userErrors { field message } } }""",
                    {
                        "fulfillment": {
                            "lineItemsByFulfillmentOrder": [{"fulfillmentOrderId": node["id"]}],
                            "notifyCustomer": False,
                        }
                    },
                )
                self._user_errors(result, "fulfillmentCreate", "Erfüllen")
