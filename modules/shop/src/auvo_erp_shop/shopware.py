"""Shopware 6: Admin-API (JSON), Zugang über eine Integration.

In Shopware unter Einstellungen → System → Integrationen eine Integration anlegen (mit
Administrator-Rechten oder passender Rolle); deren Zugangsschlüssel und Geheimschlüssel
gehören in die Verbindung. Varianten sind Produkte mit `parentId`; ihre Ausprägungen sind
Eigenschaften (`property_group` mit `property_group_option`).
"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from .clients import (
    CatalogItem,
    CategoryData,
    CategoryWrite,
    Http,
    OrderData,
    OrderLine,
    ProductData,
    ShopAddress,
    ShopError,
    dec,
    gross,
)

PAGE = 250
MAX_PAGES = 400
# Standardwährung in Shopware (Defaults::CURRENCY), Ersatz, falls EUR nicht gefunden wird
DEFAULT_CURRENCY = "b7d2554b0ce847cd82f3ac9bd1c0dfca"
# Sichtbarkeit „überall“ im Verkaufskanal
VISIBILITY_ALL = 30


def _new_id() -> str:
    return uuid.uuid4().hex


def _address(raw: dict | None) -> ShopAddress | None:
    if not raw:
        return None
    country = raw.get("country") if isinstance(raw.get("country"), dict) else {}
    return ShopAddress(
        company=raw.get("company") or None,
        first_name=raw.get("firstName") or None,
        last_name=raw.get("lastName") or None,
        street=raw.get("street") or None,
        extra=raw.get("additionalAddressLine1") or None,
        zip_code=raw.get("zipcode") or None,
        city=raw.get("city") or None,
        country=country.get("iso") or None,
        phone=raw.get("phoneNumber") or None,
    )


def _rate(taxes: list | None, rules: list | None = None) -> Decimal | None:
    for entry in (taxes or []) + (rules or []):
        if isinstance(entry, dict) and entry.get("taxRate") is not None:
            return dec(entry["taxRate"])
    return None


def parse_product(raw: dict) -> ProductData:
    prices = raw.get("price") or []
    price = dec(prices[0].get("gross")) if prices and isinstance(prices[0], dict) else None
    options = tuple(
        ((o.get("group") or {}).get("name") or "", o.get("name") or "")
        for o in raw.get("options") or []
        if isinstance(o, dict)
    )
    return ProductData(
        external_id=str(raw.get("id")),
        parent_id=raw.get("parentId"),
        sku=raw.get("productNumber"),
        name=raw.get("name") or "",
        description=raw.get("description"),
        price_gross=price,
        tax_rate=dec((raw.get("tax") or {}).get("taxRate")),
        stock=dec(raw.get("stock")),
        ean=raw.get("ean") or None,
        active=bool(raw.get("active", True)),
        options=tuple(sorted(options)),
        category_ids=tuple(str(c) for c in raw.get("categoryIds") or []),
    )


def parse_category(raw: dict, root_id: str) -> CategoryData:
    parent = raw.get("parentId")
    name = raw.get("name") or (raw.get("translated") or {}).get("name") or ""
    return CategoryData(
        external_id=str(raw.get("id")),
        parent_id=None if parent == root_id else parent,
        name=name,
        active=bool(raw.get("active", True)),
        after_id=raw.get("afterCategoryId"),
    )


def _amount_lines(kind: str, name: str, item: dict, net: bool) -> list[OrderLine]:
    """Rabatt, Gutschein oder Versand: eine Position je Steuersatz (Shopware verteilt
    Rabatte anteilig auf die Steuersätze der Waren)."""
    price = item.get("price") if isinstance(item.get("price"), dict) else item
    taxes = [t for t in (price.get("calculatedTaxes") or []) if isinstance(t, dict)]
    if taxes and any(t.get("price") is not None for t in taxes):
        out = []
        for t in taxes:
            rate = dec(t.get("taxRate"))
            amount = dec(t.get("price")) or Decimal(0)
            if amount:
                out.append(OrderLine(kind, name, Decimal(1), gross(amount, rate, net), rate))
        return out
    total = dec(price.get("totalPrice") or item.get("totalPrice")) or Decimal(0)
    if not total:
        return []
    rate = _rate(price.get("calculatedTaxes"), price.get("taxRules"))
    return [OrderLine(kind, name, Decimal(1), gross(total, rate, net), rate)]


def parse_order(raw: dict) -> OrderData:
    price = raw.get("price") or {}
    net = price.get("taxStatus") == "net"
    customer = raw.get("orderCustomer") or {}
    addresses = {a.get("id"): a for a in raw.get("addresses") or [] if isinstance(a, dict)}
    billing = _address(addresses.get(raw.get("billingAddressId")) or raw.get("billingAddress"))
    deliveries = raw.get("deliveries") or []
    shipping = _address(deliveries[0].get("shippingOrderAddress")) if deliveries else None

    lines: list[OrderLine] = []
    items = [i for i in raw.get("lineItems") or [] if not i.get("parentId")]
    items.sort(key=lambda i: i.get("position") or 0)
    for item in items:
        label = item.get("label") or ""
        if item.get("type") == "product":
            item_price = item.get("price") or {}
            rate = _rate(item_price.get("calculatedTaxes"), item_price.get("taxRules"))
            payload = item.get("payload") if isinstance(item.get("payload"), dict) else {}
            lines.append(
                OrderLine(
                    "product",
                    label,
                    dec(item.get("quantity")) or Decimal(1),
                    gross(dec(item.get("unitPrice")) or Decimal(0), rate, net),
                    rate,
                    external_id=item.get("productId") or item.get("referencedId"),
                    sku=payload.get("productNumber"),
                )
            )
        elif item.get("type") in ("promotion", "discount", "credit"):
            lines += _amount_lines("discount", label or "Rabatt", item, net)
        else:
            lines += _amount_lines("fee", label or "Zuschlag", item, net)
    lines += _amount_lines("shipping", "Versandkosten", raw.get("shippingCosts") or {}, net)

    transactions = sorted(
        (t for t in raw.get("transactions") or [] if isinstance(t, dict)),
        key=lambda t: t.get("createdAt") or "",
    )
    payment = (
        ((transactions[-1].get("stateMachineState") or {}).get("technicalName"))
        if transactions
        else None
    )
    state = (raw.get("stateMachineState") or {}).get("technicalName") or "open"
    return OrderData(
        external_id=str(raw.get("id")),
        number=raw.get("orderNumber"),
        ordered_at=raw.get("orderDateTime"),
        updated_at=raw.get("updatedAt") or raw.get("createdAt"),
        email=customer.get("email"),
        customer_id=customer.get("customerId"),
        vat_id=(addresses.get(raw.get("billingAddressId")) or {}).get("vatId")
        or next(iter(customer.get("vatIds") or []), None),
        billing=billing
        or ShopAddress(
            company=customer.get("company"),
            first_name=customer.get("firstName"),
            last_name=customer.get("lastName"),
        ),
        shipping=shipping,
        lines=lines,
        total_gross=dec(raw.get("amountTotal")),
        state=state if state in ("open", "in_progress", "completed", "cancelled") else "open",
        payment_state=payment,
    )


def _price(currency_id: str, item: CatalogItem) -> list[dict]:
    net = item.price_gross / (1 + item.tax_rate / 100) if item.tax_rate else item.price_gross
    return [
        {
            "currencyId": currency_id,
            "gross": float(item.price_gross),
            "net": float(round(net, 4)),
            "linked": True,
        }
    ]


class ShopwareClient(Http):
    catalog = True

    def __init__(self, conf):
        super().__init__(conf)
        self._tax_ids: dict[Decimal, str] = {}
        self._option_ids: dict[tuple[str, str], str] = {}
        self._currency: str | None = None

    # ---------- Zugang ----------

    def _base(self) -> str:
        return self.conf.base_url.rstrip("/")

    def _auth(self) -> str:
        if self._token:
            return self._token
        if not self.conf.client_id or not self.conf.secret:
            raise ShopError("Zugangsschlüssel und Geheimschlüssel der Integration fehlen")
        _status, data = self.request(
            "POST",
            f"{self._base()}/api/oauth/token",
            headers={"Accept": "application/json"},
            json_data={
                "grant_type": "client_credentials",
                "client_id": self.conf.client_id,
                "client_secret": self.conf.secret,
            },
        )
        token = (data or {}).get("access_token") if isinstance(data, dict) else None
        if not token:
            raise ShopError("Shopware hat keinen Zugangstoken gegeben")
        self._token = str(token)
        return self._token

    def _api(self, method: str, path: str, payload: dict | None = None, *, inherit=False) -> Any:
        """Anfrage an die Admin-API; bei abgelaufenem Token (401) einmal neu anmelden."""
        for attempt in (1, 2):
            headers = {
                "Authorization": f"Bearer {self._auth()}",
                "Accept": "application/json",
                "Content-Type": "application/json",
            }
            if inherit:
                headers["sw-inheritance"] = "1"  # Varianten erben Name, Preis usw.
            try:
                _status, data = self.request(
                    method, f"{self._base()}/api/{path}", headers=headers, json_data=payload
                )
                return data
            except ShopError as exc:
                if exc.status == 401 and attempt == 1:
                    self._token = None
                    continue
                raise
        return None  # pragma: no cover

    def _search(self, entity: str, criteria: dict, *, inherit=False) -> list[dict]:
        out: list[dict] = []
        for page in range(1, MAX_PAGES + 1):
            data = self._api(
                "POST",
                f"search/{entity}",
                {**criteria, "page": page, "limit": PAGE},
                inherit=inherit,
            )
            rows = (data or {}).get("data") or []
            out.extend(rows)
            if len(rows) < PAGE:
                break
        return out

    def _first(self, entity: str, filters: list[dict], associations: dict | None = None):
        data = self._api(
            "POST",
            f"search/{entity}",
            {
                "limit": 1,
                "filter": filters,
                **({"associations": associations} if associations else {}),
            },
        )
        rows = (data or {}).get("data") or []
        return rows[0] if rows else None

    def test(self) -> dict[str, Any]:
        channels = self._search("sales-channel", {})
        return {
            "sales_channels": [
                {"id": c.get("id"), "name": c.get("name") or c.get("id")} for c in channels
            ]
        }

    # ---------- Lesen ----------

    def list_products(self) -> list[ProductData]:
        rows = self._search(
            "product",
            {"associations": {"options": {"associations": {"group": {}}}, "tax": {}}},
            inherit=True,
        )
        return [parse_product(r) for r in rows]

    def list_orders(self, since: date | None, changed_after: datetime | None) -> list[OrderData]:
        filters: list[dict] = []
        if since:
            filters.append(
                {
                    "type": "range",
                    "field": "orderDateTime",
                    "parameters": {"gte": since.isoformat()},
                }
            )
        if changed_after:
            stamp = changed_after.isoformat()
            filters.append(
                {
                    "type": "multi",
                    "operator": "or",
                    "queries": [
                        {"type": "range", "field": "updatedAt", "parameters": {"gte": stamp}},
                        {"type": "range", "field": "createdAt", "parameters": {"gte": stamp}},
                    ],
                }
            )
        rows = self._search(
            "order",
            {
                "filter": filters,
                "sort": [{"field": "orderDateTime", "order": "ASC"}],
                "associations": {
                    "lineItems": {},
                    "orderCustomer": {},
                    "addresses": {"associations": {"country": {}}},
                    "deliveries": {
                        "associations": {"shippingOrderAddress": {"associations": {"country": {}}}}
                    },
                    "stateMachineState": {},
                    "transactions": {"associations": {"stateMachineState": {}}},
                },
            },
        )
        return [parse_order(r) for r in rows]

    # ---------- Schreiben ----------

    def _currency_id(self) -> str:
        if self._currency is None:
            row = self._first("currency", [{"type": "equals", "field": "isoCode", "value": "EUR"}])
            self._currency = (row or {}).get("id") or DEFAULT_CURRENCY
        return self._currency

    def _tax_id(self, rate: Decimal) -> str:
        if rate not in self._tax_ids:
            row = self._first("tax", [{"type": "equals", "field": "taxRate", "value": float(rate)}])
            if not row:
                raise ShopError(f"In Shopware gibt es keinen Steuersatz {rate} %")
            self._tax_ids[rate] = row["id"]
        return self._tax_ids[rate]

    def _option_id(self, group: str, option: str) -> str:
        """Eigenschaft (Merkmal) und Ausprägung suchen, sonst anlegen."""
        key = (group, option)
        if key in self._option_ids:
            return self._option_ids[key]
        found = self._first(
            "property-group",
            [{"type": "equals", "field": "name", "value": group}],
            {"options": {}},
        )
        if found is None:
            group_id = _new_id()
            self._api(
                "POST",
                "property-group",
                {
                    "id": group_id,
                    "name": group,
                    "displayType": "text",
                    "sortingType": "alphanumeric",
                },
            )
            options = []
        else:
            group_id, options = found["id"], found.get("options") or []
        hit = next((o for o in options if (o.get("name") or "") == option), None)
        if hit is not None:
            option_id = hit["id"]
        else:
            option_id = _new_id()
            self._api(
                "POST",
                "property-group-option",
                {"id": option_id, "groupId": group_id, "name": option},
            )
        self._option_ids[key] = option_id
        return option_id

    def _variant_payload(self, variant: CatalogItem) -> dict:
        payload: dict[str, Any] = {
            "productNumber": variant.sku,
            "stock": 0,
            "active": variant.active,
            "ean": variant.ean,
            "price": _price(self._currency_id(), variant),
            "options": [{"id": self._option_id(g, o)} for g, o in variant.options],
        }
        return payload

    def create_product(
        self,
        parent: CatalogItem,
        variants: list[CatalogItem],
        *,
        sales_channel_id: str | None,
        active: bool,
    ) -> tuple[str, dict[str, str]]:
        parent_id = _new_id()
        payload: dict[str, Any] = {
            "id": parent_id,
            "productNumber": parent.sku,
            "name": parent.name,
            "description": parent.description or "",
            "stock": 0,
            "active": active and parent.active,
            "ean": parent.ean,
            "taxId": self._tax_id(parent.tax_rate),
            "price": _price(self._currency_id(), parent),
        }
        if sales_channel_id:
            payload["visibilities"] = [
                {"salesChannelId": sales_channel_id, "visibility": VISIBILITY_ALL}
            ]
        ids: dict[str, str] = {}
        if variants:
            option_ids = sorted({self._option_id(g, o) for v in variants for g, o in v.options})
            payload["configuratorSettings"] = [{"optionId": i} for i in option_ids]
            children = []
            for variant in variants:
                ids[variant.sku] = _new_id()
                children.append({"id": ids[variant.sku], **self._variant_payload(variant)})
            payload["children"] = children
        self._api("POST", "product", payload)
        return parent_id, ids

    def add_variant(self, parent_id: str, variant: CatalogItem) -> str:
        parent = self._first(
            "product",
            [{"type": "equals", "field": "id", "value": parent_id}],
            {"configuratorSettings": {}},
        )
        if parent is None:
            raise ShopError("Grundartikel im Shop nicht gefunden")
        known = {s.get("optionId") for s in parent.get("configuratorSettings") or []}
        missing = [
            self._option_id(g, o) for g, o in variant.options if self._option_id(g, o) not in known
        ]
        if missing:
            self._api(
                "PATCH",
                f"product/{parent_id}",
                {"configuratorSettings": [{"optionId": i} for i in missing]},
            )
        variant_id = _new_id()
        self._api(
            "POST",
            "product",
            {"id": variant_id, "parentId": parent_id, **self._variant_payload(variant)},
        )
        return variant_id

    def update_product(self, external_id: str, item: CatalogItem, *, is_variant: bool) -> None:
        # leere Angaben im ERP überschreiben den Shop nicht; aktiv schaltet nur der Shop,
        # das ERP schaltet archivierte Artikel ab
        payload: dict[str, Any] = {
            "productNumber": item.sku,
            "price": _price(self._currency_id(), item),
        }
        if item.ean:
            payload["ean"] = item.ean
        if not item.active:
            payload["active"] = False
        if not is_variant:
            payload |= {"name": item.name, "taxId": self._tax_id(item.tax_rate)}
            if item.description:
                payload["description"] = item.description
        self._api("PATCH", f"product/{external_id}", payload)

    # ---------- Kategorien ----------

    def category_root(self, sales_channel_id: str) -> str:
        channel = self._first(
            "sales-channel", [{"type": "equals", "field": "id", "value": sales_channel_id}]
        )
        root = (channel or {}).get("navigationCategoryId")
        if not root:
            raise ShopError("Startkategorie des Verkaufskanals nicht gefunden")
        return str(root)

    def list_categories(self, root_id: str) -> list[CategoryData]:
        rows = self._search(
            "category", {"filter": [{"type": "contains", "field": "path", "value": root_id}]}
        )
        return [parse_category(r, root_id) for r in rows if r.get("id") != root_id]

    def _category_payload(self, root_id: str, category: CategoryWrite) -> dict[str, Any]:
        return {
            "parentId": category.parent_id or root_id,
            "name": category.name,
            "active": category.active,
            "afterCategoryId": category.after_id,
        }

    def create_category(self, root_id: str, category: CategoryWrite) -> str:
        category_id = _new_id()
        self._api(
            "POST", "category", {"id": category_id, **self._category_payload(root_id, category)}
        )
        return category_id

    def update_category(self, root_id: str, external_id: str, category: CategoryWrite) -> None:
        self._api("PATCH", f"category/{external_id}", self._category_payload(root_id, category))

    def delete_category(self, external_id: str) -> None:
        try:
            self._api("DELETE", f"category/{external_id}")
        except ShopError as exc:
            if exc.status != 404:  # schon weg
                raise

    def set_product_categories(self, external_id: str, add: list[str], remove: list[str]) -> None:
        if add:
            self._api("PATCH", f"product/{external_id}", {"categories": [{"id": c} for c in add]})
        for category_id in remove:
            try:
                self._api("DELETE", f"product/{external_id}/categories/{category_id}")
            except ShopError as exc:
                if exc.status != 404:
                    raise

    def set_stock(self, external_id: str, quantity: Decimal) -> None:
        self._api("PATCH", f"product/{external_id}", {"stock": max(int(quantity), 0)})

    def set_fulfilled(self, external_id: str) -> None:
        """Lieferung „versandt“, Bestellung „abgeschlossen“ (über „in Bearbeitung“)."""
        order = self._first(
            "order",
            [{"type": "equals", "field": "id", "value": external_id}],
            {"stateMachineState": {}, "deliveries": {"associations": {"stateMachineState": {}}}},
        )
        if order is None:
            raise ShopError("Bestellung im Shop nicht gefunden")
        for delivery in order.get("deliveries") or []:
            state = (delivery.get("stateMachineState") or {}).get("technicalName")
            if state == "open":
                self._api("POST", f"_action/order_delivery/{delivery['id']}/state/ship", {})
        state = (order.get("stateMachineState") or {}).get("technicalName")
        if state == "open":
            self._api("POST", f"_action/order/{external_id}/state/process", {})
            state = "in_progress"
        if state == "in_progress":
            self._api("POST", f"_action/order/{external_id}/state/complete", {})
