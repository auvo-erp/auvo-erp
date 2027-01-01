"""PrestaShop (Webservice, XML) – vorläufig, gegen keinen echten Shop geprüft.

Liest Produkte (ohne Kombinationen) und Bestellungen, schreibt Bestand und „versandt“. Artikel
aus dem ERP anlegen und pflegen kann der Adapter noch nicht. Zugang: Webservice-Schlüssel als
Benutzername der Basic-Auth.
"""

from datetime import date, datetime
from decimal import Decimal
from xml.etree import ElementTree as ET

from .clients import Http, OrderData, OrderLine, ProductData, ShopAddress, ShopError, dec

PAGE = 100
STATE_SHIPPED = 4  # Standard-Status „Versandt“
STATE_DELIVERED = 5
STATE_CANCELLED = 6


def _text(row, path: str) -> str | None:
    el = row.find(path) if row is not None else None
    if el is None or el.text is None:
        return None
    return el.text.strip() or None


def _lang(row, path: str) -> str | None:
    """Mehrsprachiges Feld: erster Eintrag mit Text."""
    for el in row.findall(f"{path}/language") if row is not None else []:
        if el.text and el.text.strip():
            return el.text.strip()
    return _text(row, path)


def parse_product(raw) -> ProductData:
    # `price` ist in PrestaShop netto; das ERP führt die Preise, daher hier ohne Preis
    return ProductData(
        external_id=_text(raw, "id") or "",
        sku=_text(raw, "reference"),
        name=_lang(raw, "name") or "",
        description=_lang(raw, "description_short") or _lang(raw, "description"),
        ean=_text(raw, "ean13"),
        active=(_text(raw, "active") or "1") == "1",
    )


def parse_order(raw, *, email: str | None, billing: ShopAddress, shipping: ShopAddress | None):
    lines: list[OrderLine] = []
    rows = raw.find("associations/order_rows")
    for row in rows.findall("order_row") if rows is not None else []:
        product = _text(row, "product_id")
        combination = _text(row, "product_attribute_id")
        external = f"{product}-{combination}" if combination and combination != "0" else product
        lines.append(
            OrderLine(
                "product",
                _text(row, "product_name") or "",
                dec(_text(row, "product_quantity")) or Decimal(1),
                dec(_text(row, "unit_price_tax_incl")) or Decimal(0),
                None,
                external_id=external,
                sku=_text(row, "product_reference"),
            )
        )
    discount = dec(_text(raw, "total_discounts_tax_incl")) or Decimal(0)
    if discount:
        lines.append(OrderLine("discount", "Rabatt", Decimal(1), -discount))
    shipping_cost = dec(_text(raw, "total_shipping_tax_incl")) or Decimal(0)
    if shipping_cost:
        lines.append(
            OrderLine(
                "shipping",
                "Versandkosten",
                Decimal(1),
                shipping_cost,
                dec(_text(raw, "carrier_tax_rate")),
            )
        )
    state_id = int(_text(raw, "current_state") or 0)
    state = {STATE_CANCELLED: "cancelled", STATE_DELIVERED: "completed"}.get(state_id, "open")
    return OrderData(
        external_id=_text(raw, "id") or "",
        number=_text(raw, "reference"),
        ordered_at=_text(raw, "date_add"),
        updated_at=_text(raw, "date_upd"),
        email=email,
        customer_id=_text(raw, "id_customer"),
        billing=billing,
        shipping=shipping,
        lines=lines,
        total_gross=dec(_text(raw, "total_paid_tax_incl")),
        state=state,
        payment_state="paid" if _text(raw, "valid") == "1" else None,
    )


class PrestaShopClient(Http):
    def __init__(self, conf):
        super().__init__(conf)
        self._emails: dict[str, str | None] = {}
        self._countries: dict[str, str | None] = {}

    def _url(self, resource: str) -> str:
        return f"{self.conf.base_url.rstrip('/')}/api/{resource}"

    def _get(self, resource: str, params: dict | None = None):
        _status, text = self.request(
            "GET",
            self._url(resource),
            headers={"Accept": "application/xml"},
            params=params,
            auth=(self.conf.secret, ""),
        )
        return ET.fromstring(str(text))

    def _send(self, method: str, resource: str, xml: str) -> None:
        self.request(
            method,
            self._url(resource),
            content=xml.encode(),
            headers={"Content-Type": "application/xml"},
            auth=(self.conf.secret, ""),
        )

    @staticmethod
    def _rows(root, name: str) -> list:
        container = root.find(name + "s")
        return list(container) if container is not None else []

    def _list(self, resource: str, singular: str, params: dict | None = None) -> list:
        out: list = []
        offset = 0
        while offset < 100_000:
            root = self._get(
                resource, {**(params or {}), "display": "full", "limit": f"{offset},{PAGE}"}
            )
            rows = self._rows(root, singular)
            out.extend(rows)
            if len(rows) < PAGE:
                break
            offset += PAGE
        return out

    def test(self) -> dict:
        self._get("products", {"limit": "1"})
        return {}

    def list_products(self) -> list[ProductData]:
        products = [parse_product(r) for r in self._list("products", "product")]
        stocks: dict[str, Decimal] = {}
        for row in self._list(
            "stock_availables", "stock_available", {"filter[id_product_attribute]": "0"}
        ):
            qty = dec(_text(row, "quantity"))
            if _text(row, "id_product") and qty is not None:
                stocks[_text(row, "id_product") or ""] = qty
        for product in products:
            product.stock = stocks.get(product.external_id)
        return products

    def _email(self, customer_id: str | None) -> str | None:
        if not customer_id:
            return None
        if customer_id not in self._emails:
            root = self._get(f"customers/{customer_id}")
            self._emails[customer_id] = _text(root.find("customer"), "email")
        return self._emails[customer_id]

    def _address(self, address_id: str | None) -> ShopAddress | None:
        if not address_id or address_id == "0":
            return None
        row = self._get(f"addresses/{address_id}").find("address")
        country_id = _text(row, "id_country")
        if country_id and country_id not in self._countries:
            self._countries[country_id] = _text(
                self._get(f"countries/{country_id}").find("country"), "iso_code"
            )
        return ShopAddress(
            company=_text(row, "company"),
            first_name=_text(row, "firstname"),
            last_name=_text(row, "lastname"),
            street=_text(row, "address1"),
            extra=_text(row, "address2"),
            zip_code=_text(row, "postcode"),
            city=_text(row, "city"),
            country=self._countries.get(country_id or ""),
            phone=_text(row, "phone") or _text(row, "phone_mobile"),
        )

    def list_orders(self, since: date | None, changed_after: datetime | None) -> list[OrderData]:
        params = {"date": "1", "sort": "[id_ASC]"}
        if since:
            params["filter[date_add]"] = f">[{since.isoformat()} 00:00:00]"
        if changed_after:
            params["filter[date_upd]"] = f">[{changed_after.strftime('%Y-%m-%d %H:%M:%S')}]"
        out = []
        for raw in self._list("orders", "order", params):
            billing = self._address(_text(raw, "id_address_invoice")) or ShopAddress()
            delivery = _text(raw, "id_address_delivery")
            shipping = (
                self._address(delivery) if delivery != _text(raw, "id_address_invoice") else None
            )
            out.append(
                parse_order(
                    raw,
                    email=self._email(_text(raw, "id_customer")),
                    billing=billing,
                    shipping=shipping,
                )
            )
        return out

    def set_stock(self, external_id: str, quantity: Decimal) -> None:
        rows = self._list(
            "stock_availables",
            "stock_available",
            {"filter[id_product]": f"[{external_id}]", "filter[id_product_attribute]": "0"},
        )
        if not rows:
            raise ShopError(f"Kein Lagerbestand im Shop für Produkt {external_id}")
        row = rows[0]
        said = _text(row, "id")
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?><prestashop><stock_available>'
            f"<id>{said}</id><id_product>{external_id}</id_product>"
            "<id_product_attribute>0</id_product_attribute>"
            f"<id_shop>{_text(row, 'id_shop') or 1}</id_shop>"
            f"<depends_on_stock>{_text(row, 'depends_on_stock') or 0}</depends_on_stock>"
            f"<out_of_stock>{_text(row, 'out_of_stock') or 2}</out_of_stock>"
            f"<quantity>{max(int(quantity), 0)}</quantity></stock_available></prestashop>"
        )
        self._send("PUT", f"stock_availables/{said}", xml)

    def set_fulfilled(self, external_id: str) -> None:
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?><prestashop><order_history>'
            f"<id_order>{external_id}</id_order><id_order_state>{STATE_SHIPPED}</id_order_state>"
            "</order_history></prestashop>"
        )
        self._send("POST", "order_histories", xml)
