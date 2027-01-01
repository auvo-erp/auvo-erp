"""PayPal-Umsätze über die REST-API abrufen (Transaction Search, seit 0.45). Ohne Datenbank.

Anmeldung mit Client-ID und Secret einer eigenen App (OAuth2, client_credentials); die App
braucht das Recht „Transaction Search“ (für den Kontostand zusätzlich „List Balances“). Die
API liefert höchstens 31 Tage je Abfrage und neue Zahlungen bis zu drei Stunden später; der
Abruf fragt deshalb in Stücken und mit Überlappung ab. Die Prüfsumme kommt wie bei der CSV aus
dem Transaktionscode (Gebühr: „<Code>:fee“), schon per CSV eingelesene Buchungen werden also
wiedererkannt.

Netzwerk nur über `_request` (urllib, im Thread), damit Tests es ersetzen können.
"""

import asyncio
import base64
import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from .camt import Entry
from .paypal import Report, Row

LIVE = "https://api-m.paypal.com"
TIMEOUT = 30
CHUNK = timedelta(days=30)  # API: höchstens 31 Tage je Abfrage
PAGE_SIZE = 500
BERLIN = ZoneInfo("Europe/Berlin")

# Ereigniscodes (T + Gruppe + Art); Einbehalte und Reserven ändern das Guthaben nicht endgültig
HOLD_GROUPS = ("T15", "T21", "T98")
BANK_GROUPS = ("T03", "T04")  # Einzahlung vom bzw. Abbuchung auf das eigene Bankkonto
LABELS = {
    "T00": "Zahlung",
    "T01": "Gebühr",
    "T02": "Währungsumrechnung",
    "T03": "Einzahlung vom Bankkonto",
    "T04": "Abbuchung auf Bankkonto",
    "T11": "Rückzahlung",
    "T12": "Rückbuchung",
}


class PaypalApiError(Exception):
    """Abruf nicht möglich; Text auf Deutsch, ohne Zugangsdaten."""


def _request(
    method: str, url: str, headers: dict[str, str], body: bytes | None = None
) -> tuple[int, dict]:
    """HTTP-Anfrage (synchron); liefert (Status, JSON). Fehler mit Status werden nicht geworfen."""
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:  # noqa: S310 – feste Adresse
            return resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as exc:
        try:
            data = json.loads(exc.read() or b"{}")
        except ValueError:
            data = {}
        return exc.code, data
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise PaypalApiError("PayPal ist nicht erreichbar (Netzwerk)") from exc


async def _call(method: str, url: str, headers: dict[str, str], body: bytes | None = None):
    return await asyncio.to_thread(_request, method, url, headers, body)


async def token(client_id: str, secret: str, base: str = LIVE) -> str:
    basic = base64.b64encode(f"{client_id}:{secret}".encode()).decode()
    status, data = await _call(
        "POST",
        f"{base}/v1/oauth2/token",
        {
            "Authorization": f"Basic {basic}",
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
        },
        b"grant_type=client_credentials",
    )
    if status == 401 or status == 400:
        raise PaypalApiError("PayPal lehnt die Anmeldung ab: Client-ID oder Secret prüfen")
    if status != 200 or not data.get("access_token"):
        raise PaypalApiError(f"Anmeldung bei PayPal fehlgeschlagen (HTTP {status})")
    return data["access_token"]


def _stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


async def transactions(access: str, start: datetime, end: datetime, base: str = LIVE) -> list:
    """Alle Umsätze von `start` bis `end`, in Stücken zu 30 Tagen und seitenweise."""
    headers = {"Authorization": f"Bearer {access}", "Accept": "application/json"}
    out: list[dict] = []
    begin = start
    while begin < end:
        stop = min(begin + CHUNK, end)
        page = 1
        while True:
            query = urllib.parse.urlencode(
                {
                    "start_date": _stamp(begin),
                    "end_date": _stamp(stop),
                    "fields": "transaction_info,payer_info,cart_info",
                    "page_size": PAGE_SIZE,
                    "page": page,
                }
            )
            status, data = await _call("GET", f"{base}/v1/reporting/transactions?{query}", headers)
            if status == 403:
                raise PaypalApiError(
                    "Der PayPal-App fehlt das Recht „Transaction Search“ (im PayPal-"
                    "Entwicklerbereich unter der App freischalten; kann einige Stunden dauern)"
                )
            if status != 200:
                raise PaypalApiError(f"Abruf der Umsätze fehlgeschlagen (HTTP {status})")
            out.extend(data.get("transaction_details") or [])
            if page >= int(data.get("total_pages") or 1):
                break
            page += 1
        begin = stop
    return out


async def balance(access: str, base: str = LIVE) -> tuple[Decimal, date] | None:
    """Kontostand in EUR; None, wenn die App das Recht „List Balances“ nicht hat."""
    status, data = await _call(
        "GET",
        f"{base}/v1/reporting/balances?currency_code=EUR",
        {"Authorization": f"Bearer {access}", "Accept": "application/json"},
    )
    if status != 200:
        return None
    for item in data.get("balances") or []:
        total = item.get("total_balance") or {}
        if (item.get("currency") or total.get("currency_code")) != "EUR":
            continue
        value = _money(total)
        moment = _moment(data.get("as_of_time") or "")
        if value is not None:
            return value, (moment or datetime.now(UTC)).astimezone(BERLIN).date()
    return None


def _money(value: dict | None) -> Decimal | None:
    if not value or value.get("value") in (None, ""):
        return None
    try:
        return Decimal(str(value["value"])).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None


def _moment(value: str) -> datetime | None:
    """„2026-12-01T09:30:00+0000“ oder „…Z“ → datetime mit Zeitzone."""
    value = value.strip()
    if not value:
        return None
    if value.endswith(("Z", "z")):
        value = value[:-1] + "+00:00"
    elif len(value) > 5 and value[-5] in "+-" and value[-4:].isdigit():
        value = f"{value[:-2]}:{value[-2:]}"
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _name(payer: dict) -> str:
    name = payer.get("payer_name") or {}
    full = name.get("alternate_full_name") or name.get("full_name") or ""
    if not full:
        full = " ".join(p for p in (name.get("given_name"), name.get("surname")) if p)
    return full.strip()


def to_report(details: list[dict], own_email: str = "") -> Report:
    """Antwort der API → dieselben Buchungen wie aus der CSV (Gebühr als eigene Buchung)."""
    own = own_email.strip().lower()
    rows: list[Row] = []
    pending = other = 0
    seen: set[str] = set()
    for detail in details:
        info = detail.get("transaction_info") or {}
        payer = detail.get("payer_info") or {}
        code = (info.get("transaction_id") or "").strip()
        event = (info.get("transaction_event_code") or "").strip().upper()
        status = (info.get("transaction_status") or "").upper()
        if not code or code in seen:  # Überlappung der Stücke
            continue
        seen.add(code)
        if status == "P":
            pending += 1
            continue
        gross_money = info.get("transaction_amount") or {}
        gross = _money(gross_money)
        moment = _moment(info.get("transaction_initiation_date") or "")
        if (
            status not in ("S", "V")
            or event.startswith(HOLD_GROUPS)
            or gross is None
            or moment is None
            or (gross_money.get("currency_code") or "EUR").upper() != "EUR"
        ):
            other += 1
            continue
        on = moment.astimezone(BERLIN).date()
        fee = _money(info.get("fee_amount")) or Decimal("0.00")
        email = (payer.get("email_address") or "").strip().lower()
        name = _name(payer)
        if own and email == own:
            email, name = "", ""
        group = event[:3]
        if not name and not email and group in BANK_GROUPS:
            name = "PayPal (eigenes Bankkonto)"
        items = [
            (i.get("item_name") or "").strip()
            for i in ((detail.get("cart_info") or {}).get("item_details") or [])
        ]
        parts = [info.get("transaction_subject"), info.get("transaction_note"), *items]
        if invoice := (info.get("invoice_id") or "").strip():
            parts.append(f"Rechnungsnummer {invoice}")
        remittance = " ".join(dict.fromkeys(p.strip() for p in parts if p and p.strip()))
        label = LABELS.get(group, "PayPal")
        kind = f"{label} ({event})" if event else label

        if gross != 0:
            rows.append(
                Row(
                    entry=Entry(
                        booking_date=on,
                        value_date=on,
                        amount=gross,
                        currency="EUR",
                        status="BOOK",
                        end_to_end=code,
                        mandate_id="",
                        counterparty_name=name,
                        counterparty_iban="",
                        remittance=remittance,
                        info=kind,
                    ),
                    ref=code,
                    counterparty_email=email,
                )
            )
        if fee != 0:
            rows.append(
                Row(
                    entry=Entry(
                        booking_date=on,
                        value_date=on,
                        amount=fee,
                        currency="EUR",
                        status="BOOK",
                        end_to_end=code,
                        mandate_id="",
                        counterparty_name="PayPal",
                        counterparty_iban="",
                        remittance=f"Gebühr zu {code}" + (f" ({name})" if name else ""),
                        info="PayPal-Gebühr",
                    ),
                    ref=f"{code}:fee",
                    counterparty_email="",
                    fee=True,
                )
            )
        elif gross == 0:
            other += 1
    return Report(rows=rows, closing_balance=None, pending=pending, other=other)


async def fetch(
    client_id: str, secret: str, own_email: str, start: datetime, end: datetime, base: str = LIVE
) -> Report:
    """Anmelden, Umsätze und (wenn erlaubt) Kontostand holen. PaypalApiError mit Text."""
    access = await token(client_id, secret, base)
    report = to_report(await transactions(access, start, end, base), own_email)
    closing = await balance(access, base)
    return Report(
        rows=report.rows, closing_balance=closing, pending=report.pending, other=report.other
    )
