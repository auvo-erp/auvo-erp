"""E-Rechnung erzeugen und prüfen; Haken für Rechnungen (`register_seal_hook`).

Ablauf beim Festschreiben (Rechnungen 0.8):
1. `check` vor der Nummer: Pflichtangaben (`model.precheck`). Fehler brechen ab, ohne dass
   eine Nummer vergeben wird. Mit `full=True` („E-Rechnung prüfen“ im Entwurf) zusätzlich
   XML mit Platzhalter-Nummer erzeugen und prüfen.
2. `seal` nach Nummer und PDF: XML erzeugen, Schema und KoSIT prüfen; ZUGFeRD wird in das
   PDF/A-3 eingebettet (ersetzt das PDF), XRechnung als eigene Datei abgelegt (geht beim
   Versand mit). Der Prüfbericht wird immer mit abgelegt.
"""

import uuid
from dataclasses import dataclass, field

import facturx
from auvo_erp import core_api
from auvo_erp_artikel import public as artikel
from sqlalchemy.ext.asyncio import AsyncSession

from .. import public as rechnungen
from ..settings import RechnungenEinstellungen
from . import cii, model, validate

MODULE_ID = "rechnungen"


@dataclass
class Outcome:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    xml: bytes | None = None
    report: validate.Report | None = None


async def load_inputs(
    session: AsyncSession, settings, invoice: rechnungen.InvoiceInfo
) -> tuple[model.Inputs | None, list[str]]:
    """Daten für die E-Rechnung lesen; (None, Fehler), wenn Kunde oder Firmendaten fehlen."""
    party = await core_api.get_party(session, invoice.party_id)
    if party is None:
        return None, ["Kunde nicht gefunden"]
    company = await core_api.company(session)
    if company is None:
        return None, ["Firmendaten fehlen (System → Firma & Belege → Firmendaten)"]
    conf = await core_api.module_settings(session, settings, RechnungenEinstellungen)
    corrected = None
    if invoice.cancels_id is not None:
        original = await rechnungen.get_invoice(session, invoice.cancels_id)
        if original is not None and original.number:
            corrected = (original.number, original.invoice_date)
    items: dict[uuid.UUID, model.ItemData] = {}
    for ln in invoice.lines:
        if ln.item_id is not None and ln.item_id not in items:
            item = await artikel.get_item(session, ln.item_id)
            if item is not None:
                items[ln.item_id] = model.ItemData(kind=item.kind, ean=item.ean)
    inp = model.Inputs(
        invoice=invoice,
        party=party,
        company=company,
        contact=model.SellerContact(
            name=conf.einvoice_contact_name,
            phone=conf.einvoice_contact_phone,
            email=conf.einvoice_contact_email,
        ),
        corrected=corrected,
        items=items,
    )
    return inp, []


async def produce(inp: model.Inputs, fmt: str, *, strict: bool, number: str | None) -> Outcome:
    """XML erzeugen und prüfen. `errors` verhindern das Festschreiben."""
    out = Outcome()
    try:
        m, out.warnings = model.build(inp, fmt, number=number)
    except model.BuildError as exc:
        out.errors.append(str(exc))
        return out
    out.xml = cii.to_cii(m)
    out.errors += validate.check_schema(out.xml)
    if out.errors:
        return out
    try:
        report = await validate.kosit(out.xml)
    except validate.KositUnavailable as exc:
        if strict:
            out.errors.append(f"{exc}; ohne Prüfung nur mit ausgeschalteter strenger Prüfung")
        else:
            out.warnings.append(f"{exc}: E-Rechnung ungeprüft")
        return out
    out.report = report
    out.errors += report.format_errors
    if strict:
        out.errors += report.rule_errors
    else:
        out.warnings += [f"Geschäftsregel verletzt: {e}" for e in report.rule_errors]
    out.warnings += report.warnings
    return out


class ERechnungHaken:
    """Haken beim Festschreiben (`auvo_erp_rechnungen.public.SealHook`)."""

    async def _prepare(self, session, settings, invoice):
        inp, errors = await load_inputs(session, settings, invoice)
        if inp is None:
            return None, None, errors
        conf = await core_api.module_settings(session, settings, RechnungenEinstellungen)
        fmt = model.resolve_format(invoice, inp.party, conf.einvoice_default)
        return inp, fmt, []

    async def check(self, session, settings, invoice, *, full):
        inp, fmt, errors = await self._prepare(session, settings, invoice)
        if inp is None:
            return rechnungen.CheckResult(errors=tuple(errors), summary="E-Rechnung")
        if fmt not in model.FORMATS:
            return rechnungen.CheckResult(summary="Nur PDF (keine E-Rechnung)")
        summary = model.FORMAT_LABELS[fmt]
        errors = model.precheck(inp, fmt)
        if errors or not full:
            return rechnungen.CheckResult(errors=tuple(errors), summary=summary)
        conf = await core_api.module_settings(session, settings, RechnungenEinstellungen)
        out = await produce(inp, fmt, strict=conf.einvoice_strict, number=invoice.number)
        return rechnungen.CheckResult(
            errors=tuple(out.errors), warnings=tuple(out.warnings), summary=summary
        )

    async def seal(self, session, settings, invoice, pdf):
        inp, fmt, errors = await self._prepare(session, settings, invoice)
        if inp is None:
            raise rechnungen.SealRefused(" · ".join(errors))
        if fmt not in model.FORMATS:
            return rechnungen.SealOutcome()
        conf = await core_api.module_settings(session, settings, RechnungenEinstellungen)
        out = await produce(inp, fmt, strict=conf.einvoice_strict, number=invoice.number)
        if out.errors or out.xml is None:
            raise rechnungen.SealRefused("E-Rechnung: " + " · ".join(out.errors))
        number = invoice.number or model.PLACEHOLDER_NUMBER
        files: list[rechnungen.SealFile] = []
        new_pdf = None
        if fmt == "zugferd":
            new_pdf = embed(pdf, out.xml, inp, number)
        else:
            files.append(
                rechnungen.SealFile(
                    role="einvoice",
                    label="XRechnung (XML)",
                    filename=f"{number}_xrechnung.xml",
                    content_type="application/xml",
                    data=out.xml,
                    send=True,
                )
            )
        if out.report is not None:
            files.append(
                rechnungen.SealFile(
                    role="report",
                    label=(
                        "Prüfbericht (KoSIT)"
                        if out.report.accepted
                        else "Prüfbericht (KoSIT, mit Verstößen)"
                    ),
                    filename=f"{number}_pruefbericht.xml",
                    content_type="application/xml",
                    data=out.report.raw,
                )
            )
        return rechnungen.SealOutcome(pdf=new_pdf, files=tuple(files))


def embed(pdf: bytes, xml: bytes, inp: model.Inputs, number: str) -> bytes:
    """ZUGFeRD-XML als factur-x.xml in das PDF/A-3 einbetten (XMP-Angaben für ZUGFeRD)."""
    title = "Gutschrift" if inp.invoice.kind in ("cancellation", "credit_note") else "Rechnung"
    return facturx.generate_from_binary(
        pdf,
        xml,
        flavor="factur-x",
        level="en16931",
        check_xsd=False,  # schon geprüft
        lang="de-DE",
        pdf_metadata={
            "author": inp.company.name,
            "keywords": "Factur-X, ZUGFeRD, E-Rechnung",
            "title": f"{title} {number}",
            "subject": f"{title} {number} von {inp.company.name}",
        },
    )
