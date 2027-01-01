"""Bank 0.45: PayPal über die REST-API abrufen (nachgebildete API, erfundene Daten)."""

import json
import urllib.parse
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from auvo_erp import core_api
from auvo_erp.modules import AuvoModule, ModuleContext, ModuleManifest
from auvo_erp_angebote import AngeboteModul
from auvo_erp_artikel import ArtikelModul
from auvo_erp_auftraege import AuftraegeModul
from auvo_erp_rechnungen import RechnungenModul
from fastapi import APIRouter, Request
from test_bank import company, open_lines, sql  # noqa: F401
from test_paypal import OWN, csv_bytes, payment, paypal_account, upload_csv

from auvo_erp_bank import BankModul, paypal_api, service

NOW = datetime.now(UTC)

router = APIRouter()


@router.post("/paypal-job")
async def run_job(request: Request, session: core_api.Session) -> dict:
    try:
        result = await service.paypal_job(session, request.app.state.settings)
    except RuntimeError as exc:
        await session.rollback()
        return {"error": str(exc)}
    await session.commit()
    return {"result": result}


class PruefModul(AuvoModule):
    manifest = ModuleManifest(id="pruef", name="Prüfung", version="0.1.0", depends=["bank"])

    def register(self, ctx: ModuleContext) -> None:
        ctx.add_router(router)


@pytest.fixture
def module_candidates():
    return [
        ("artikel", lambda: ArtikelModul),
        ("angebote", lambda: AngeboteModul),
        ("auftraege", lambda: AuftraegeModul),
        ("rechnungen", lambda: RechnungenModul),
        ("bank", lambda: BankModul),
        ("pruef", lambda: PruefModul),
    ]


def tx(
    code: str,
    gross: str,
    *,
    fee: str | None = None,
    event: str = "T0006",
    status: str = "S",
    when: datetime | None = None,
    email: str = "kunde@musterfirma.example",
    name: str = "Musterfirma GmbH",
    currency: str = "EUR",
    invoice: str = "",
    subject: str = "",
    items: tuple[str, ...] = (),
) -> dict:
    info = {
        "transaction_id": code,
        "transaction_event_code": event,
        "transaction_initiation_date": (when or NOW).strftime("%Y-%m-%dT%H:%M:%S+0000"),
        "transaction_amount": {"currency_code": currency, "value": gross},
        "transaction_status": status,
    }
    if fee is not None:
        info["fee_amount"] = {"currency_code": currency, "value": fee}
    if invoice:
        info["invoice_id"] = invoice
    if subject:
        info["transaction_subject"] = subject
    payer = {"email_address": email, "payer_name": {"alternate_full_name": name}} if email else {}
    detail = {"transaction_info": info, "payer_info": payer}
    if items:
        detail["cart_info"] = {"item_details": [{"item_name": i} for i in items]}
    return detail


class FakePaypal:
    """Nachgebildete API: Anmeldung, Umsätze (seitenweise), Kontostand."""

    def __init__(self, details: list[dict], balance: str | None = "250.00"):
        self.details = details
        self.balance = balance
        self.token_status = 200
        self.search_status = 200
        self.page_size = 500
        self.calls: list[str] = []

    def __call__(self, method, url, headers, body=None):
        parsed = urllib.parse.urlparse(url)
        self.calls.append(f"{method} {parsed.path}")
        assert parsed.netloc == "api-m.paypal.com"
        if parsed.path == "/v1/oauth2/token":
            assert headers["Authorization"].startswith("Basic ")
            assert body == b"grant_type=client_credentials"
            if self.token_status != 200:
                return self.token_status, {"error": "invalid_client"}
            return 200, {"access_token": "A21-test", "token_type": "Bearer", "expires_in": 32400}
        assert headers["Authorization"] == "Bearer A21-test"
        query = dict(urllib.parse.parse_qsl(parsed.query))
        if parsed.path == "/v1/reporting/transactions":
            if self.search_status != 200:
                return self.search_status, {"name": "NOT_AUTHORIZED"}
            start = datetime.fromisoformat(query["start_date"].replace("Z", "+00:00"))
            end = datetime.fromisoformat(query["end_date"].replace("Z", "+00:00"))
            assert end - start <= timedelta(days=31)
            hits = [
                d
                for d in self.details
                if start
                <= datetime.strptime(
                    d["transaction_info"]["transaction_initiation_date"], "%Y-%m-%dT%H:%M:%S%z"
                )
                <= end
            ]
            page = int(query["page"])
            size = self.page_size
            pages = max(1, -(-len(hits) // size))
            return 200, {
                "transaction_details": hits[(page - 1) * size : page * size],
                "total_pages": pages,
                "page": page,
            }
        if parsed.path == "/v1/reporting/balances":
            if self.balance is None:
                return 403, {}
            return 200, {
                "balances": [
                    {
                        "currency": "EUR",
                        "primary": True,
                        "total_balance": {"currency_code": "EUR", "value": self.balance},
                    }
                ],
                "as_of_time": NOW.strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
        raise AssertionError(url)


@pytest.fixture
def fake(monkeypatch):
    holder = FakePaypal([])
    monkeypatch.setattr(paypal_api, "_request", holder)
    return holder


def configure(api, **values) -> None:
    data = {
        "paypal_api_enabled": True,
        "paypal_api_email": OWN,
        "paypal_client_id": "client-123",
        "paypal_client_secret": "geheim-456",
    } | values
    r = api.put("/api/modules/bank/settings", json={"values": data})
    assert r.status_code == 200, r.text
    assert "geheim-456" not in r.text


# ---------- ohne Datenbank ----------


def test_antwort_wird_zu_buchungen():
    late = datetime(2026, 11, 30, 23, 30, tzinfo=UTC)  # in Berlin schon der 1.12.
    report = paypal_api.to_report(
        [
            tx("1AB", "119.00", fee="-2.79", invoice="RE-1", subject="Bestellung", when=late),
            tx("1AB", "119.00"),  # doppelt (Überlappung): nur einmal
            tx("2CD", "-500.00", event="T0400", email="", name=""),
            tx("3EF", "-40.00", email=OWN, name="Muster Werbetechnik", items=("Folie",)),
            tx("4GH", "10.00", status="P"),
            tx("5IJ", "-20.00", event="T1500"),  # Einbehalt
            tx("6KL", "12.00", currency="USD"),
            tx("7MN", "15.00", status="D"),
        ],
        OWN,
    )
    assert (report.pending, report.other) == (1, 3)
    pay, fee, withdrawal, own = report.rows
    assert (pay.ref, pay.entry.amount, pay.counterparty_email) == (
        "1AB", Decimal("119.00"), "kunde@musterfirma.example",
    )  # fmt: skip
    assert pay.entry.booking_date.isoformat() == "2026-12-01"
    assert pay.entry.counterparty_name == "Musterfirma GmbH"
    assert pay.entry.remittance == "Bestellung Rechnungsnummer RE-1"
    assert pay.entry.info == "Zahlung (T0006)"
    assert (fee.ref, fee.entry.amount, fee.fee, fee.entry.info) == (
        "1AB:fee", Decimal("-2.79"), True, "PayPal-Gebühr",
    )  # fmt: skip
    assert withdrawal.entry.counterparty_name == "PayPal (eigenes Bankkonto)"
    assert withdrawal.entry.info == "Abbuchung auf Bankkonto (T0400)"
    # eigene Adresse ist keine Gegenseite
    assert (own.counterparty_email, own.entry.counterparty_name) == ("", "")
    assert own.entry.remittance == "Folie"


# ---------- Abruf ----------


def test_nicht_eingerichtet_und_status(api, fake):
    r = api.post("/api/bank/paypal/fetch")
    assert r.status_code == 422 and "nicht eingerichtet" in r.text
    assert api.get("/api/bank/paypal").json()["enabled"] is False
    configure(api)
    status = api.get("/api/bank/paypal").json()
    assert status["enabled"] is True and "Kein PayPal-Konto" in status["problem"]
    pp = paypal_account(api, business_only=True)
    status = api.get("/api/bank/paypal").json()
    assert (status["account_id"], status["automatic"], status["problem"]) == (pp["id"], True, None)
    assert fake.calls == []


def test_abruf_einlesen_und_erneut(api, fake):
    pp = paypal_account(api, business_only=True)
    configure(api)
    fake.details = [tx("1AB", "119.00", fee="-2.79"), tx("2CD", "-500.00", event="T0400")]
    r = api.post("/api/bank/paypal/fetch")
    assert r.status_code == 200, r.text
    result = r.json()
    assert (result["account_id"], result["business"], result["fees"]) == (pp["id"], 2, 1)
    assert Decimal(result["balance"]) == Decimal("250.00")
    assert len(open_lines(api)) == 2
    assert fake.calls[0] == "POST /v1/oauth2/token"

    # zweiter Abruf: ab dem letzten Einlesen mit Überlappung, nichts doppelt
    r = api.post("/api/bank/paypal/fetch")
    assert r.json()["known"] == 3 and r.json()["business"] == 0

    audit = api.get("/api/audit", params={"entity_type": "bank.account", "entity_id": pp["id"]})
    assert any(e["summary"].startswith("PayPal-Abruf") for e in audit.json()["items"])


def test_csv_und_api_ergeben_keine_doppelten(api, fake):
    paypal_account(api, business_only=True)
    upload_csv(api, csv_bytes([payment(code="1AB23456CD7890123")]))
    configure(api)
    fake.details = [tx("1AB23456CD7890123", "119.00", fee="-2.79")]
    result = api.post("/api/bank/paypal/fetch").json()
    assert (result["business"], result["known"]) == (0, 2)


def test_erster_abruf_und_stueckelung(api, fake, db_url):
    pp = paypal_account(api, business_only=True)
    configure(api)
    fake.page_size = 1
    fake.details = [
        tx("OLD", "5.00", when=NOW - timedelta(days=40)),  # vor dem ersten Zeitraum (31 Tage)
        tx("A1", "10.00", when=NOW - timedelta(days=20)),
        tx("A2", "11.00", when=NOW - timedelta(days=2)),
    ]
    assert api.post("/api/bank/paypal/fetch").json()["business"] == 2
    # 31 Tage: zwei Stücke, das zweite (A1, A2) mit zwei Seiten
    assert sum(c.endswith("/transactions") for c in fake.calls) == 3

    # 70 Tage ohne Einlesen: ab dann mit 3 Tagen Überlappung, Stücke zu höchstens 31 Tagen
    sql(
        db_url,
        "UPDATE bank_accounts SET last_import_at = now() - interval '70 days' WHERE id = :id",
        {"id": pp["id"]},
    )
    fake.calls.clear()
    result = api.post("/api/bank/paypal/fetch").json()
    assert (result["business"], result["known"]) == (1, 2)  # OLD neu, A1 und A2 bekannt
    assert sum(c.endswith("/transactions") for c in fake.calls) >= 3


def test_fehler_bei_anmeldung_und_recht(api, fake):
    paypal_account(api, business_only=True)
    configure(api)
    fake.token_status = 401
    r = api.post("/api/bank/paypal/fetch")
    assert r.status_code == 422 and "Client-ID oder Secret" in r.text
    assert "geheim" not in r.text
    fake.token_status = 200
    fake.search_status = 403
    r = api.post("/api/bank/paypal/fetch")
    assert r.status_code == 422 and "Transaction Search" in r.text
    # ohne Recht für den Kontostand geht der Abruf trotzdem
    fake.search_status = 200
    fake.balance = None
    fake.details = [tx("1AB", "119.00")]
    r = api.post("/api/bank/paypal/fetch")
    assert r.status_code == 200 and r.json()["balance"] is None


# ---------- Hintergrundaufgabe ----------


def test_aufgabe_nur_auf_rein_geschaeftlichem_konto(api, fake):
    assert api.post("/api/pruef/paypal-job").json() == {"result": None}  # nicht eingerichtet
    pp = paypal_account(api)
    configure(api)
    fake.details = [tx("1AB", "119.00")]
    r = api.post("/api/pruef/paypal-job").json()
    assert "nicht rein geschäftlich" in r["error"] and fake.calls == []
    # gemischtes Konto: über den Knopf mit Liste der privaten Buchungen
    result = api.post("/api/bank/paypal/fetch").json()
    assert len(result["private"]) == 1

    api.patch(f"/api/bank/accounts/{pp['id']}", json={"business_only": True})
    fake.details.append(tx("2CD", "50.00"))
    assert api.post("/api/pruef/paypal-job").json() == {"result": 1}


def test_einstellungen_brauchen_konto_und_client_id(api):
    r = api.put("/api/modules/bank/settings", json={"values": {"paypal_api_enabled": True}})
    assert r.status_code == 422 and "Client-ID" in r.text


def test_secret_bleibt_verschluesselt(api, db_url):
    configure(api)
    rows = sql(db_url, "SELECT values::text FROM module_settings WHERE module_id = 'bank'")
    assert rows and "geheim-456" not in rows[0][0]
    shown = api.get("/api/modules/bank/settings").text
    assert "geheim-456" not in shown and json.loads(shown)
