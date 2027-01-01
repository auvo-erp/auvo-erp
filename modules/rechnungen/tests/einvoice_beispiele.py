"""Erfundene Beispieldaten für Tests ohne Datenbank (keine echten Firmen, Kunden oder Belege)."""

import uuid
from dataclasses import replace
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from auvo_erp import core_api

from auvo_erp_rechnungen.einvoice.model import Inputs, ItemData, SellerContact
from auvo_erp_rechnungen.public import DeductionInfo, InvoiceInfo, InvoiceLineInfo

D = Decimal

COMPANY = core_api.CompanyInfo(
    name="Muster Textil GmbH",
    street="Hauptstraße 1",
    postal_code="12345",
    city="Musterstadt",
    country="DE",
    email="rechnung@example.com",
    tax_number="12/345/67890",
    vat_id="DE123456789",
    iban="DE02120300000000202051",
    bic="BYLADEM1001",
    bank_holder="Muster Textil GmbH",
    small_business=False,
    small_business_note="Gemäß § 19 UStG wird keine Umsatzsteuer berechnet.",
    phone="+49 123 45678-0",
    register_court="Amtsgericht Musterstadt",
    register_number="HRB 12345",
)

CONTACT = SellerContact(name="Erika Muster", phone="+49 123 45678-10", email="erika@example.com")


def address(country: str = "DE", **kw) -> core_api.AddressInfo:
    return core_api.AddressInfo(
        id=uuid.uuid4(),
        kind=kw.pop("kind", "billing"),
        street=kw.pop("street", "Kundenweg 5"),
        street2=None,
        postal_code=kw.pop("postal_code", "54321"),
        city=kw.pop("city", "Kundenstadt"),
        country=country,
        is_default=True,
    )


def party(**kw) -> core_api.PartyInfo:
    country = kw.pop("country", "DE")
    values = dict(
        id=uuid.uuid4(),
        number="10001",
        kind="company",
        display_name="Beispiel AG",
        company_name="Beispiel AG",
        salutation=None,
        first_name=None,
        last_name=None,
        email="einkauf@example.org",
        phone=None,
        vat_id=None,
        is_customer=True,
        is_supplier=False,
        archived=False,
        custom={},
        addresses=(address(country),),
        invoice_format="zugferd",
    )
    values.update(kw)
    return core_api.PartyInfo(**values)


def line(
    gross: str,
    qty: str = "1",
    rate: str = "19",
    *,
    name: str = "Siebdruck T-Shirt",
    discount: str = "0",
    unit: str = "C62",
    item_id: uuid.UUID | None = None,
    pos: int = 1,
    service: bool = False,
    net: bool = False,
) -> InvoiceLineInfo:
    q, p, d = D(qty), D(gross), D(discount)
    # `net`: Beleg ohne Umsatzsteuer, die Zeilensumme ist netto
    shown = core_api.net_price(p, D(rate)) if net else p
    total = (q * shown * (100 - d) / 100).quantize(D("0.01"), rounding=ROUND_HALF_UP)
    return InvoiceLineInfo(
        position=pos,
        kind="item" if item_id else "free",
        item_id=item_id,
        item_number="A-100" if item_id else None,
        name=name,
        description=None,
        quantity=q,
        unit=unit,
        unit_price_gross=p,
        discount_percent=d,
        tax_rate=D(rate),
        total_gross=total,
        is_service=service,
    )


def invoice(lines, *, kind: str = "invoice", discount: str = "0", small_business=False, **kw):
    """Rechnung mit Summen nach den Regeln des Kerns."""
    totals = core_api.compute_totals(
        lines, D(discount), small_business=small_business, tax_case=kw.get("tax_case")
    )
    deducted = sum((d.gross for d in kw.get("deductions", ())), D(0))
    values = dict(
        id=uuid.uuid4(),
        number="R2026-00042",
        kind=kind,
        status="draft",
        party_id=uuid.uuid4(),
        contact_id=None,
        invoice_date=date(2026, 12, 8),
        service_date=date(2026, 12, 1),
        service_date_end=None,
        due_date=date(2026, 12, 22),
        payment_terms_days=14,
        customer_reference=None,
        subject=None,
        discount_percent=D(discount),
        total_gross=totals.total_gross,
        total_net=totals.total_net,
        total_vat=totals.total_vat,
        deducted_gross=deducted,
        amount_due=totals.total_gross - deducted,
        paid_amount=D(0),
        overdue=False,
        small_business=small_business,
        order_id=None,
        order_number=None,
        cancels_id=None,
        legacy=False,
        finalized_at=None,
        sent_at=None,
        lines=tuple(lines),
    )
    values.update(kw)
    return InvoiceInfo(**values)


def negate(inv: InvoiceInfo, kind: str = "cancellation") -> InvoiceInfo:
    """Storno wie in Rechnungen: Mengen und Abzüge gespiegelt."""
    lines = [replace(ln, quantity=-ln.quantity, total_gross=-ln.total_gross) for ln in inv.lines]
    deductions = tuple(replace(d, gross=-d.gross, net=-d.net, vat=-d.vat) for d in inv.deductions)
    return invoice(
        lines,
        kind=kind,
        discount=str(inv.discount_percent),
        small_business=inv.small_business,
        tax_case=inv.tax_case,
        tax_reason=inv.tax_reason,
        number="R2026-00043",
        deductions=deductions,
        cancels_id=inv.id,
    )


def deduction(gross: str, net: str, vat: str, number: str = "R2026-00010") -> DeductionInfo:
    return DeductionInfo(
        advance_id=uuid.uuid4(),
        advance_number=number,
        advance_date=date(2026, 11, 3),
        gross=D(gross),
        net=D(net),
        vat=D(vat),
    )


def inputs(inv: InvoiceInfo, p: core_api.PartyInfo | None = None, **kw) -> Inputs:
    kw.setdefault("company", COMPANY)
    kw.setdefault("contact", CONTACT)
    return Inputs(invoice=inv, party=p or party(), **kw)


__all__ = ["ItemData", "address", "deduction", "inputs", "invoice", "line", "negate", "party"]
