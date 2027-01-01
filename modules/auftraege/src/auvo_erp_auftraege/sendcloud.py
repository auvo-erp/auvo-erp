"""Sendcloud über die REST-API v3 (seit 0.90). Ohne Datenbank.

Anmeldung mit öffentlichem und geheimem Schlüssel (Basic). Netzwerk nur über `_request` (urllib,
im Thread), damit Tests es ersetzen. Preise sind bei Sendcloud ohne Umsatzsteuer.

Ein Kauf trägt immer eine eigene Kennung (`external_reference_id`). Mit derselben Kennung kauft
Sendcloud kein zweites Label, sondern liefert das vorhandene.
"""

import asyncio
import base64
import binascii
import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from decimal import ROUND_DOWN, Decimal, InvalidOperation

API = "https://panel.sendcloud.sc/api/v3"
TIMEOUT = 60
TEST_CODE = "sendcloud:letter"  # „Unstamped letter“: Testlabel ohne Kosten
NEEDS = ("to_email", "to_telephone", "length", "width", "height")


class SendcloudError(Exception):
    """Abgelehnt; Text auf Deutsch, ohne Zugangsdaten."""


class Uncertain(SendcloudError):
    """Keine brauchbare Antwort: Offen, ob Sendcloud den Auftrag ausgeführt hat."""


@dataclass(frozen=True)
class Access:
    public_key: str
    secret: str


@dataclass(frozen=True)
class Option:
    code: str
    name: str
    carrier: str
    carrier_code: str
    contract_id: int | None
    contract_name: str | None
    max_weight: Decimal | None
    dimensions: str | None
    insurance: Decimal | None
    needs: tuple[str, ...]
    price: Decimal | None  # netto in Euro; None ohne hinterlegten Preis
    surcharges: Decimal  # geschätzte Zuschläge, die Sendcloud später berechnen kann


@dataclass(frozen=True)
class Parcel:
    """Sendung bei Sendcloud mit einem Paket."""

    external_id: str
    parcel_id: int | None
    state: str  # bought | cancelling | cancelled | failed
    message: str | None
    tracking_number: str | None
    tracking_url: str | None
    label: bytes | None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):  # Zugangsdaten nie an eine andere Adresse
        return None


def _request(
    method: str, url: str, headers: dict[str, str], body: bytes | None = None
) -> tuple[int, bytes]:
    """HTTP-Anfrage (synchron); liefert (Status, Inhalt). Fehler mit Status nicht als Ausnahme."""
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=TIMEOUT) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()
    except (OSError, ValueError) as exc:  # auch URLError, Zeitüberschreitung, Abbruch
        raise Uncertain("Sendcloud ist nicht erreichbar oder antwortet nicht") from exc


async def _call(access: Access, method: str, path: str, data: dict | None = None):
    token = base64.b64encode(f"{access.public_key}:{access.secret}".encode()).decode()
    headers = {"Authorization": f"Basic {token}", "Accept": "application/json"}
    headers["User-Agent"] = "AuVo-ERP"
    body = None
    if data is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(data).encode()
    code, raw = await asyncio.to_thread(_request, method, API + path, headers, body)
    if code in (401, 403):
        raise SendcloudError("Sendcloud nimmt die Schlüssel nicht an oder sperrt diesen Zugriff")
    if code == 429:
        raise SendcloudError("Zu viele Anfragen an Sendcloud, bitte kurz warten")
    if code >= 500 or code == 408 or 300 <= code < 400:
        raise Uncertain(f"Sendcloud meldet eine Störung (Fehler {code})")
    try:
        answer = json.loads(raw or b"{}")
    except ValueError as exc:
        raise Uncertain("Sendcloud hat unverständlich geantwortet") from exc
    if not isinstance(answer, dict):
        answer = {"errors": answer}
    if code >= 400 and not (code == 409 and answer.get("data")):
        raise SendcloudError(_message(answer) or f"Sendcloud lehnt ab (Fehler {code})")
    return answer


FIELDS = {
    "name": "Name",
    "company_name": "Firma",
    "address_line_1": "Straße",
    "address_line_2": "Adresszusatz",
    "house_number": "Hausnummer",
    "postal_code": "PLZ",
    "city": "Ort",
    "email": "E-Mail",
    "phone_number": "Telefon",
    "weight": "Gewicht",
    "dimensions": "Maße",
}


def _message(answer: dict) -> str | None:
    errors = answer.get("errors")
    parts = []
    for e in errors if isinstance(errors, list) else []:
        if not isinstance(e, dict):
            continue
        detail = str(e.get("detail") or e.get("title") or e.get("code") or "").strip()
        path = str((e.get("source") or {}).get("pointer") or "").strip("/").split("/")
        field = next((FIELDS[p] for p in reversed(path) if p in FIELDS), None)
        side = "Absender" if path[0] == "from_address" else None
        where = " ".join(x for x in (side, field) if x)
        if detail:
            parts.append(f"{where}: {detail}" if where else detail)
    return f"Sendcloud meldet: {'; '.join(parts)}"[:500] if parts else None


# ---------- Versandarten und Preise ----------


def _decimal(value) -> Decimal | None:
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def _euro(price: dict | None) -> Decimal | None:
    if not price or price.get("currency") != "EUR":
        return None
    value = _decimal(price.get("value"))
    return value.quantize(Decimal("0.01")) if value is not None else None


def _kg(weight: dict | None) -> Decimal | None:
    value = _decimal((weight or {}).get("value"))
    if value is None:
        return None
    unit = str(weight.get("unit") or "kg").lower()
    if unit in ("g", "gram", "grams"):
        value /= 1000
    elif unit not in ("kg", "kilogram", "kilograms"):
        return None
    # Grenzen kommen als „unter 2,001 kg“
    return value.quantize(Decimal("0.01"), ROUND_DOWN)


def _size(d: dict | None) -> str | None:
    sides = [_decimal((d or {}).get(k)) for k in ("length", "width", "height")]
    if not all(sides):
        return None
    text = " × ".join(f"{s.normalize():f}".replace(".", ",") for s in sides)
    return f"{text} {d.get('unit') or 'cm'}"


def _option(o: dict) -> Option:
    contract = o.get("contract") or {}
    quote = (o.get("quotes") or [{}])[0] or {}
    price = quote.get("price") or {}
    extra = [
        _euro(s.get("converted_price")) or _euro(s.get("price")) or Decimal(0)
        for s in quote.get("estimated_surcharges") or []
    ]
    carrier = o.get("carrier") or {}
    return Option(
        code=str(o["code"]),
        name=str(o.get("name") or o["code"]),
        carrier=str(carrier.get("name") or carrier.get("code") or ""),
        carrier_code=str(carrier.get("code") or ""),
        contract_id=contract.get("id"),
        contract_name=contract.get("name") or None,
        max_weight=_kg((o.get("weight") or {}).get("max")),
        dimensions=_size(o.get("max_dimensions")),
        insurance=_decimal((o.get("functionalities") or {}).get("insurance")),
        needs=tuple(f for f in (o.get("requirements") or {}).get("fields") or [] if f in NEEDS),
        price=_euro(price.get("converted_price")) or _euro(price.get("total")),
        surcharges=sum(extra, Decimal(0)),
    )


async def options(access: Access, sender: dict) -> list[Option]:
    """Im Konto freigeschaltete Versandarten innerhalb Deutschlands, ohne Retouren und ohne
    Lieferung an eine Abholstelle."""
    data = {"from_address": sender, "to_address": {"country_code": "DE"}}
    answer = await _call(access, "POST", "/shipping-options", data)
    return [
        _option(o)
        for o in answer.get("data") or []
        if not (o.get("requirements") or {}).get("is_service_point_required")
        and not (o.get("functionalities") or {}).get("returns")
    ]


async def quote(
    access: Access, sender: dict, to: dict, parcel: dict, code: str, contract_id: int | None
) -> Option:
    """Versandart mit aktuellem Preis für dieses Paket."""
    keys = ("country_code", "postal_code", "city")
    data = {
        "from_address": {k: sender[k] for k in keys},
        "to_address": {k: to[k] for k in keys},
        "parcels": [parcel],
        "shipping_option_code": code,
        "calculate_quotes": True,
    }
    if contract_id is not None:
        data["contract_id"] = contract_id
    answer = await _call(access, "POST", "/shipping-options", data)
    found = next((o for o in answer.get("data") or [] if o.get("code") == code), None)
    if found is None:
        raise SendcloudError(
            "Sendcloud bietet diese Versandart für das Paket nicht an. Gewicht und Maße prüfen, "
            "sonst die Versandart im Sendcloud-Konto."
        )
    return _option(found)


# ---------- Kauf, Nachsehen, Storno ----------


def _parcel(data: dict) -> Parcel:
    p = (data.get("parcels") or [{}])[0] or {}
    status = p.get("status") or {}
    code = str(status.get("code") or "").upper().replace(" ", "_")
    label = None
    if p.get("label_file"):
        try:
            label = base64.b64decode(p["label_file"])
        except (binascii.Error, ValueError):
            label = None
    number = p.get("tracking_number") or None
    state = "bought"
    if "ANNOUNCEMENT" in code and "FAILED" in code:
        state = "failed"
    elif data.get("errors") and not label and not number:
        state = "failed"
    elif code in ("CANCELLED", "CANCELED"):
        state = "cancelled"
    elif "CANCEL" in code and "FAILED" not in code and "REJECTED" not in code:
        state = "cancelling"
    url = str(p.get("tracking_url") or "")
    return Parcel(
        external_id=str(data.get("id") or ""),
        parcel_id=p.get("id"),
        state=state,
        message=_message(data),
        tracking_number=str(number)[:60] if number else None,
        tracking_url=url if url.startswith("https://") and len(url) <= 1000 else None,
        label=label if label and label[:5] == b"%PDF-" else None,
    )


async def buy(
    access: Access,
    *,
    reference: str,
    sender: dict,
    to: dict,
    parcel: dict,
    code: str,
    contract_id: int | None,
    order_number: str,
) -> Parcel:
    """Label kaufen. `Uncertain`: unklar, ob gekauft wurde, dann mit `find` nachsehen."""
    ship_with: dict = {"shipping_option_code": code}
    if contract_id is not None:
        ship_with["contract_id"] = contract_id
    data = {
        "from_address": sender,
        "to_address": to,
        "ship_with": {"type": "shipping_option_code", "properties": ship_with},
        "parcels": [parcel],
        "order_number": order_number,
        "external_reference_id": reference,
        "label_details": {"mime_type": "application/pdf", "dpi": 72},
    }
    answer = await _call(access, "POST", "/shipments/announce", data)
    if not isinstance(answer.get("data"), dict) or not answer["data"].get("id"):
        raise Uncertain("Sendcloud hat unverständlich geantwortet")
    return _parcel(answer["data"])


async def find(access: Access, reference: str) -> Parcel | None:
    """Sendung zu einer eigenen Kennung, None wenn es dort keine gibt."""
    path = "/shipments?" + urllib.parse.urlencode({"external_reference_id": reference})
    answer = await _call(access, "GET", path)
    if not isinstance(answer.get("data"), list):
        raise Uncertain("Sendcloud hat unverständlich geantwortet")
    for row in answer["data"]:
        if row.get("external_reference_id") == reference:
            return _parcel(row)
    return None


async def label(access: Access, parcel_id: int) -> bytes | None:
    """Label als PDF nachladen; None, wenn es (noch) keines gibt."""
    token = base64.b64encode(f"{access.public_key}:{access.secret}".encode()).decode()
    headers = {"Authorization": f"Basic {token}", "Accept": "application/pdf"}
    headers["User-Agent"] = "AuVo-ERP"
    url = f"{API}/parcels/{int(parcel_id)}/documents/label"
    try:
        code, raw = await asyncio.to_thread(_request, "GET", url, headers, None)
    except Uncertain:
        return None
    return raw if code == 200 and raw[:5] == b"%PDF-" else None


async def cancel(access: Access, external_id: str) -> bool:
    """Storno anfragen. True = storniert, False = Anfrage angenommen, Ergebnis kommt später."""
    path = f"/shipments/{urllib.parse.quote(external_id, safe='')}/cancel"
    answer = await _call(access, "POST", path, {})
    return str((answer.get("data") or {}).get("status")) in ("cancelled", "canceled")
