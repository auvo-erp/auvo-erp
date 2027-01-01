"""REST-API für den Kundenstamm: /api/parties"""

import uuid
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Response, status
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from ..access.deps import check, require
from ..access.registry import has_permission
from ..audit.service import record
from ..auth.deps import Auth
from ..deps import Session
from ..fields.validation import check_custom, load_definitions, raise_errors
from ..privacy.locks import VIEW
from ..tenants.numbers import issue, party_range
from . import vat_check
from .models import (
    Address,
    Contact,
    Party,
    PartyBankAccount,
    PartyVatCheck,
    display_name_for,
)
from .schemas import (
    AddressIn,
    AddressOut,
    AddressPatch,
    BankAccountIn,
    BankAccountOut,
    BankAccountPatch,
    ContactIn,
    ContactOut,
    ContactPatch,
    PartyCreate,
    PartyList,
    PartyListItem,
    PartyOut,
    PartyPatch,
    VatCheckOut,
    check_names,
    skonto_errors,
)
from .search import not_pure_supplier, party_matches

router = APIRouter(prefix="/parties", tags=["Kunden und Lieferanten"])

Role = Literal["customer", "supplier", "prospect"]
Sort = Literal["name", "-name", "number", "-number", "created", "-created"]


# ---------- Hilfsfunktionen ----------


async def _load(session, party_id: uuid.UUID) -> Party:
    party = await session.scalar(
        select(Party)
        .where(Party.id == party_id)
        .options(
            selectinload(Party.contacts),
            selectinload(Party.addresses),
            selectinload(Party.bank_accounts),
            selectinload(Party.vat_checks),
        )
        .execution_options(populate_existing=True)
    )
    if party is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Kunde nicht gefunden")
    return party


async def _commit(session) -> None:
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        if "uq_parties_tenant_number" in str(exc.orig):
            raise HTTPException(
                status.HTTP_409_CONFLICT, "Kundennummer ist bereits vergeben"
            ) from exc
        if "uq_party_bank_accounts_iban" in str(exc.orig):
            raise HTTPException(
                status.HTTP_409_CONFLICT, "Diese IBAN ist bei diesem Kunden schon eingetragen"
            ) from exc
        raise HTTPException(status.HTTP_409_CONFLICT, "Datenkonflikt beim Speichern") from exc


async def _single_primary(session, party_id: uuid.UUID, keep: uuid.UUID) -> None:
    """Nur ein Hauptansprechpartner je Partei."""
    await session.execute(
        update(Contact)
        .where(Contact.party_id == party_id, Contact.id != keep)
        .values(is_primary=False)
    )


async def _single_default(session, party_id: uuid.UUID, kind: str, keep: uuid.UUID) -> None:
    """Nur eine Standardadresse je Adressart und Partei."""
    await session.execute(
        update(Address)
        .where(Address.party_id == party_id, Address.kind == kind, Address.id != keep)
        .values(is_default=False)
    )


# ---------- Parteien ----------


@router.get("", response_model=PartyList, dependencies=[require("parties.read")])
async def list_parties(
    session: Session,
    auth: Auth,
    q: str | None = Query(None, description="Name, Nummer, E-Mail, Telefon, Ort, Ansprechpartner"),
    role: Role | None = None,
    no_pure_suppliers: bool = Query(
        False, description="ohne reine Lieferanten (Kundenliste: Kunden, Interessenten, ohne Rolle)"
    ),
    archived: bool = False,
    sort: Sort = "name",
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> PartyList:
    conditions = [Party.archived_at.is_not(None) if archived else Party.archived_at.is_(None)]
    if not has_permission(auth.permissions, VIEW):
        conditions.append(Party.locked_at.is_(None))
    if role:
        conditions.append(getattr(Party, f"is_{role}").is_(True))
    if no_pure_suppliers:
        conditions.append(not_pure_supplier())
    if q and q.strip():
        conditions.append(await party_matches(session, q))

    total = await session.scalar(select(func.count()).select_from(Party).where(*conditions))

    order = {
        "name": Party.display_name.asc(),
        "-name": Party.display_name.desc(),
        "number": Party.number.asc(),
        "-number": Party.number.desc(),
        "created": Party.created_at.asc(),
        "-created": Party.created_at.desc(),
    }[sort]

    # Ort aus der Standard-Rechnungsadresse, sonst irgendeiner Adresse
    city = (
        select(Address.city)
        .where(Address.party_id == Party.id)
        .order_by((Address.kind == "billing").desc(), Address.is_default.desc())
        .limit(1)
        .scalar_subquery()
    )
    contact = (
        select(func.concat_ws(" ", Contact.first_name, Contact.last_name))
        .where(Contact.party_id == Party.id)
        .order_by(Contact.is_primary.desc(), Contact.last_name)
        .limit(1)
        .scalar_subquery()
    )

    rows = await session.execute(
        select(Party, city.label("city"), contact.label("contact"))
        .where(*conditions)
        .order_by(order, Party.id)
        .limit(limit)
        .offset(offset)
    )
    items = [
        PartyListItem(
            id=p.id,
            number=p.number,
            kind=p.kind,
            display_name=p.display_name,
            is_customer=p.is_customer,
            is_supplier=p.is_supplier,
            is_prospect=p.is_prospect,
            email=p.email,
            phone=p.phone,
            city=c,
            primary_contact=k,
            archived=p.archived_at is not None,
            locked=p.locked_at is not None,
            no_marketing=p.no_marketing,
        )
        for p, c, k in rows.all()
    ]
    return PartyList(items=items, total=total or 0, limit=limit, offset=offset)


@router.post(
    "",
    response_model=PartyOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[require("parties.write")],
)
async def create_party(data: PartyCreate, session: Session) -> Party:
    errors: list[tuple[tuple, str]] = []
    custom = check_custom(
        await load_definitions(session, "party"),
        data.custom,
        None,
        creating=True,
        loc=("body", "custom"),
        errors=errors,
    )
    contact_defs = await load_definitions(session, "contact") if data.contacts else []
    contact_customs = [
        check_custom(
            contact_defs,
            c.custom,
            None,
            creating=True,
            loc=("body", "contacts", i, "custom"),
            errors=errors,
        )
        for i, c in enumerate(data.contacts)
    ]
    errors += skonto_errors(data.skonto_percent, data.skonto_days, data.payment_terms_days)
    raise_errors(errors)

    fields = data.model_dump(exclude={"contacts", "addresses", "bank_accounts", "number", "custom"})
    number = data.number or await issue(session, party_range(data.is_supplier))
    party = Party(
        **fields,
        number=number,
        custom=custom,
        display_name=display_name_for(
            data.kind, data.company_name, data.first_name, data.last_name
        ),
    )

    primaries = [c for c in data.contacts if c.is_primary]
    for i, c in enumerate(data.contacts):
        contact = Contact(**c.model_dump(exclude={"custom"}), custom=contact_customs[i])
        # Genau ein Hauptansprechpartner: der erste markierte, sonst der erste überhaupt
        contact.is_primary = (c is primaries[0]) if primaries else i == 0
        party.contacts.append(contact)

    seen_kinds: set[str] = set()
    for a in data.addresses:
        address = Address(**a.model_dump())
        address.is_default = a.kind not in seen_kinds  # erste Adresse je Art ist Standard
        seen_kinds.add(a.kind)
        party.addresses.append(address)

    ibans: set[str] = set()
    for b in data.bank_accounts:
        if b.iban not in ibans:
            ibans.add(b.iban)
            party.bank_accounts.append(PartyBankAccount(**b.model_dump()))

    session.add(party)
    await _commit(session)
    return await _load(session, party.id)


@router.get("/{party_id}", response_model=PartyOut, dependencies=[require("parties.read")])
async def get_party(party_id: uuid.UUID, session: Session) -> Party:
    return await _load(session, party_id)


@router.patch("/{party_id}", response_model=PartyOut)
async def update_party(
    party_id: uuid.UUID, data: PartyPatch, session: Session, auth: Auth
) -> Party:
    changes = data.model_dump(exclude_unset=True)
    # Archivieren ist ein eigenes Recht; alles andere braucht Schreibrecht
    if "archived" in changes:
        check(auth, "parties.archive")
    if changes.keys() - {"archived"} or not changes:
        check(auth, "parties.write")
    party = await _load(session, party_id)

    custom = changes.pop("custom", None)
    if custom is not None:
        errors: list[tuple[tuple, str]] = []
        party.custom = check_custom(
            await load_definitions(session, "party"),
            custom,
            party.custom,
            creating=False,
            loc=("body", "custom"),
            errors=errors,
        )
        raise_errors(errors)

    archived = changes.pop("archived", None)
    if archived is not None:
        party.archived_at = datetime.now(UTC) if archived else None

    for key, value in changes.items():
        setattr(party, key, value)
    raise_errors(skonto_errors(party.skonto_percent, party.skonto_days, party.payment_terms_days))

    try:
        check_names(party.kind, party.company_name, party.last_name)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    party.display_name = display_name_for(
        party.kind, party.company_name, party.first_name, party.last_name
    )

    await _commit(session)
    return await _load(session, party_id)


# ---------- USt-IdNr. prüfen (seit 0.98) ----------


@router.get(
    "/{party_id}/vat-checks",
    response_model=list[VatCheckOut],
    dependencies=[require("parties.read")],
)
async def list_vat_checks(party_id: uuid.UUID, session: Session) -> list[PartyVatCheck]:
    """Alle Prüfungen, auch früherer USt-IdNrn., neueste zuerst."""
    return (await _load(session, party_id)).vat_checks


@router.post(
    "/{party_id}/vat-checks",
    response_model=VatCheckOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[require("parties.write")],
)
async def check_vat_id(party_id: uuid.UUID, session: Session, auth: Auth) -> PartyVatCheck:
    """USt-IdNr. beim Bundeszentralamt für Steuern prüfen; überträgt Name und Anschrift."""
    party = await _load(session, party_id)
    try:
        row = await vat_check.check(session, party, auth.user_id)
    except vat_check.CheckRefused as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except vat_check.CheckUnavailable as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    record(
        session,
        tenant_id=party.tenant_id,
        category="data",
        action="party.vat_checked",
        summary=f"USt-IdNr. {row.vat_id} beim BZSt geprüft: {row.message}",
        entity_type="party",
        entity_id=party.id,
    )
    await _commit(session)
    return row


# ---------- Ansprechpartner ----------


@router.post(
    "/{party_id}/contacts",
    response_model=ContactOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[require("parties.write")],
)
async def add_contact(party_id: uuid.UUID, data: ContactIn, session: Session) -> Contact:
    party = await _load(session, party_id)
    errors: list[tuple[tuple, str]] = []
    custom = check_custom(
        await load_definitions(session, "contact"),
        data.custom,
        None,
        creating=True,
        loc=("body", "custom"),
        errors=errors,
    )
    raise_errors(errors)
    contact = Contact(**data.model_dump(exclude={"custom"}), custom=custom, party_id=party.id)
    if not party.contacts:
        contact.is_primary = True
    session.add(contact)
    await session.flush()
    if contact.is_primary:
        await _single_primary(session, party.id, contact.id)
    await _commit(session)
    return contact


@router.patch(
    "/{party_id}/contacts/{contact_id}",
    response_model=ContactOut,
    dependencies=[require("parties.write")],
)
async def update_contact(
    party_id: uuid.UUID, contact_id: uuid.UUID, data: ContactPatch, session: Session
) -> Contact:
    contact = await session.get(Contact, contact_id)
    if contact is None or contact.party_id != party_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ansprechpartner nicht gefunden")
    changes = data.model_dump(exclude_unset=True)
    custom = changes.pop("custom", None)
    if custom is not None:
        errors: list[tuple[tuple, str]] = []
        contact.custom = check_custom(
            await load_definitions(session, "contact"),
            custom,
            contact.custom,
            creating=False,
            loc=("body", "custom"),
            errors=errors,
        )
        raise_errors(errors)
    for key, value in changes.items():
        setattr(contact, key, value)
    if contact.is_primary:
        await _single_primary(session, party_id, contact.id)
    await _commit(session)
    await session.refresh(contact)
    return contact


@router.delete(
    "/{party_id}/contacts/{contact_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[require("parties.write")],
)
async def delete_contact(party_id: uuid.UUID, contact_id: uuid.UUID, session: Session) -> Response:
    contact = await session.get(Contact, contact_id)
    if contact is None or contact.party_id != party_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ansprechpartner nicht gefunden")
    was_primary = contact.is_primary
    await session.delete(contact)
    await session.flush()
    if was_primary:  # nächsten Ansprechpartner zum Hauptansprechpartner machen
        nxt = await session.scalar(
            select(Contact).where(Contact.party_id == party_id).order_by(Contact.last_name).limit(1)
        )
        if nxt:
            nxt.is_primary = True
    await _commit(session)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------- Adressen ----------


@router.post(
    "/{party_id}/addresses",
    response_model=AddressOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[require("parties.write")],
)
async def add_address(party_id: uuid.UUID, data: AddressIn, session: Session) -> Address:
    party = await _load(session, party_id)
    address = Address(**data.model_dump(), party_id=party.id)
    if not any(a.kind == data.kind for a in party.addresses):
        address.is_default = True
    session.add(address)
    await session.flush()
    if address.is_default:
        await _single_default(session, party.id, address.kind, address.id)
    await _commit(session)
    return address


@router.patch(
    "/{party_id}/addresses/{address_id}",
    response_model=AddressOut,
    dependencies=[require("parties.write")],
)
async def update_address(
    party_id: uuid.UUID, address_id: uuid.UUID, data: AddressPatch, session: Session
) -> Address:
    address = await session.get(Address, address_id)
    if address is None or address.party_id != party_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Adresse nicht gefunden")
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(address, key, value)
    try:
        AddressIn.model_validate(
            {
                k: getattr(address, k)
                for k in ("kind", "street", "street2", "postal_code", "city", "country")
            }
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    if address.is_default:
        await _single_default(session, party_id, address.kind, address.id)
    await _commit(session)
    await session.refresh(address)
    return address


@router.delete(
    "/{party_id}/addresses/{address_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[require("parties.write")],
)
async def delete_address(party_id: uuid.UUID, address_id: uuid.UUID, session: Session) -> Response:
    address = await session.get(Address, address_id)
    if address is None or address.party_id != party_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Adresse nicht gefunden")
    kind, was_default = address.kind, address.is_default
    await session.delete(address)
    await session.flush()
    if was_default:
        nxt = await session.scalar(
            select(Address).where(Address.party_id == party_id, Address.kind == kind).limit(1)
        )
        if nxt:
            nxt.is_default = True
    await _commit(session)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------- Bankverbindungen ----------


async def _bank_account(session, party_id: uuid.UUID, account_id: uuid.UUID) -> PartyBankAccount:
    account = await session.get(PartyBankAccount, account_id)
    if account is None or account.party_id != party_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Bankverbindung nicht gefunden")
    return account


@router.post(
    "/{party_id}/bank-accounts",
    response_model=BankAccountOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[require("parties.write")],
)
async def add_bank_account(
    party_id: uuid.UUID, data: BankAccountIn, session: Session
) -> PartyBankAccount:
    party = await _load(session, party_id)
    account = PartyBankAccount(**data.model_dump(), party_id=party.id)
    session.add(account)
    await _commit(session)
    await session.refresh(account)
    return account


@router.patch(
    "/{party_id}/bank-accounts/{account_id}",
    response_model=BankAccountOut,
    dependencies=[require("parties.write")],
)
async def update_bank_account(
    party_id: uuid.UUID, account_id: uuid.UUID, data: BankAccountPatch, session: Session
) -> PartyBankAccount:
    account = await _bank_account(session, party_id, account_id)
    for key, value in data.model_dump(exclude_unset=True).items():
        if key == "iban" and value is None:
            continue
        setattr(account, key, value)
    await _commit(session)
    await session.refresh(account)
    return account


@router.delete(
    "/{party_id}/bank-accounts/{account_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[require("parties.write")],
)
async def delete_bank_account(
    party_id: uuid.UUID, account_id: uuid.UUID, session: Session
) -> Response:
    account = await _bank_account(session, party_id, account_id)
    await session.delete(account)
    await _commit(session)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
