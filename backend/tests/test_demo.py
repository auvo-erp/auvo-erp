"""Beispieldaten: nur mit eigener Datenbank, ohne Mailversand, und einmal komplett angelegt."""

import asyncio
from datetime import date
from decimal import Decimal
from email.message import EmailMessage

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine, text

from auvo_erp import demo
from auvo_erp.access.registry import ALL
from auvo_erp.auth.mfa import mfa_required, waive_mfa
from auvo_erp.auth.passwords import password_problem
from auvo_erp.config import Settings
from auvo_erp.db import make_engine, make_sessionmaker
from auvo_erp.demo.papers import Booking, iban, pdf, statement
from auvo_erp.demo.run import DemoError, fill
from auvo_erp.mail.service import smtp_send
from auvo_erp.main import create_app
from auvo_erp.testing import CSRF, settings_for


def settings(name: str = "auvo_erp_demo", owner: str | None = None, **kwargs) -> Settings:
    url = "postgresql+psycopg://x@localhost/"
    return Settings(
        _env_file=None,
        AUVO_DATABASE_URL=url + name,
        AUVO_MIGRATION_DATABASE_URL=url + (owner or name),
        **kwargs,
    )


def test_nur_mit_eigener_datenbank():
    assert settings(demo=True).demo
    assert not settings("auvo_erp").demo
    with pytest.raises(ValidationError, match="_demo"):
        settings("auvo_erp", demo=True)
    with pytest.raises(ValidationError, match="_demo"):
        settings(owner="auvo_erp", demo=True)


def test_zwei_faktor_pflicht_entfaellt_nur_mit_beispieldaten():
    assert mfa_required(frozenset({ALL}))
    waive_mfa(True)
    try:
        assert not mfa_required(frozenset({ALL}))
    finally:
        waive_mfa(False)


def test_kein_mailversand():
    with pytest.raises(HTTPException, match="keine Mails"):
        asyncio.run(smtp_send(settings(demo=True), None, EmailMessage(), ["a@example.com"]))


def test_zugang_ist_ein_gueltiges_passwort():
    assert password_problem(demo.PASSWORD, demo.EMAIL) is None


def test_papiere():
    account = iban(1000001)
    digits = account[4:] + "1314" + account[2:4]
    assert len(account) == 22 and int(digits) % 97 == 1
    assert pdf(["Rechnung (1)", "Öl"]).startswith(b"%PDF-1.4")
    line = Booking(date(2027, 1, 4), Decimal("-5.00"), "A & B", account, "Miete")
    text = statement([line], account=account, balance=Decimal("1"), on=line.day).decode()
    assert "A &amp; B" in text and "DBIT" in text and "-5" not in text


@pytest.fixture
def demo_settings(db_url, tenant_id):
    # model_copy prüft den Namen der Datenbank nicht erneut: die Testdatenbank heißt anders
    yield settings_for(db_url).model_copy(update={"demo": True})
    waive_mfa(False)


def run(settings: Settings) -> bool:
    return asyncio.run(_run(settings))


async def _run(settings: Settings) -> bool:
    engine = make_engine(settings.database_url)
    try:
        return await fill(make_sessionmaker(engine), settings)
    finally:
        await engine.dispose()


def test_ohne_betriebsart_oder_mit_fremden_daten_abgelehnt(db_url, tenant_id, demo_settings):
    with pytest.raises(DemoError, match="AUVO_DEMO"):
        run(settings_for(db_url))
    engine = create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})
        conn.execute(
            text(
                "INSERT INTO parties (id, number, kind, company_name, display_name) "
                "VALUES (gen_random_uuid(), '10001', 'company', 'Echt', 'Echt')"
            )
        )
    engine.dispose()
    with pytest.raises(DemoError, match="nicht leer"):
        run(demo_settings)


def test_alles_anlegen(demo_settings):
    """Die ganze Geschichte mit allen installierten Modulen."""
    assert run(demo_settings)
    assert not run(demo_settings)  # zweiter Start ändert nichts
    with TestClient(create_app(demo_settings), headers=CSRF) as client:
        login = client.get("/api/health").json()["demo"]
        assert client.post("/api/auth/login", json=login).json()["status"] == "ok"

        def rows(path: str) -> list[dict]:
            r = client.get(f"/api{path}")
            assert r.status_code == 200, r.text
            return r.json()["items"]

        invoices = [i for i in rows("/rechnungen/invoices?limit=100") if i["number"]]
        assert len(invoices) == 16
        # das Jahr der Nummer ist das Jahr des Belegs
        assert all(i["number"][1:5] == i["invoice_date"][:4] for i in invoices)
        assert len(rows("/bank/lines?status=open&limit=100")) >= 3
        assert len(rows("/eingangsrechnungen/invoices?limit=100")) == 14
        assert {o["status"] for o in rows("/auftraege/orders?limit=100")} == {
            "draft",
            "confirmed",
            "in_progress",
            "done",
        }
