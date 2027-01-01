"""Rechnungen 0.3: Rechnungskorrektur mit Verrechnung, Altbelege mit Korrekturen und Zahlungen."""

import asyncio
import uuid
from datetime import date
from decimal import Decimal

from test_rechnungen import (  # noqa: F401 – company: Firmendaten für jeden Test
    TODAY,
    company,
    draft,
    finalized,
    number,
    party,
)

from auvo_erp_rechnungen import public, service
from auvo_erp_rechnungen.models import Invoice

BASE = "/api/rechnungen/invoices"
LINES = [
    {"kind": "free", "name": "Folierung", "quantity": 2, "unit_price_gross": 119},
    {"kind": "free", "name": "Montage", "unit_price_gross": 59.50},
]


def run(db_url, tenant_id, fn):
    from auvo_erp.db import make_engine, make_sessionmaker
    from auvo_erp.tenants import set_tenant_now

    async def go():
        engine = make_engine(db_url)
        try:
            async with make_sessionmaker(engine)() as session:
                await set_tenant_now(session, tenant_id)
                result = await fn(session)
                await session.commit()
                return result
        finally:
            await engine.dispose()

    return asyncio.run(go())


def test_korrektur_verrechnet_und_erstattet(api):
    p = party(api)
    inv = finalized(api, p, lines=LINES)  # 297,50 €
    url = f"{BASE}/{inv['id']}"
    assert api.post(f"{BASE}/{draft(api, p)['id']}/credit-note").status_code == 409

    r = api.post(f"{url}/credit-note")
    assert r.status_code == 201, r.text
    cn = r.json()
    assert cn["kind"] == "credit_note" and cn["status"] == "draft"
    assert cn["cancels_id"] == inv["id"] and cn["total_gross"] == "-297.50"

    # nur die Montage gutschreiben
    lines = [{"kind": "free", "name": "Montage", "quantity": -1, "unit_price_gross": 59.50}]
    r = api.patch(f"{BASE}/{cn['id']}", json={"lines": lines})
    assert r.status_code == 200, r.text
    preview = api.get(f"{BASE}/{cn['id']}/preview")
    assert preview.status_code == 200

    r = api.post(f"{BASE}/{cn['id']}/finalize")
    assert r.status_code == 200, r.text
    cn = r.json()
    assert cn["number"] == number(2) and cn["total_gross"] == "-59.50"
    assert cn["status"] == "paid" and cn["payments"][0]["method"] == "offset"
    original = api.get(url).json()
    assert original["paid_amount"] == "59.50" and original["status"] == "partial"
    assert [c["number"] for c in original["credit_notes"]] == [number(2)]

    # Kunde zahlt den Rest, dann zweite Korrektur: wird erstattet, nicht verrechnet
    api.post(f"{url}/payments", json={"paid_on": str(TODAY), "amount": "238.00"})
    cn2 = api.post(f"{url}/credit-note").json()
    lines = [{"kind": "free", "name": "Folierung", "quantity": -1, "unit_price_gross": 119}]
    api.patch(f"{BASE}/{cn2['id']}", json={"lines": lines})
    cn2 = api.post(f"{BASE}/{cn2['id']}/finalize").json()
    assert cn2["status"] == "open" and cn2["amount_due"] == "-119.00" and cn2["payments"] == []

    # mehr korrigieren als übrig ist: abgelehnt
    cn3 = api.post(f"{url}/credit-note").json()
    r = api.post(f"{BASE}/{cn3['id']}/finalize")
    assert r.status_code == 422 and "noch nicht korrigierte" in r.json()["detail"]
    api.delete(f"{BASE}/{cn3['id']}")

    # Verrechnung entfernen löscht beide Buchungen; dann ist die Korrektur stornierbar
    pay = api.get(f"{BASE}/{cn['id']}").json()["payments"][0]["id"]
    cn = api.delete(f"{BASE}/{cn['id']}/payments/{pay}").json()
    assert cn["payments"] == [] and cn["status"] == "open"
    original = api.get(url).json()
    assert original["paid_amount"] == "238.00" and original["status"] == "partial"
    r = api.post(f"{BASE}/{cn['id']}/cancel")
    assert r.status_code == 201 and r.json()["total_gross"] == "59.50"

    # Liste nach Art, Verrechnung nicht von Hand
    listed = api.get(BASE, params={"kind": "credit_note"}).json()
    assert {x["number"] for x in listed["items"]} == {number(2), number(3)}
    r = api.post(f"{url}/payments", json={"paid_on": str(TODAY), "amount": 1, "method": "offset"})
    assert r.status_code == 422


def test_freie_korrektur_und_belegtext(api):
    p = party(api)
    r = api.post(
        BASE,
        json={
            "party_id": p["id"],
            "kind": "credit_note",
            "lines": [{"kind": "free", "name": "Kulanz", "quantity": -1, "unit_price_gross": 50}],
        },
    )
    assert r.status_code == 201, r.text
    cn = api.post(f"{BASE}/{r.json()['id']}/finalize").json()
    assert cn["status"] == "open" and cn["amount_due"] == "-50.00"
    positive = draft(api, p, kind="credit_note")
    r = api.post(f"{BASE}/{positive['id']}/finalize")
    assert r.status_code == 422 and "negativen" in r.json()["detail"]

    inv = Invoice(kind="credit_note", amount_due=Decimal("-50"), payment_terms_days=0)
    orig = Invoice(
        number="R1",
        invoice_date=date(2026, 1, 5),
        status="open",
        amount_due=Decimal("30"),
        paid_amount=Decimal(0),
    )
    text = service.payment_text(inv, "R2", orig, consumer=True)
    assert "Rechnung R1 vom 05.01.2026" in text
    assert "30,00 € verrechnen" in text and "20,00 € erstatten" in text
    assert "§ 286" not in text
    assert service.TITLES["credit_note"] == "Rechnungskorrektur"


def test_altbelege_mit_korrektur_zahlungen_und_verrechnung(api, db_url, tenant_id):
    p = party(api)
    pid = uuid.UUID(p["id"])

    async def go(session):
        from auvo_erp.testing import settings_for

        settings = settings_for(db_url)
        inv_id = await public.import_legacy(
            session,
            settings,
            number="FA2501-0001",
            party_id=pid,
            invoice_date=date(2025, 1, 10),
            lines=[public.LegacyLine("Folie", Decimal(1), Decimal(200), Decimal(19))],
            pdf=b"%PDF alt",
            dolibarr_id=1,
            payments=[
                public.LegacyPayment(date(2025, 1, 20), Decimal(100), "transfer"),
                public.LegacyPayment(date(2025, 2, 1), Decimal(50), "cash"),
            ],
        )
        cn_id = await public.import_legacy(
            session,
            settings,
            number="AV2501-0001",
            party_id=pid,
            invoice_date=date(2025, 2, 5),
            kind="credit_note",
            lines=[public.LegacyLine("Folie", Decimal(-1), Decimal(50), Decimal(19))],
            pdf=b"%PDF korrektur",
            dolibarr_id=2,
            corrects_id=inv_id,
        )
        booked = await public.import_offset(
            session,
            credit_id=cn_id,
            invoice_id=inv_id,
            amount=Decimal(50),
            paid_on=date(2025, 2, 5),
        )
        again = await public.import_offset(
            session,
            credit_id=cn_id,
            invoice_id=inv_id,
            amount=Decimal(50),
            paid_on=date(2025, 2, 5),
        )
        return inv_id, cn_id, booked, again, await public.dolibarr_invoice_ids(session)

    inv_id, cn_id, booked, again, ids = run(db_url, tenant_id, go)
    assert booked and not again and ids == {1: inv_id, 2: cn_id}
    inv = api.get(f"{BASE}/{inv_id}").json()
    assert inv["status"] == "paid" and inv["paid_amount"] == "200.00"
    assert [x["method"] for x in inv["payments"]] == ["transfer", "cash", "offset"]
    cn = api.get(f"{BASE}/{cn_id}").json()
    assert cn["kind"] == "credit_note" and cn["status"] == "paid" and cn["legacy"]
    assert cn["cancels_number"] == "FA2501-0001"
