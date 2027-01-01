"""REST-API der E-Rechnung: /api/rechnungen/einvoice/… (Prüfdienst, Beispielrechnung)."""

import base64
import uuid
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Literal
from zoneinfo import ZoneInfo

from auvo_erp import core_api
from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel

from ..public import InvoiceInfo, InvoiceLineInfo
from ..settings import RechnungenEinstellungen
from . import model, service, validate

READ = [core_api.require("rechnungen.erechnung.read")]

router = APIRouter(prefix="/einvoice", tags=["E-Rechnung"])


class StatusOut(BaseModel):
    validator: str | None  # Name und Version, None = nicht erreichbar
    strict: bool
    default_format: str  # zugferd | xrechnung | pdf (Einstellung der Rechnungen)
    formats: dict[str, str]


class SampleIn(BaseModel):
    format: Literal["zugferd", "xrechnung"]


class SampleOut(BaseModel):
    errors: list[str]
    warnings: list[str]
    summary: str
    xml_base64: str | None
    filename: str


@router.get("/status", dependencies=READ)
async def get_status(request: Request, session: core_api.Session) -> StatusOut:
    conf = await core_api.module_settings(
        session, request.app.state.settings, RechnungenEinstellungen
    )
    return StatusOut(
        validator=await validate.kosit_health(),
        strict=conf.einvoice_strict,
        default_format=conf.einvoice_default,
        formats=model.FORMAT_LABELS,
    )


def _sample(company: core_api.CompanyInfo, fmt: str) -> InvoiceInfo:
    """Erfundene Rechnung an einen Beispielkunden, mit den echten Firmendaten als Absender."""
    rate = Decimal(0) if company.small_business else Decimal(19)
    lines = (
        InvoiceLineInfo(1, "free", None, None, "Beispielposition", None, Decimal(2), "C62",
                        Decimal("59.50"), Decimal(0), rate, Decimal("119.00")),
        InvoiceLineInfo(2, "free", None, None, "Arbeitszeit", None, Decimal("1.5"), "HUR",
                        Decimal("71.40"), Decimal(0), rate, Decimal("107.10")),
    )  # fmt: skip
    totals = core_api.compute_totals(lines, Decimal(0), small_business=company.small_business)
    today = datetime.now(ZoneInfo("Europe/Berlin")).date()
    return InvoiceInfo(
        id=uuid.uuid4(),
        number=None,
        kind="invoice",
        status="draft",
        party_id=uuid.uuid4(),
        contact_id=None,
        invoice_date=today,
        service_date=today,
        service_date_end=None,
        due_date=today + timedelta(days=14),
        payment_terms_days=14,
        customer_reference="Beispiel" if fmt == "xrechnung" else None,
        subject=None,
        discount_percent=Decimal(0),
        total_gross=totals.total_gross,
        total_net=totals.total_net,
        total_vat=totals.total_vat,
        deducted_gross=Decimal(0),
        amount_due=totals.total_gross,
        paid_amount=Decimal(0),
        overdue=False,
        small_business=company.small_business,
        order_id=None,
        order_number=None,
        cancels_id=None,
        legacy=False,
        finalized_at=None,
        sent_at=None,
        lines=lines,
        einvoice_format=fmt,
    )


def _sample_party() -> core_api.PartyInfo:
    return core_api.PartyInfo(
        id=uuid.uuid4(),
        number="BEISPIEL",
        kind="company",
        display_name="Beispielkunde GmbH",
        company_name="Beispielkunde GmbH",
        salutation=None,
        first_name=None,
        last_name=None,
        email="rechnung@example.com",
        phone=None,
        vat_id=None,
        is_customer=True,
        is_supplier=False,
        archived=False,
        custom={},
        addresses=(
            core_api.AddressInfo(
                id=uuid.uuid4(),
                kind="billing",
                street="Beispielweg 1",
                street2=None,
                postal_code="10115",
                city="Berlin",
                country="DE",
                is_default=True,
            ),
        ),
    )


@router.post("/sample", dependencies=READ)
async def check_sample(data: SampleIn, request: Request, session: core_api.Session) -> SampleOut:
    """Beispielrechnung mit den eigenen Firmendaten erzeugen und prüfen (nichts wird
    gespeichert): zeigt, ob Firmendaten, Einstellungen und Prüfdienst passen."""
    settings = request.app.state.settings
    company = await core_api.company(session)
    if company is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Firmendaten fehlen (System → Firma & Belege → Firmendaten)",
        )
    conf = await core_api.module_settings(session, settings, RechnungenEinstellungen)
    inp = model.Inputs(
        invoice=_sample(company, data.format),
        party=_sample_party(),
        company=company,
        contact=model.SellerContact(
            conf.einvoice_contact_name, conf.einvoice_contact_phone, conf.einvoice_contact_email
        ),
    )
    errors = model.precheck(inp, data.format)
    out = service.Outcome(errors=errors)
    if not errors:
        out = await service.produce(
            inp, data.format, strict=conf.einvoice_strict, number="BEISPIEL-1"
        )
    return SampleOut(
        errors=out.errors,
        warnings=out.warnings,
        summary=model.FORMAT_LABELS[data.format],
        xml_base64=base64.b64encode(out.xml).decode() if out.xml else None,
        filename=f"beispiel_{data.format}.xml",
    )
