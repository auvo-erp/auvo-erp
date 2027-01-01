"""Tests mit dem Plugin des Kerns: echte Testdatenbank, Mandant, angemeldeter Admin. Geladen
werden Buchhaltung, Rechnungen mit seinen Abhängigkeiten und Eingangsrechnungen. Bank ersetzen
die Tests durch eine nachgebildete Schnittstelle (`fake_bank`).

Zusätzlich lädt `api` ein kleines Prüfmodul, das `auvo_erp_buchhaltung.public` über Routen
erreichbar macht (so wie Eingangsrechnungen, Artikel oder Bank es nutzen)."""

import uuid
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
from auvo_erp import core_api
from auvo_erp.modules import AuvoModule, ModuleContext, ModuleManifest
from auvo_erp_angebote import AngeboteModul
from auvo_erp_artikel import ArtikelModul
from auvo_erp_auftraege import AuftraegeModul
from auvo_erp_eingangsrechnungen import EingangsrechnungenModul
from auvo_erp_rechnungen import RechnungenModul
from auvo_erp_rechnungen import public as rechnungen
from fastapi import APIRouter, Request

from auvo_erp_buchhaltung import BuchhaltungModul, public
from auvo_erp_buchhaltung.eur import links

pytest_plugins = ["auvo_erp.testing"]

router = APIRouter(dependencies=[core_api.require("buchhaltung.konten.read")])


@router.get("/search")
async def search(session: core_api.Session, q: str = "", group: str | None = None) -> list[str]:
    return [a.number for a in await public.search_accounts(session, q, group=group)]


@router.get("/check")
async def check(session: core_api.Session, number: str) -> dict:
    info = await public.get_account(session, number)
    return {
        "error": await public.validate_account(session, number),
        "eur_code": info.eur_code if info else None,
        "purchase": await public.default_account(session, "purchase"),
    }


class PruefModul(AuvoModule):
    manifest = ModuleManifest(id="pruef", name="Prüfung", version="0.1.0", depends=["buchhaltung"])

    def register(self, ctx: ModuleContext) -> None:
        ctx.add_router(router)


@router.post("/legacy")
async def legacy(request: Request, session: core_api.Session, party_id: str, day: date, rate: int):
    """Bezahlter Altbeleg wie aus dem Dolibarr-Import: 100 €, ohne Kleinunternehmer-Kennzeichen."""
    line = rechnungen.LegacyLine("Altposition", Decimal(1), Decimal(100), Decimal(rate))
    found = await rechnungen.import_legacy(
        session,
        request.app.state.settings,
        number=f"FA-{day}-{rate}",
        party_id=uuid.UUID(party_id),
        invoice_date=day,
        lines=[line],
        pdf=b"%PDF-1.4 Altbeleg",
        paid_amount=Decimal(100),
        paid_on=TODAY,
    )
    await session.commit()
    return str(found)


@pytest.fixture
def module_candidates():
    return [
        ("artikel", lambda: ArtikelModul),
        ("angebote", lambda: AngeboteModul),
        ("auftraege", lambda: AuftraegeModul),
        ("rechnungen", lambda: RechnungenModul),
        ("eingangsrechnungen", lambda: EingangsrechnungenModul),
        ("buchhaltung", lambda: BuchhaltungModul),
        ("pruef", lambda: PruefModul),
    ]


TODAY = date.today()
COMPANY = {
    "company_name": "Muster Werbetechnik",
    "street": "Musterweg 1",
    "postal_code": "12345",
    "city": "Musterstadt",
    "small_business": False,
    "vat_id": "DE123456789",
    "iban": "DE02120300000000202051",
}


@pytest.fixture
def company(api):
    assert api.put("/api/company", json=COMPANY).status_code == 200


@pytest.fixture
def fake_bank(monkeypatch):
    """Bank ersetzen: Buchungen ohne Beleg (Betrag, Konto, Steuersatz) und offene."""
    state = SimpleNamespace(bookings=[], unsettled=0, day=TODAY, coverage=[])

    async def account_bookings(session, date_from, date_to):
        return [
            SimpleNamespace(
                id=None,
                bank_account_name="Hausbank",
                booking_date=state.day,
                amount=Decimal(amount),
                account=account,
                tax_rate=Decimal(rate) if rate else None,
                counterparty_name="Gegenüber",
                text=None,
            )
            for amount, account, rate in state.bookings
            if date_from <= state.day <= date_to
        ]

    async def unsettled_count(session, date_from, date_to):
        return state.unsettled

    async def statement_coverage(session, year):
        return state.coverage

    api = SimpleNamespace(
        account_bookings=account_bookings,
        unsettled_count=unsettled_count,
        statement_coverage=statement_coverage,
    )

    async def bank(session):
        return api

    monkeypatch.setattr(links, "bank", bank)
    return state
