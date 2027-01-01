"""Rechnungen 0.5: Zahlungen aus anderen Modulen (z. B. Kontoauszug) mit Herkunft."""

import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from test_rechnungen import TODAY, company, draft, finalized, party  # noqa: F401
from test_rechnungskorrektur import run

from auvo_erp_rechnungen import public

BASE = "/api/rechnungen/invoices"


def test_offene_rechnungen_und_zahlung_mit_skonto(api, db_url, tenant_id):
    p = party(api)
    first = finalized(api, p, skonto_percent="2", skonto_days=10, payment_terms_days=30)
    second = finalized(api, p)
    draft(api, p)  # Entwürfe sind nicht offen

    async def go(session):
        found = await public.open_invoices(session, party_id=uuid.UUID(p["id"]))
        paid = await public.record_payment(
            session,
            uuid.UUID(first["id"]),
            paid_on=TODAY,
            amount=Decimal("116.62"),
            source="bank",
            source_ref="buchung-1",
            note="Kontoauszug",
            write_off_rest="skonto",
        )
        return found, paid, await public.open_invoices(session)

    found, paid, after = run(db_url, tenant_id, go)
    assert [i.number for i in found] == [first["number"], second["number"]]
    assert (found[0].skonto_amount, found[0].skonto_until) == (
        Decimal("2.38"),
        TODAY + timedelta(days=10),
    )
    assert found[1].skonto_amount is None
    assert [(x.method, x.amount, x.source, x.source_ref) for x in paid] == [
        ("transfer", Decimal("116.62"), "bank", "buchung-1"),
        ("skonto", Decimal("2.38"), "bank", "buchung-1"),
    ]
    assert [i.number for i in after] == [second["number"]]

    inv = api.get(f"{BASE}/{first['id']}").json()
    assert inv["status"] == "paid"
    assert {x["source"] for x in inv["payments"]} == {"bank"}


def test_fehler_bei_entwurf_und_storno(api, db_url, tenant_id):
    p = party(api)
    d = draft(api, p)

    async def go(session):
        await public.record_payment(
            session,
            uuid.UUID(d["id"]),
            paid_on=TODAY,
            amount=Decimal(119),
            source="bank",
            source_ref="x",
        )

    with pytest.raises(public.PaymentError, match="erst nach dem Festschreiben"):
        run(db_url, tenant_id, go)


def test_erfasste_zahlung_finden_zuordnen_und_entfernen(api, db_url, tenant_id):
    p = party(api)
    inv = finalized(api, p)
    url = f"{BASE}/{inv['id']}/payments"
    api.post(url, json={"paid_on": str(TODAY - timedelta(days=2)), "amount": "119.00"})

    async def find(session):
        return await public.find_payments(session, amount=Decimal("119.00"), around=TODAY)

    [hit] = run(db_url, tenant_id, find)
    assert (hit.invoice_number, hit.party_id, hit.source) == (
        inv["number"],
        uuid.UUID(p["id"]),
        None,
    )

    # anderes Datum außerhalb der Spanne, anderer Betrag: nichts
    async def miss(session):
        return (
            await public.find_payments(session, amount=Decimal("119.00"), around=TODAY, days=1),
            await public.find_payments(session, amount=Decimal("118.99"), around=TODAY),
        )

    assert run(db_url, tenant_id, miss) == ([], [])

    async def link(session):
        return await public.set_payment_source(session, hit.id, "bank", "buchung-2")

    assert run(db_url, tenant_id, link).source_ref == "buchung-2"
    # zugeordnet: nicht mehr frei, und keiner anderen Buchung zuordenbar
    assert run(db_url, tenant_id, find) == []

    async def other(session):
        await public.set_payment_source(session, hit.id, "bank", "buchung-3")

    with pytest.raises(public.PaymentError, match="schon einer anderen Buchung"):
        run(db_url, tenant_id, other)

    async def unlink_and_delete(session):
        await public.set_payment_source(session, hit.id, None, None)
        still = await public.payments_by_ids(session, [hit.id])
        deleted = await public.delete_payment(session, hit.id)
        return still, deleted, await public.payments_by_ids(session, [hit.id])

    still, deleted, gone = run(db_url, tenant_id, unlink_and_delete)
    assert [x.source for x in still] == [None] and deleted and gone == []
    assert api.get(f"{BASE}/{inv['id']}").json()["status"] == "open"


def test_zahlungen_mit_geldfluss_fuer_die_euer(api, db_url, tenant_id):
    """0.9: cash_payments liefert echte Zahlungen im Zeitraum, geteilt in Netto und Steuer."""
    p = party(api)
    first = finalized(api, p, skonto_percent="2", skonto_days=10, payment_terms_days=30)
    second = finalized(api, p)
    url = f"{BASE}/{second['id']}/payments"
    r = api.post(url, json={"paid_on": str(TODAY), "amount": "50.00", "method": "cash"})
    assert r.status_code in (200, 201), r.text
    # außerhalb des Zeitraums
    r = api.post(url, json={"paid_on": str(TODAY - timedelta(days=40)), "amount": "10.00"})
    assert r.status_code in (200, 201), r.text

    async def go(session):
        await public.record_payment(
            session,
            uuid.UUID(first["id"]),
            paid_on=TODAY,
            amount=Decimal("116.62"),
            source="bank",
            source_ref="buchung-1",
            write_off_rest="skonto",
        )
        return await public.cash_payments(session, TODAY - timedelta(days=5), TODAY)

    found = run(db_url, tenant_id, go)
    # das Skonto bewegt kein Geld und fehlt
    assert sorted((x.amount, x.net, x.vat, x.method) for x in found) == [
        (Decimal("50.00"), Decimal("42.02"), Decimal("7.98"), "cash"),
        (Decimal("116.62"), Decimal("98.00"), Decimal("18.62"), "transfer"),
    ]
    assert {x.invoice_number for x in found} == {first["number"], second["number"]}
    assert all(not x.small_business and x.invoice_kind == "invoice" for x in found)
