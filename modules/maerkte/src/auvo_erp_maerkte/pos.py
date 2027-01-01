"""PayPal POS (früher Zettle/iZettle) über die REST-API. Ohne Datenbank.

Anmeldung mit Client-ID und API-Schlüssel eines eigenen Kontos (OAuth2, JWT-Bearer); der
Zugang gilt zwei Stunden und wird nicht gespeichert. Beträge kommen in Cent, Erstattungen mit
negativen Beträgen. Netzwerk nur über `_request` (urllib, im Thread), damit Tests es ersetzen.
"""

import asyncio
import json
import secrets
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation

AUTH = "https://oauth.zettle.com"
PURCHASE = "https://purchase.izettle.com"
FINANCE = "https://finance.izettle.com"
PRODUCTS = "https://products.izettle.com"
TIMEOUT = 30
PAGE_SIZE = 500
MAX_PAGES = 200
CARD_TYPES = ("IZETTLE_CARD", "IZETTLE_CARD_ONLINE")

# Rechte des Schlüssels und eine lesende Anfrage, an der sie sich zeigen
SCOPES = (
    ("READ:PURCHASE", f"{PURCHASE}/purchases/v2?limit=1"),
    ("READ:FINANCE", f"{FINANCE}/v2/accounts/liquid/balance"),
    ("READ:PRODUCT", f"{PRODUCTS}/organizations/self/products/v2/count"),
)


class PosError(Exception):
    """Abruf nicht möglich; Text auf Deutsch, ohne Zugangsdaten."""


@dataclass(frozen=True)
class PosLine:
    name: str
    quantity: Decimal
    amount: Decimal
    comment: str | None = None
    sku: str | None = None
    barcode: str | None = None
    variant_uuid: str | None = None
    tax_rate: Decimal | None = None


@dataclass(frozen=True)
class PosSale:
    external_id: str
    number: int | None
    sold_at: datetime
    amount: Decimal
    cash: Decimal
    card: Decimal
    other: Decimal
    refund: bool
    refunds_id: str | None = None  # erstatteter Verkauf
    lines: list[PosLine] = field(default_factory=list)
    payment_ids: list[str] = field(default_factory=list)


def _request(
    method: str, url: str, headers: dict[str, str], body: bytes | None = None
) -> tuple[int, object]:
    """HTTP-Anfrage (synchron); liefert (Status, JSON). Fehler mit Status werden nicht geworfen."""
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:  # noqa: S310 – feste Adressen
            raw, code = resp.read(), resp.status
    except urllib.error.HTTPError as exc:
        raw, code = exc.read(), exc.code
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise PosError("PayPal POS ist nicht erreichbar (Netzwerk)") from exc
    try:
        return code, json.loads(raw or b"{}")
    except ValueError:
        return code, {}


async def _call(method: str, url: str, headers: dict[str, str], body: bytes | None = None):
    return await asyncio.to_thread(_request, method, url, headers, body)


async def token(client_id: str, key: str) -> str:
    form = {
        "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
        "client_id": client_id,
        "assertion": key,
    }
    status, data = await _call(
        "POST",
        f"{AUTH}/token",
        {"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
        urllib.parse.urlencode(form).encode(),
    )
    if status in (400, 401, 403):
        raise PosError("PayPal POS lehnt die Anmeldung ab: Client-ID oder API-Schlüssel prüfen")
    access = data.get("access_token") if isinstance(data, dict) else None
    if status != 200 or not access:
        raise PosError(f"Anmeldung bei PayPal POS fehlgeschlagen (HTTP {status})")
    return access


async def _get(access: str, url: str, scope: str):
    status, data = await _call(
        "GET", url, {"Authorization": f"Bearer {access}", "Accept": "application/json"}
    )
    if status in (401, 403):
        raise PosError(f"Dem API-Schlüssel fehlt das Recht {scope}")
    if status == 429:
        raise PosError("PayPal POS nimmt gerade keine weiteren Anfragen an, bitte später nochmal")
    if status != 200:
        raise PosError(f"PayPal POS antwortet mit Fehler {status}")
    return data


async def missing_scopes(access: str) -> list[str]:
    """Rechte, die dem Schlüssel fehlen. Schreibrechte zeigen sich erst beim Übertragen."""
    missing = []
    for scope, url in SCOPES:
        status, _ = await _call(
            "GET", url, {"Authorization": f"Bearer {access}", "Accept": "application/json"}
        )
        if status in (401, 403):
            missing.append(scope)
        elif status == 429 or status >= 500:
            raise PosError(f"PayPal POS antwortet mit Fehler {status}, bitte später nochmal")
    return missing


def _stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S")


async def sales(access: str, start: datetime, end: datetime) -> list[PosSale]:
    """Verkäufe und Erstattungen von `start` bis vor `end`, seitenweise."""
    out: dict[str, PosSale] = {}
    last: str | None = None
    for _ in range(MAX_PAGES):
        params = {"startDate": _stamp(start), "endDate": _stamp(end), "limit": PAGE_SIZE}
        if last:
            params["lastPurchaseHash"] = last
        url = f"{PURCHASE}/purchases/v2?{urllib.parse.urlencode(params)}"
        data = await _get(access, url, "READ:PURCHASE")
        rows = data.get("purchases") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            raise PosError("PayPal POS liefert die Verkäufe in einem unbekannten Format")
        for raw in rows:
            sale = parse_sale(raw)
            out[sale.external_id] = sale
        following = data.get("lastPurchaseHash")
        if len(rows) < PAGE_SIZE or not following or following == last:
            return list(out.values())
        last = following
    raise PosError("Zu viele Verkäufe für einen Abruf")


async def fees(access: str, start: datetime, end: datetime) -> dict[str, Decimal]:
    """Gebühren der Kartenzahlungen: Kennung der Zahlung → Betrag, bei Rückgaben negativ."""
    out: dict[str, Decimal] = {}
    for page in range(MAX_PAGES):
        params = {
            "start": _stamp(start),
            "end": _stamp(end),
            "limit": PAGE_SIZE,
            "offset": page * PAGE_SIZE,
        }
        url = f"{FINANCE}/v2/accounts/liquid/transactions?{urllib.parse.urlencode(params)}"
        data = await _get(access, url, "READ:FINANCE")
        rows = data.get("data") if isinstance(data, dict) else data
        if not isinstance(rows, list):
            raise PosError("PayPal POS liefert die Gebühren in einem unbekannten Format")
        try:
            for r in rows:
                if r.get("originatorTransactionType") == "PAYMENT_FEE":
                    key = str(r["originatingTransactionUuid"])
                    out[key] = out.get(key, Decimal("0.00")) - _cent(r["amount"])
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise PosError("PayPal POS liefert die Gebühren in einem unbekannten Format") from exc
        if len(rows) < PAGE_SIZE:
            return out
    raise PosError("Zu viele Buchungen für einen Abruf")


@dataclass(frozen=True)
class PosItem:
    """Produkt für die App mit genau einer Variante; ohne Preis fragt die App nach dem Betrag."""

    product_uuid: str
    variant_uuid: str
    name: str
    price: Decimal | None
    tax_rate: Decimal
    sku: str | None = None
    barcode: str | None = None

    def fingerprint(self) -> str:
        parts = (self.name, self.price, self.tax_rate.normalize(), self.sku, self.barcode)
        return json.dumps([None if p is None else str(p) for p in parts], ensure_ascii=False)

    def variant(self) -> dict:
        out: dict = {"uuid": self.variant_uuid, "vatPercentage": _plain(self.tax_rate)}
        if self.price is not None:
            out["price"] = {"amount": int(self.price * 100), "currencyId": "EUR"}
        if self.sku:
            out["sku"] = self.sku
        if self.barcode:
            out["barcode"] = self.barcode
        return out

    def body(self) -> dict:
        return {
            "uuid": self.product_uuid,
            "name": self.name,
            "vatPercentage": _plain(self.tax_rate),
            "variants": [self.variant()],
        }


# Grenzen der App für ein Produkt
MAX_OPTIONS = 3
MAX_VARIANTS = 99


@dataclass(frozen=True)
class PosVariants:
    """Produkt für die App mit mehreren Varianten, die man dort über Merkmale auswählt."""

    product_uuid: str
    name: str
    # Merkmale mit ihren Ausprägungen, in der Reihenfolge der App
    definitions: tuple[tuple[str, tuple[str, ...]], ...]
    # je Variante (als `PosItem`, `name` ist ihre Bezeichnung) die Ausprägung je Merkmal
    variants: tuple[tuple[PosItem, tuple[str, ...]], ...]

    def fingerprint(self) -> str:
        return json.dumps(self.body(), ensure_ascii=False, sort_keys=True)

    def body(self) -> dict:
        names = [name for name, _ in self.definitions]
        return {
            "uuid": self.product_uuid,
            "name": self.name,
            "vatPercentage": _plain(self.variants[0][0].tax_rate),
            "variantOptionDefinitions": {
                "definitions": [
                    {"name": name, "properties": [{"value": v} for v in values]}
                    for name, values in self.definitions
                ]
            },
            "variants": [
                item.variant()
                | {
                    "name": item.name,
                    "options": [
                        {"name": n, "value": v} for n, v in zip(names, values, strict=True)
                    ],
                }
                for item, values in self.variants
            ],
        }


def new_uuid() -> str:
    """Kennung im geforderten Format UUID 1, ohne die Netzwerkadresse dieses Rechners."""
    return str(uuid.uuid1(node=secrets.randbits(48) | (1 << 40)))


async def push_item(access: str, item: PosItem | PosVariants, *, exists: bool) -> None:
    """Produkt anlegen (`exists` falsch) oder ändern. Lehnt die App das eine ab, weil es das
    Produkt schon oder nicht mehr gibt, folgt das andere."""
    body = item.body()
    base = f"{PRODUCTS}/organizations/self/products"
    create, change = ("POST", base), ("PUT", f"{base}/v2/{item.product_uuid}")
    status = 0
    for method, url in (change, create) if exists else (create, change):
        status, _ = await _call(
            method,
            url,
            {
                "Authorization": f"Bearer {access}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            json.dumps(body).encode(),
        )
        if status in (401, 403):
            raise PosError("Dem API-Schlüssel fehlt das Recht WRITE:PRODUCT")
        if status == 429 or status >= 500:
            break
        if 200 <= status < 300:
            return
    raise PosError(f"PayPal POS nimmt „{item.name}“ nicht an (Fehler {status})")


def _plain(value: Decimal) -> str:
    return f"{value.normalize():f}"


def _cent(value) -> Decimal:
    return (Decimal(int(value or 0)) / 100).quantize(Decimal("0.01"))


def _rate(value) -> Decimal | None:
    return Decimal(str(value)).quantize(Decimal("0.01")) if value is not None else None


def _text(value, length: int) -> str | None:
    return str(value).strip()[:length] or None if value is not None else None


def parse_sale(raw: dict) -> PosSale:
    try:
        return _parse(raw)
    except (KeyError, TypeError, ValueError, InvalidOperation, AttributeError) as exc:
        raise PosError("PayPal POS liefert einen Verkauf in einem unbekannten Format") from exc


def _parse(raw: dict) -> PosSale:
    number = raw.get("globalPurchaseNumber") or raw.get("purchaseNumber")
    if raw.get("currency", "EUR") != "EUR":
        raise PosError(f"Verkauf {number} ist nicht in Euro, das wird nicht unterstützt")
    amount = _cent(raw["amount"])
    paid = {"cash": Decimal(0), "card": Decimal(0), "other": Decimal(0)}
    for p in raw.get("payments") or []:
        kind = p.get("type")
        key = "cash" if kind == "IZETTLE_CASH" else "card" if kind in CARD_TYPES else "other"
        paid[key] += _cent(p.get("amount"))
    paid["other"] += amount - sum(paid.values())  # ohne Angabe der Zahlung
    rows = []
    for p in raw.get("products") or []:
        quantity = Decimal(str(p.get("quantity") or "1"))
        value = (quantity * _cent(p.get("unitPrice"))).quantize(Decimal("0.01"))
        discount = abs(_cent(p.get("discountValue")))
        value -= discount if quantity > 0 else -discount
        label = _text(p.get("name"), 200) or "Freier Betrag"
        variant = _text(p.get("variantName"), 90)
        rows.append(
            PosLine(
                name=f"{label} ({variant})" if variant else label,
                quantity=quantity,
                amount=value,
                comment=_text(p.get("comment"), 500),
                sku=_text(p.get("sku"), 100),
                barcode=_text(p.get("barcode"), 100),
                variant_uuid=_text(p.get("variantUuid"), 64),
                tax_rate=_rate(p.get("vatPercentage")),
            )
        )
    if not rows:
        rows = [PosLine("Freier Betrag", Decimal(-1 if amount < 0 else 1), amount)]
    sold_at = datetime.fromisoformat(raw["timestamp"])
    return PosSale(
        external_id=str(raw["purchaseUUID1"]),
        number=int(number) if number is not None else None,
        sold_at=sold_at if sold_at.tzinfo else sold_at.replace(tzinfo=UTC),
        amount=amount,
        refund=bool(raw.get("refund")) or amount < 0,
        refunds_id=_text(raw.get("refundsPurchaseUUID1"), 64),
        lines=_spread(rows, amount),
        payment_ids=[str(p["uuid"]) for p in raw.get("payments") or [] if p.get("uuid")],
        **paid,
    )


def _spread(rows: list[PosLine], total: Decimal) -> list[PosLine]:
    """Rabatt oder Aufschlag auf den ganzen Verkauf nach Wert auf die Zeilen verteilen; danach
    ergeben sie auf den Cent den Betrag des Verkaufs."""
    base = sum((r.amount for r in rows), Decimal(0))
    rest = total - base
    if not rest:
        return rows
    out = []
    for i, r in enumerate(rows):
        if i == len(rows) - 1:
            part = rest
        else:
            part = (rest * r.amount / base).quantize(Decimal("0.01")) if base else Decimal(0)
            base, rest = base - r.amount, rest - part
        out.append(PosLine(**{**r.__dict__, "amount": r.amount + part}))
    return out
