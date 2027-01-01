"""Belege erzeugen: Vorlage wählen, Platzhalter aus Firmendaten, Kunde und Bearbeiter füllen,
GiroCode und Logo einsetzen, als PDF umwandeln."""

import uuid
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ..auth.models import User
from ..config import Settings
from ..files.models import StoredFile
from ..files.service import read_file
from ..mail.customer import salutation
from ..parties.models import Contact, Party
from . import odt
from .girocode import format_iban, girocode
from .kinds import KINDS, DocumentKindDef
from .models import SMALL_BUSINESS_NOTE, CompanySettings, DocumentTemplate
from .pdf import odt_to_pdf

TZ = ZoneInfo("Europe/Berlin")


class DocumentError(ValueError):
    """Beleg lässt sich nicht erzeugen (Meldung auf Deutsch)."""


def format_money(value: Decimal | int | float) -> str:
    """Deutsches Zahlenformat mit zwei Nachkommastellen: 1234.5 → 1.234,50."""
    q = Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"{q:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def format_number(value: Decimal | int | float) -> str:
    """Menge ohne überflüssige Nullen: 2 → 2, 1.5 → 1,5, 1000 → 1.000."""
    d = Decimal(str(value)).normalize()
    if d == d.to_integral():
        return f"{int(d):,}".replace(",", ".")
    text = format(d, "f")
    whole, frac = text.split(".")
    return f"{int(whole):,}".replace(",", ".") + "," + frac


def format_date(value: date | datetime) -> str:
    if isinstance(value, datetime):
        value = value.astimezone(TZ).date()
    return value.strftime("%d.%m.%Y")


async def get_company(session: AsyncSession) -> CompanySettings | None:
    return await session.scalar(select(CompanySettings))


def _company_values(c: CompanySettings | None) -> dict[str, str]:
    if c is None:
        return {}
    note = (c.small_business_note or SMALL_BUSINESS_NOTE) if c.small_business else ""
    return {
        "mycompany_name": c.company_name or "",
        "mycompany_address": "\n".join(x for x in (c.street, c.street2) if x),
        "mycompany_zip": c.postal_code or "",
        "mycompany_town": c.city or "",
        "mycompany_country": c.country or "",
        "mycompany_phone": c.phone or "",
        "mycompany_fax": c.fax or "",
        "mycompany_email": c.email or "",
        "mycompany_web": c.website or "",
        "mycompany_managers": c.managers or "",
        "mycompany_idprof1": c.tax_number or "",
        "mycompany_vatnumber": c.vat_id or "",
        "mycompany_register_court": c.register_court or "",
        "mycompany_register_number": c.register_number or "",
        "mycompany_vat_note": note,
        "object_bank_label": c.bank_name or "",
        "object_bank_proprio": c.bank_holder or c.company_name or "",
        "object_bank_iban": format_iban(c.iban) if c.iban else "",
        "object_bank_bic": c.bic or "",
    }


def _country_name(code: str | None) -> str:
    """Land der Anschrift, leer im Inland; ohne bekannten Namen die Kennung."""
    from ..imports.parties import COUNTRIES  # lädt sonst die ganzen Importe mit

    code = (code or "DE").upper()
    return "" if code == "DE" else COUNTRIES.get(code, (code,))[0]


def _party_values(party: Party | None, contact: Contact | None) -> dict[str, str]:
    if party is None:
        return {}
    billing = sorted(
        (a for a in party.addresses if a.kind == "billing"), key=lambda a: not a.is_default
    )
    address = billing[0] if billing else None
    if contact is None:
        contact = next((c for c in party.contacts if c.is_primary), None)
    if contact is not None:
        person = (contact.salutation, contact.first_name, contact.last_name)
    elif party.kind != "company":
        person = (party.salutation, party.first_name, party.last_name)
    else:
        person = (None, None, None)
    return {
        "company_name": party.display_name,
        "company_address": "\n".join(x for x in (address.street, address.street2) if x)
        if address
        else "",
        "company_zip": address.postal_code if address else "",
        "company_town": address.city if address else "",
        "company_country": _country_name(address.country) if address else "",
        "company_customercode": party.number,
        "company_email": party.email or "",
        "company_phone": party.phone or "",
        "company_vatnumber": party.vat_id or "",
        "contact_fullname": " ".join(x for x in (contact.first_name, contact.last_name) if x)
        if contact
        else "",
        "contact_salutation": salutation(*person),
    }


def _user_values(user: User | None) -> dict[str, str]:
    if user is None:
        return {}
    first, _, last = user.display_name.strip().rpartition(" ")
    if not first:
        first, last = last, ""
    return {
        "myuser_firstname": first,
        "myuser_lastname": last,
        "myuser_fullname": user.display_name,
        "myuser_email": user.email,
    }


def kind_def(kind: str) -> DocumentKindDef:
    definition = KINDS.get(kind)
    if definition is None:
        raise DocumentError(f"Unbekannte Belegart: {kind}")
    return definition


async def template_bytes(
    session: AsyncSession, settings: Settings, kind: str, template_id: uuid.UUID | None = None
) -> bytes:
    """Gewählte Vorlage, sonst Standardvorlage des Mandanten, sonst die mitgelieferte."""
    definition = kind_def(kind)
    stmt = select(DocumentTemplate).where(DocumentTemplate.kind == kind)
    if template_id is not None:
        stmt = stmt.where(DocumentTemplate.id == template_id)
    else:
        stmt = stmt.where(
            DocumentTemplate.is_default.is_(True), DocumentTemplate.archived_at.is_(None)
        )
    template = await session.scalar(stmt)
    if template is not None:
        stored = await session.get(StoredFile, template.file_id)
        assert stored is not None
        return await read_file(session, settings, stored)
    if template_id is not None:
        raise DocumentError("Vorlage nicht gefunden")
    if definition.default_template is None:
        raise DocumentError(f"Für „{definition.label}“ ist keine Vorlage hinterlegt")
    return definition.default_template()


async def logo_image(
    session: AsyncSession, settings: Settings, company: CompanySettings | None
) -> odt.Image | None:
    if company is None or company.logo_file_id is None:
        return None
    stored = await session.get(StoredFile, company.logo_file_id)
    if stored is None:
        return None
    data = await read_file(session, settings, stored)
    media_type = odt.image_type(data)
    return odt.Image(data, media_type) if media_type else None


async def render_document(
    session: AsyncSession,
    settings: Settings,
    *,
    kind: str,
    values: Mapping[str, object],
    rows: Mapping[str, Sequence[Mapping[str, object]]] | None = None,
    party_id: uuid.UUID | None = None,
    contact_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    payment: tuple[Decimal, str] | None = None,
    template_id: uuid.UUID | None = None,
    pdf: bool = True,
) -> bytes:
    """Beleg als PDF (oder ODT mit pdf=False).

    values/rows: Platzhalter der Belegart (`object_*`, Zeilen); sie gehen den allgemeinen vor.
    payment: (Betrag, Verwendungszweck) für den GiroCode; ohne IBAN in den Firmendaten
    oder ohne payment entfällt das Bild `girocode`.
    """
    company = await get_company(session)
    party = contact = user = None
    if party_id is not None:
        party = await session.scalar(
            select(Party)
            .where(Party.id == party_id)
            .options(selectinload(Party.addresses), selectinload(Party.contacts))
        )
        if party is None:
            raise DocumentError("Kunde nicht gefunden")
        if contact_id is not None:
            contact = next((c for c in party.contacts if c.id == contact_id), None)
            if contact is None:
                raise DocumentError("Ansprechpartner gehört nicht zu diesem Kunden")
    if user_id is not None:
        user = await session.get(User, user_id)

    merged: dict[str, object] = {"current_date": format_date(datetime.now(TZ))}
    merged |= _company_values(company)
    merged |= _party_values(party, contact)
    merged |= _user_values(user)
    merged |= dict(values)

    code = None
    if payment is not None and company is not None and company.iban:
        amount, text = payment
        if amount > 0:
            code = girocode(
                name=company.bank_holder or company.company_name or "",
                iban=company.iban,
                bic=company.bic,
                amount=amount,
                text=text,
            )
    images = {"logo": await logo_image(session, settings, company), "girocode": code}

    template = await template_bytes(session, settings, kind, template_id)
    try:
        filled = odt.render(template, merged, rows, images)
    except odt.TemplateError as exc:
        raise DocumentError(str(exc)) from exc
    return await odt_to_pdf(settings, filled) if pdf else filled


def preview_values(definition: DocumentKindDef) -> tuple[dict[str, str], dict[str, list]]:
    """Jeder Platzhalter zeigt seinen eigenen Namen (keine erfundenen Beispieldaten)."""
    values = {name: f"«{name}»" for name in definition.known()}
    rows = {
        name: [{col: f"«{col}»" for col in cols}, {col: f"«{col}»" for col in cols}]
        for name, cols in definition.rows.items()
    }
    return values, rows
