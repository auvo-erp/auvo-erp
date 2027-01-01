"""Gemeinsame Typen und HTTP-Zugang der Shop-Adapter.

Die Adapter (`shopware.py`, `prestashop.py`, `shopify.py`) lesen Produkte und Bestellungen in
dieselben Datensätze und schreiben Bestand und Status zurück. Nur Adapter mit `catalog = True`
(bisher Shopware) legen Artikel an und pflegen sie, denn das ERP führt die Artikel. Der
Transport läuft über `request`, in Tests ersetzbar; Adapter laufen synchron im Thread.
"""

from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any

TIMEOUT = 60


class ShopError(RuntimeError):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class ConnConf:
    system: str
    base_url: str
    username: str | None = None
    client_id: str | None = None
    secret: str = ""
    secret2: str | None = None


@dataclass
class ShopAddress:
    company: str | None = None
    first_name: str | None = None
    last_name: str | None = None
    street: str | None = None
    extra: str | None = None  # Adresszusatz
    zip_code: str | None = None
    city: str | None = None
    country: str | None = None  # ISO 3166-1 alpha-2
    phone: str | None = None

    def person(self) -> str:
        return " ".join(p for p in (self.first_name, self.last_name) if p)

    def lines(self) -> list[str]:
        """Anschrift als Zeilen (für die Lieferanschrift am Auftrag)."""
        out = [p for p in (self.company, self.person(), self.street, self.extra) if p]
        city = " ".join(p for p in (self.zip_code, self.city) if p)
        if city:
            out.append(city)
        if self.country and self.country.upper() != "DE":
            out.append(self.country.upper())
        return out


@dataclass
class ProductData:
    """Produkt oder Variante, wie der Shop es liefert."""

    external_id: str
    parent_id: str | None = None  # bei Varianten: Produkt im Shop
    sku: str | None = None
    name: str = ""
    description: str | None = None
    price_gross: Decimal | None = None
    tax_rate: Decimal | None = None
    stock: Decimal | None = None
    ean: str | None = None
    active: bool = True
    options: tuple[tuple[str, str], ...] = ()  # (Merkmal, Ausprägung)
    category_ids: tuple[str, ...] = ()  # Kategorien im Shop (nur Grundartikel)


@dataclass
class CategoryData:
    """Kategorie, wie der Shop sie liefert (unter der Startkategorie)."""

    external_id: str
    parent_id: str | None  # None: direkt unter der Startkategorie
    name: str
    active: bool = True
    after_id: str | None = None  # Reihenfolge: steht hinter dieser Kategorie


@dataclass
class CategoryWrite:
    """Kategorie aus dem ERP für den Shop; `parent_id` None = unter der Startkategorie."""

    name: str
    parent_id: str | None
    active: bool = True
    after_id: str | None = None


@dataclass
class CatalogItem:
    """Artikel oder Variante aus dem ERP für den Shop."""

    sku: str
    name: str
    price_gross: Decimal
    tax_rate: Decimal
    description: str | None = None
    ean: str | None = None
    active: bool = True
    options: tuple[tuple[str, str], ...] = ()


@dataclass
class OrderLine:
    """Position einer Bestellung. kind: product, discount (Rabatt, Gutschein), shipping, fee."""

    kind: str
    name: str
    quantity: Decimal
    unit_price_gross: Decimal
    tax_rate: Decimal | None = None
    external_id: str | None = None  # Produkt/Variante im Shop
    sku: str | None = None


@dataclass
class OrderData:
    external_id: str
    number: str | None = None
    ordered_at: str | None = None  # ISO 8601
    updated_at: str | None = None
    email: str | None = None
    customer_id: str | None = None  # Kunde im Shop (auch Gast); sonst E-Mail
    vat_id: str | None = None
    billing: ShopAddress = field(default_factory=ShopAddress)
    shipping: ShopAddress | None = None
    lines: list[OrderLine] = field(default_factory=list)
    total_gross: Decimal | None = None
    state: str = "open"  # open | in_progress | completed | cancelled
    payment_state: str | None = None

    def customer_key(self) -> str | None:
        if self.customer_id:
            return self.customer_id
        return f"mail:{self.email.strip().lower()}" if self.email else None


def order_to_json(order: OrderData) -> dict[str, Any]:
    def plain(value):
        if isinstance(value, Decimal):
            return str(value)
        if isinstance(value, dict):
            return {k: plain(v) for k, v in value.items()}
        if isinstance(value, list | tuple):
            return [plain(v) for v in value]
        return value

    return plain(asdict(order))


def order_from_json(data: dict[str, Any]) -> OrderData:
    def dec(v):
        return Decimal(v) if v is not None else None

    lines = [
        OrderLine(
            kind=x["kind"],
            name=x["name"],
            quantity=Decimal(x["quantity"]),
            unit_price_gross=Decimal(x["unit_price_gross"]),
            tax_rate=dec(x.get("tax_rate")),
            external_id=x.get("external_id"),
            sku=x.get("sku"),
        )
        for x in data.get("lines") or []
    ]
    rest = {k: v for k, v in data.items() if k not in ("lines", "billing", "shipping")}
    return OrderData(
        **{**rest, "total_gross": dec(rest.get("total_gross"))},
        lines=lines,
        billing=ShopAddress(**(data.get("billing") or {})),
        shipping=ShopAddress(**data["shipping"]) if data.get("shipping") else None,
    )


def dec(value) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except Exception:  # noqa: BLE001 – unlesbarer Wert aus dem Shop
        return None


def gross(amount: Decimal, rate: Decimal | None, net: bool) -> Decimal:
    """Betrag brutto; `net`: der Shop rechnet netto (B2B), Steuer aufschlagen."""
    if not net or not rate:
        return amount
    return (amount * (1 + rate / 100)).quantize(Decimal("0.0001"))


class Http:
    """HTTP-Zugang für alle Adapter (httpx, mit https-Pflicht)."""

    catalog = False  # legt Artikel an und pflegt sie

    def __init__(self, conf: ConnConf):
        self.conf = conf
        self._token: str | None = None

    def request(
        self,
        method: str,
        url: str,
        *,
        headers=None,
        params=None,
        json_data=None,
        content=None,
        auth=None,
    ) -> tuple[int, Any]:
        import httpx

        if not url.lower().startswith("https://"):
            raise ShopError("Die Adresse des Shops muss mit https:// beginnen")
        try:
            with httpx.Client(timeout=TIMEOUT, follow_redirects=False) as client:
                resp = client.request(
                    method,
                    url,
                    headers=headers or {},
                    params=params,
                    json=json_data,
                    content=content,
                    auth=auth,
                )
        except httpx.HTTPError as exc:
            raise ShopError(f"Verbindung zum Shop gescheitert: {type(exc).__name__}") from exc
        try:
            data = resp.json() if resp.content else None
        except ValueError:
            data = resp.text
        if resp.status_code >= 400:
            raise ShopError(
                f"Shop antwortet mit Fehler {resp.status_code}: {_detail(data)}", resp.status_code
            )
        return resp.status_code, data

    # Schnittstelle der Adapter
    def test(self) -> dict[str, Any]:  # pragma: no cover - je Adapter
        raise NotImplementedError

    def list_products(self) -> list[ProductData]:  # pragma: no cover
        raise NotImplementedError

    def list_orders(self, since: date | None, changed_after: datetime | None) -> list[OrderData]:
        raise NotImplementedError  # pragma: no cover

    def set_stock(self, external_id: str, quantity: Decimal) -> None:  # pragma: no cover
        raise NotImplementedError

    def set_fulfilled(self, external_id: str) -> None:  # pragma: no cover
        raise NotImplementedError

    def create_product(
        self,
        parent: CatalogItem,
        variants: list[CatalogItem],
        *,
        sales_channel_id: str | None,
        active: bool,
    ) -> tuple[str, dict[str, str]]:
        raise ShopError("Dieser Shop kann noch keine Artikel aus dem ERP anlegen")

    def add_variant(self, parent_id: str, variant: CatalogItem) -> str:
        raise ShopError("Dieser Shop kann noch keine Varianten aus dem ERP anlegen")

    def update_product(self, external_id: str, item: CatalogItem, *, is_variant: bool) -> None:
        raise ShopError("Dieser Shop kann noch keine Artikel aus dem ERP pflegen")

    # Kategorien (nur Adapter mit `catalog`)
    def category_root(self, sales_channel_id: str) -> str:
        raise ShopError("Dieser Shop kann noch keine Kategorien abgleichen")

    def list_categories(self, root_id: str) -> list[CategoryData]:
        raise ShopError("Dieser Shop kann noch keine Kategorien abgleichen")

    def create_category(self, root_id: str, category: CategoryWrite) -> str:
        raise ShopError("Dieser Shop kann noch keine Kategorien anlegen")

    def update_category(self, root_id: str, external_id: str, category: CategoryWrite) -> None:
        raise ShopError("Dieser Shop kann noch keine Kategorien pflegen")

    def delete_category(self, external_id: str) -> None:
        raise ShopError("Dieser Shop kann noch keine Kategorien löschen")

    def set_product_categories(self, external_id: str, add: list[str], remove: list[str]) -> None:
        raise ShopError("Dieser Shop kann noch keine Kategorien zuordnen")


def _detail(data) -> str:
    """Fehlertext des Shops kurz (ohne ganze Antwort)."""
    if isinstance(data, dict):
        errors = data.get("errors")
        if isinstance(errors, list) and errors and isinstance(errors[0], dict):
            first = errors[0]
            return str(first.get("detail") or first.get("title") or first.get("message"))[:300]
        if data.get("message"):
            return str(data["message"])[:300]
    return str(data)[:300]


def client_for(conf: ConnConf) -> Http:
    from .prestashop import PrestaShopClient
    from .shopify import ShopifyClient
    from .shopware import ShopwareClient

    return {"shopware": ShopwareClient, "prestashop": PrestaShopClient, "shopify": ShopifyClient}[
        conf.system
    ](conf)
