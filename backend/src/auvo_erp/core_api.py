"""Kern-Schnittstelle für Module: die einzige Stelle, über die Module den Kern nutzen.

Module importieren nur aus `auvo_erp.core_api` (und `auvo_erp.modules`). Was hier steht,
bleibt innerhalb einer Kern-Hauptversion stabil; alles andere im Kern kann sich ändern.

Regeln:
- Fremdschlüssel aus Modultabellen auf Kerntabellen (z. B. `parties.id`) sind erlaubt;
  gelesen und geschrieben wird aber nur über diese Funktionen, nie per SQL.
- Alle Funktionen arbeiten im Mandanten der Sitzung (`Session` in Routen) und committen nicht.
- Modultabellen erben von `Base` und `TenantScoped` und bekommen in ihrer Migration RLS
  (`enable_rls`, `tenant_column`).
"""

import re
import uuid
from collections.abc import AsyncIterator, Iterable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from fastapi import Request
from pydantic import BaseModel, ValidationError
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import object_session, selectinload

from .access.deps import require
from .access.registry import has_permission as _has_permission
from .audit.service import AuditSpec, audited, record
from .auth.deps import Auth, AuthContext
from .auth.models import Membership, User
from .auth.throttle import Throttle
from .config import Settings
from .correspondence import (
    CorrespondenceItem,
    CorrespondenceScope,
    PartyDocument,
    SentMail,
    party_documents,
    party_locked,
    sent_mails,
)
from .crypto import decrypt as _decrypt_text
from .crypto import encrypt as _encrypt_text
from .db import Base
from .deps import Session
from .documents.girocode import girocode_svg
from .documents.line_template import TableColumn, line_document_template, table_document_template
from .documents.lines import (
    LINE_KINDS,
    LINE_ROWS,
    LINE_VARIABLES,
    LineInput,
    Totals,
    VatGroup,
    compute_totals,
    line_values,
    net_price,
)
from .documents.lines import UNITS as LINE_UNITS
from .documents.models import SMALL_BUSINESS_NOTE
from .documents.odt import image_type
from .documents.pdf import PdfError
from .documents.service import DocumentError, format_date, format_money, format_number
from .documents.service import get_company as _get_company
from .documents.service import render_document as _render_document
from .documents.tax_case import (
    BY_SUPPLY,
    EU_COUNTRIES,
    TAX_CASES,
    TaxCase,
    eu_vat_id,
    party_country,
    tax_case_errors,
    tax_case_note,
    tax_case_reason,
)
from .fields.models import FieldDefinition
from .fields.schemas import FieldDefinitionCreate, check_definition
from .fields.validation import check_custom as _check_custom
from .fields.validation import load_definitions as _load_definitions
from .fields.validation import raise_errors, web_address
from .files.models import StoredFile
from .files.service import read_file as _read_file
from .files.service import save_file as _save_file
from .flow import KINDS as _FLOW_KINDS
from .flow import STALE_DAYS, FlowAction, FlowDoc, OpenEndScope
from .flow import load as _load_flow
from .iban import format_iban, iban_valid, normalize_iban
from .imports.registry import ImportColumn, ImportOption
from .imports.runner import ImportOutcome, ImportRow, ImportRun
from .imports.runner import custom_columns as import_custom_columns
from .imports.runner import custom_values as import_custom_values
from .imports.table import RawTable, TableError, read_rows
from .imports.values import decimal as parse_decimal
from .imports.values import normalize as normalize_heading
from .imports.values import point_is_decimal
from .mail.customer import blocked as blocked_attachment
from .mail.models import MailAttachment
from .mail.service import MailNotConfigured
from .mail.service import enqueue as _enqueue
from .migration_utils import enable_rls, tenant_column
from .modules.commands import CommandError
from .modules.purge import retention_cutoff
from .parties.importer import (
    ImportRejected,
    PartyImportResult,
    create_party,
    dolibarr_party_ids,
    german_errors,
    import_party,
)
from .parties.models import Contact, Party, PartyBankAccount
from .parties.schemas import BankAccountIn, normalize_vat_id
from .privacy.locks import PartyLocked, visible_name
from .privacy.sources import PrivacyFile, PrivacyItem, linked_days
from .search import SearchHit, exact_first, like_pattern, search_amount, search_page
from .tenants.models import TenantScoped
from .tenants.numbers import RANGES, continue_numbers, get_range, validate_format
from .tenants.numbers import issue as issue_number

__all__ = [
    "user_names",
    "module_active",
    "job_status",
    "JobStatus",
    "module_settings",
    "AddressInfo",
    "BankAccountInfo",
    "add_party_bank_account",
    "format_iban",
    "girocode_svg",
    "iban_valid",
    "normalize_iban",
    "parties_by_iban",
    "CompanyInfo",
    "DocumentError",
    "PdfError",
    "company",
    "format_date",
    # Belegpositionen (Angebote, Aufträge, Rechnungen): Rechenregeln, Zeilen, Vorlage
    "LINE_KINDS",
    "LINE_ROWS",
    "LINE_UNITS",
    "LINE_VARIABLES",
    "LineInput",
    "Totals",
    "VatGroup",
    "compute_totals",
    "net_price",
    # Belege ohne Umsatzsteuer: EU, Drittland, § 13b, steuerfrei (seit 0.96)
    "BY_SUPPLY",
    "EU_COUNTRIES",
    "TAX_CASES",
    "TaxCase",
    "eu_vat_id",
    "party_country",
    "tax_case_errors",
    "tax_case_note",
    "tax_case_reason",
    "line_document_template",
    "table_document_template",
    "TableColumn",
    "line_values",
    "format_money",
    "format_number",
    "render_document",
    "check_custom_fields",
    "delete_file",
    "file_infos",
    "image_type",
    "raise_errors",
    "searchable_custom_fields",
    "AuditSpec",
    "Auth",
    "AuthContext",
    "Base",
    "ContactInfo",
    "FileInfo",
    "MailNotConfigured",
    "PartyInfo",
    "Session",
    "TenantScoped",
    "audited",
    "enable_rls",
    "enqueue_mail",
    "get_party",
    "issue_number",
    "read_file",
    "record_event",
    "require",
    "has_permission",
    "retention_cutoff",
    # Auskunft und Löschung (seit 0.70), dazu `ctx.add_privacy`
    "PartyLocked",
    "PrivacyFile",
    "PrivacyItem",
    "linked_days",
    "save_file",
    "search_parties",
    # Globale Suche (seit 0.65), dazu `ctx.add_search`
    "SearchHit",
    "exact_first",
    "like_pattern",
    "party_names",
    "search_amount",
    "search_page",
    # Belegfluss (seit 0.75), dazu `ctx.add_flow_kind`, `add_flow_links`, `add_open_end`
    "FlowAction",
    "FlowDoc",
    "STALE_DAYS",
    "flow_docs",
    "OpenEndScope",
    # Schriftverkehr (seit 0.76), dazu `ctx.add_correspondence`, `ctx.add_party_documents`
    "CorrespondenceItem",
    "CorrespondenceScope",
    "PartyDocument",
    "SentMail",
    "blocked_attachment",
    "party_documents",
    "party_locked",
    "sent_mails",
    # Geheimnisse für Module (seit 0.46): je Zweck eigener Schlüssel aus AUVO_SECRET_KEY
    "encrypt_text",
    "decrypt_text",
    # Partner über E-Mail erkennen (seit 0.46)
    "EmailPartyMatch",
    "party_by_email",
    # Unbenutzte Partner entfernen, z. B. Testdaten (seit 0.52)
    "delete_unused_party",
    # Befehle der Module für die Kommandozeile (seit 0.52)
    "CommandError",
    # Partner erkennen und anlegen (seit 0.30)
    "PartyMatch",
    "find_parties",
    "mail_domain",
    "csv_text",  # seit 0.78.2
    "web_address",  # seit 0.78.2
    "portal_session",  # seit 0.85
    "portal_tenants",  # seit 0.86
    "Throttle",  # seit 0.85
    "create_party",
    "tenant_column",
    # Import aus Altsystemen (seit 0.17)
    "ImportRejected",
    "PartyImportResult",
    "german_errors",
    "dolibarr_party_ids",
    "ensure_field_definition",
    "import_party",
    "reserve_numbers",
    "ImportColumn",
    "ImportOption",
    "ImportOutcome",
    "ImportRow",
    "ImportRun",
    # Tabellen lesen, wenn die Überschriften nicht oben stehen (seit 0.99)
    "RawTable",
    "TableError",
    "read_rows",
    "parse_decimal",
    "point_is_decimal",
    "normalize_heading",
    "continue_numbers",
    "import_custom_columns",
    "import_custom_values",
    "party_by_number",
]


def _tenant(session: AsyncSession) -> uuid.UUID:
    tenant_id = session.info.get("tenant_id")
    if tenant_id is None:
        raise RuntimeError("Sitzung ist an keinen Mandanten gebunden")
    return tenant_id


# ---------- Kunden und Lieferanten (lesen; anlegen und ändern nur per Import) ----------


@dataclass(frozen=True)
class AddressInfo:
    id: uuid.UUID
    kind: str  # billing | shipping | other
    street: str
    street2: str | None
    postal_code: str
    city: str
    country: str
    is_default: bool


@dataclass(frozen=True)
class ContactInfo:
    id: uuid.UUID
    salutation: str | None
    first_name: str | None
    last_name: str
    email: str | None
    phone: str | None
    is_primary: bool


@dataclass(frozen=True)
class BankAccountInfo:
    id: uuid.UUID
    iban: str  # ohne Leerzeichen
    bic: str | None
    holder: str | None


@dataclass(frozen=True)
class PartyInfo:
    id: uuid.UUID
    number: str
    kind: str  # company | sole_trader | person
    display_name: str
    company_name: str | None
    salutation: str | None
    first_name: str | None
    last_name: str | None
    email: str | None
    phone: str | None
    vat_id: str | None
    is_customer: bool
    is_supplier: bool
    archived: bool
    custom: dict
    addresses: tuple[AddressInfo, ...] = ()
    contacts: tuple[ContactInfo, ...] = ()
    # für Rechnungen (seit 0.15)
    payment_terms_days: int = 14
    # standard (wie im Rechnungsmodul eingestellt, seit 0.37) | pdf | zugferd | xrechnung
    invoice_format: str = "standard"
    leitweg_id: str | None = None
    # Adresse für Rechnungen und Mahnungen (seit 0.25); None = Ansprechpartner/E-Mail
    invoice_email: str | None = None
    # Skonto des Kunden (seit 0.21); None = kein eigener, Standard des Moduls
    skonto_percent: Decimal | None = None
    skonto_days: int | None = None
    # Bankverbindungen des Kunden (seit 0.22), nur bei get_party
    bank_accounts: tuple[BankAccountInfo, ...] = ()
    tax_number: str | None = None  # seit 0.30
    # neue Belege gehen ohne Umsatzsteuer hinaus, der Kunde schuldet sie (§ 13b UStG, seit 0.96)
    reverse_charge: bool = False

    def address(self, kind: str = "billing") -> AddressInfo | None:
        """Standardadresse der Art, sonst die erste der Art, sonst die Rechnungsadresse."""
        for candidates in (
            [a for a in self.addresses if a.kind == kind and a.is_default],
            [a for a in self.addresses if a.kind == kind],
            [a for a in self.addresses if a.kind == "billing" and a.is_default],
        ):
            if candidates:
                return candidates[0]
        return None

    @property
    def primary_contact(self) -> ContactInfo | None:
        return next((c for c in self.contacts if c.is_primary), None)


def _party_info(p: Party, full: bool) -> PartyInfo:
    info = PartyInfo(
        id=p.id,
        number=p.number,
        kind=p.kind,
        display_name=p.display_name,
        company_name=p.company_name,
        salutation=p.salutation,
        first_name=p.first_name,
        last_name=p.last_name,
        email=p.email,
        phone=p.phone,
        vat_id=p.vat_id,
        tax_number=p.tax_number,
        is_customer=p.is_customer,
        is_supplier=p.is_supplier,
        archived=p.archived_at is not None,
        custom=dict(p.custom or {}),
        payment_terms_days=p.payment_terms_days,
        invoice_format=p.invoice_format,
        leitweg_id=p.leitweg_id,
        invoice_email=p.invoice_email,
        skonto_percent=p.skonto_percent,
        skonto_days=p.skonto_days,
        reverse_charge=p.reverse_charge,
        addresses=tuple(
            AddressInfo(
                a.id, a.kind, a.street, a.street2, a.postal_code, a.city, a.country, a.is_default
            )
            for a in p.addresses
        )
        if full
        else (),
        contacts=tuple(
            ContactInfo(
                c.id, c.salutation, c.first_name, c.last_name, c.email, c.phone, c.is_primary
            )
            for c in p.contacts
        )
        if full
        else (),
        bank_accounts=tuple(BankAccountInfo(b.id, b.iban, b.bic, b.holder) for b in p.bank_accounts)
        if full
        else (),
    )
    session = object_session(p)
    if session is None or p.locked_at is None:
        return info
    name = visible_name(session, p.number, p.display_name, True)
    if name == p.display_name:
        return info
    # Gesperrt und ohne Recht: nur Nummer und die Angaben, an denen die Zahlungsregeln hängen
    return replace(
        info,
        display_name=name,
        company_name=None,
        salutation=None,
        first_name=None,
        last_name=None,
        email=None,
        phone=None,
        vat_id=None,
        tax_number=None,
        leitweg_id=None,
        invoice_email=None,
        custom={},
        addresses=(),
        contacts=(),
        bank_accounts=(),
    )


async def get_party(session: AsyncSession, party_id: uuid.UUID) -> PartyInfo | None:
    """Kunde/Lieferant mit Adressen und Ansprechpartnern (auch archivierte), sonst None."""
    party = await session.scalar(
        select(Party)
        .where(Party.id == party_id)
        .options(
            selectinload(Party.addresses),
            selectinload(Party.contacts),
            selectinload(Party.bank_accounts),
        )
    )
    return _party_info(party, full=True) if party else None


async def party_by_number(session: AsyncSession, number: str) -> PartyInfo | None:
    """Kunde oder Lieferant zu einer Nummer (seit 0.92), ohne Adressen und Ansprechpartner."""
    party = await session.scalar(select(Party).where(Party.number == number.strip()))
    return _party_info(party, full=False) if party is not None else None


async def parties_by_iban(
    session: AsyncSession, iban: str, *, include_archived: bool = False
) -> list[PartyInfo]:
    """Kunden mit dieser Bankverbindung (seit 0.22; ohne Adressen und Ansprechpartner).

    Meist einer; mehrere, wenn sich z. B. zwei Firmen ein Konto teilen.
    """
    stmt = (
        select(Party)
        .join(PartyBankAccount, PartyBankAccount.party_id == Party.id)
        .where(PartyBankAccount.iban == normalize_iban(iban))
        .order_by(Party.display_name)
    )
    if not include_archived:
        stmt = stmt.where(Party.archived_at.is_(None))
    return [_party_info(p, full=False) for p in (await session.scalars(stmt)).unique().all()]


async def add_party_bank_account(
    session: AsyncSession,
    party_id: uuid.UUID,
    iban: str,
    *,
    bic: str | None = None,
    holder: str | None = None,
    note: str | None = None,
) -> tuple[BankAccountInfo, bool]:
    """Bankverbindung beim Kunden eintragen, falls noch nicht vorhanden (seit 0.22).

    Liefert (Bankverbindung, neu angelegt). Ohne Commit; das Audit-Log schreibt der Hook.
    ValueError mit deutscher Meldung bei ungültiger IBAN/BIC oder unbekanntem Kunden.
    """
    try:
        data = BankAccountIn(iban=iban, bic=bic, holder=holder, note=note)
    except ValidationError as exc:
        raise ValueError(
            "; ".join(str(e.get("msg", "")).removeprefix("Value error, ") for e in exc.errors())
        ) from exc
    if await session.get(Party, party_id) is None:
        raise ValueError("Kunde nicht gefunden")
    existing = await session.scalar(
        select(PartyBankAccount).where(
            PartyBankAccount.party_id == party_id, PartyBankAccount.iban == data.iban
        )
    )
    if existing is not None:
        return BankAccountInfo(existing.id, existing.iban, existing.bic, existing.holder), False
    account = PartyBankAccount(**data.model_dump(), party_id=party_id)
    session.add(account)
    await session.flush()
    return BankAccountInfo(account.id, account.iban, account.bic, account.holder), True


async def search_parties(
    session: AsyncSession,
    q: str = "",
    *,
    role: str | None = None,
    include_archived: bool = False,
    limit: int = 20,
) -> list[PartyInfo]:
    """Suche nach Name, Nummer oder E-Mail (ohne Adressen und Ansprechpartner)."""
    stmt = select(Party).order_by(Party.display_name).limit(min(max(limit, 1), 200))
    if not include_archived:
        stmt = stmt.where(Party.archived_at.is_(None))
    if role in ("customer", "supplier", "prospect"):
        stmt = stmt.where(getattr(Party, f"is_{role}").is_(True))
    if q.strip():
        like = like_pattern(q)
        stmt = stmt.where(
            or_(Party.display_name.ilike(like), Party.number.ilike(like), Party.email.ilike(like))
        )
    return [_party_info(p, full=False) for p in (await session.scalars(stmt)).all()]


async def party_names(
    session: AsyncSession, ids: Iterable[uuid.UUID | None]
) -> dict[uuid.UUID, str]:
    """Namen mehrerer Partner in einer Abfrage (seit 0.65)."""
    wanted = {i for i in ids if i is not None}
    if not wanted:
        return {}
    rows = await session.execute(
        select(Party.id, Party.number, Party.display_name, Party.locked_at).where(
            Party.id.in_(wanted)
        )
    )
    return {
        i: visible_name(session, number, name, locked is not None)
        for i, number, name, locked in rows.all()
    }


@dataclass(frozen=True)
class EmailPartyMatch:
    """Treffer von `party_by_email`: Partner, ggf. Ansprechpartner und woran erkannt."""

    party: PartyInfo
    contact_id: uuid.UUID | None
    by: Literal["party_email", "invoice_email", "contact_email"]


_PARTY_TABLES = ("parties", "contacts", "addresses", "party_bank_accounts")


async def delete_unused_party(
    session: AsyncSession, party_id: uuid.UUID, *, created_since: datetime | None = None
) -> list[str]:
    """Partner mit Ansprechpartnern, Adressen und Bankverbindungen löschen, wenn nichts mehr
    auf ihn verweist (seit 0.52, z. B. Kunden aus Testbestellungen). Geprüft werden alle
    Fremdschlüssel auf diese Tabellen (Belege, Mails, Briefe, Bankbuchungen, …), auch die mit
    SET NULL. Verweise ohne Fremdschlüssel (eigene Zuordnungen eines Moduls) entfernt der
    Aufrufer vorher. `created_since`: nur, wenn er nicht vorher angelegt wurde (z. B. erst mit
    der Testbestellung). Rückgabe: Gründe, warum er bleibt (leer = gelöscht). Ohne Commit."""
    from sqlalchemy import text

    from .parties.models import Address, Contact

    party = await session.get(Party, party_id)
    if party is None:
        return ["Partner nicht gefunden"]
    if created_since is not None and party.created_at < created_since:
        return [f"bestand schon vorher (angelegt {party.created_at:%d.%m.%Y %H:%M})"]
    ids = {
        "parties": [party_id],
        "contacts": list(
            await session.scalars(select(Contact.id).where(Contact.party_id == party_id))
        ),
        "addresses": list(
            await session.scalars(select(Address.id).where(Address.party_id == party_id))
        ),
        "party_bank_accounts": list(
            await session.scalars(
                select(PartyBankAccount.id).where(PartyBankAccount.party_id == party_id)
            )
        ),
    }
    own = ", ".join(f"'{t}'::regclass" for t in _PARTY_TABLES)
    refs = await session.execute(
        text(
            "SELECT c.conrelid::regclass::text, a.attname, c.confrelid::regclass::text "
            "FROM pg_constraint c JOIN pg_attribute a "
            "ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1] "
            f"WHERE c.contype = 'f' AND c.confrelid IN ({own}) AND c.conrelid NOT IN ({own}) "
            "ORDER BY 1, 2"
        )
    )
    reasons: list[str] = []
    for table, column, target in refs.all():
        if not ids.get(target):
            continue
        col = '"' + column.replace('"', '""') + '"'
        count = await session.scalar(
            text(f"SELECT count(*) FROM {table} WHERE {col} = ANY(:ids)"),
            {"ids": ids[target]},
        )
        if count:
            reasons.append(f"{table}.{column}: {count}")
    if reasons:
        return reasons
    await session.delete(party)
    await session.flush()
    return []


async def party_by_email(session: AsyncSession, email: str) -> list[EmailPartyMatch]:
    """Partner zu einer E-Mail-Adresse finden (seit 0.46), z. B. den Absender einer Mail.

    Geprüft werden (ohne Groß-/Kleinschreibung) die allgemeine Adresse der Partei, ihre
    Rechnungsadresse und die Adressen der Ansprechpartner; archivierte Parteien zählen nicht.
    Mehrere Treffer heißen: nicht eindeutig, der Aufrufer fragt nach.
    """
    from .parties.models import Contact

    addr = (email or "").strip().lower()
    if not addr or "@" not in addr:
        return []
    stmt = (
        select(Party)
        .where(Party.archived_at.is_(None))
        .where(
            or_(
                func.lower(Party.email) == addr,
                func.lower(Party.invoice_email) == addr,
                select(Contact.id)
                .where(Contact.party_id == Party.id, func.lower(Contact.email) == addr)
                .exists(),
            )
        )
        .options(
            selectinload(Party.contacts),
            selectinload(Party.addresses),
            selectinload(Party.bank_accounts),
        )
        .order_by(Party.display_name)
    )
    out: list[EmailPartyMatch] = []
    for p in (await session.scalars(stmt)).unique().all():
        info = _party_info(p, full=True)
        if (p.email or "").strip().lower() == addr:
            by, contact_id = "party_email", None
        elif (p.invoice_email or "").strip().lower() == addr:
            by, contact_id = "invoice_email", None
        else:
            by = "contact_email"
            contact_id = next(
                (c.id for c in p.contacts if (c.email or "").strip().lower() == addr), None
            )
        out.append(EmailPartyMatch(info, contact_id, by))
    return out


@dataclass(frozen=True)
class PartyMatch:
    """Treffer von `find_parties`: Partner und woran er erkannt wurde."""

    party: PartyInfo
    # vat_id | tax_number | iban | name – in dieser Reihenfolge verlässlich
    by: Literal["vat_id", "tax_number", "iban", "name"]


def _tax_digits(v: str) -> str:
    return re.sub(r"\D", "", v)


# Mailanbieter für alle: die Domain sagt nichts über den Absender
FREEMAIL_DOMAINS = frozenset(
    """gmail.com googlemail.com gmx.de gmx.net gmx.at gmx.ch gmx.com web.de t-online.de
    freenet.de arcor.de online.de outlook.com outlook.de hotmail.com hotmail.de live.com live.de
    msn.com yahoo.com yahoo.de ymail.com icloud.com me.com mac.com aol.com aol.de posteo.de
    mailbox.org proton.me protonmail.com bluewin.ch email.de vodafone.de""".split()
)


def csv_text(value: str | None) -> str:
    """Text für eine CSV-Datei (seit 0.78.2). Texte kommen auch von außen (Lieferanten, Bank,
    Shop); eine Tabellenkalkulation darf sie beim Öffnen nicht als Formel ausführen."""
    value = value or ""
    return f"'{value}" if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value


def mail_domain(address: str | None) -> str | None:
    """Domain einer Mailadresse in Kleinbuchstaben (auch „Name <a@b.de>“), None bei
    Freemailern und ungültigen Adressen (seit 0.54)."""
    if not address:
        return None
    m = re.search(r"[\w.%+-]+@([a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,})", address, re.I)
    if not m:
        return None
    domain = m[1].lower()
    return None if domain in FREEMAIL_DOMAINS else domain


async def find_parties(
    session: AsyncSession,
    *,
    vat_id: str | None = None,
    tax_number: str | None = None,
    iban: str | None = None,
    name: str | None = None,
    role: Literal["customer", "supplier", "prospect"] | None = None,
    emails: Sequence[str] = (),
) -> list[PartyMatch]:
    """Partner zu erkannten Angaben finden, z. B. den Lieferanten einer Rechnung (seit 0.30).

    Geprüft wird der Reihe nach USt-IdNr., Steuernummer (nur Ziffern verglichen), IBAN,
    Domain der Mailadressen (seit 0.54; E-Mail, Rechnungs-E-Mail oder Ansprechpartner des
    Partners, ohne Freemailer wie gmx.de, je Adresse in der gegebenen Reihenfolge) und Name
    (genau, ohne Groß-/Kleinschreibung, Firmenname oder Anzeigename); die erste Angabe mit
    Treffern entscheidet. Mehrere Treffer heißen: nicht eindeutig, der Aufrufer fragt nach.
    Archivierte Partner zählen nicht. Ungültige Angaben werden übergangen.
    """
    base = select(Party).where(Party.archived_at.is_(None)).order_by(Party.display_name)
    if role in ("customer", "supplier", "prospect"):
        base = base.where(getattr(Party, f"is_{role}").is_(True))

    async def run(stmt, by) -> list[PartyMatch]:
        found = (await session.scalars(stmt)).unique().all()
        return [PartyMatch(_party_info(p, full=False), by) for p in found]

    if vat_id:
        try:
            vat = normalize_vat_id(vat_id)
        except ValueError:
            vat = None
        if vat and (hits := await run(base.where(Party.vat_id == vat), "vat_id")):
            return hits
    if tax_number and len(digits := _tax_digits(tax_number)) >= 10:
        stmt = base.where(
            Party.tax_number.is_not(None),
            func.regexp_replace(Party.tax_number, r"\D", "", "g") == digits,
        )
        if hits := await run(stmt, "tax_number"):
            return hits
    if iban and iban_valid(iban):
        stmt = base.join(PartyBankAccount, PartyBankAccount.party_id == Party.id).where(
            PartyBankAccount.iban == normalize_iban(iban)
        )
        if hits := await run(stmt, "iban"):
            return hits
    for domain in dict.fromkeys(d for d in map(mail_domain, emails) if d):
        pattern = "%@" + domain  # nur Buchstaben, Ziffern, Punkt, Bindestrich (mail_domain)
        contact = select(Contact.party_id).where(func.lower(Contact.email).like(pattern))
        stmt = base.where(
            or_(
                func.lower(Party.email).like(pattern),
                func.lower(Party.invoice_email).like(pattern),
                Party.id.in_(contact),
            )
        )
        if hits := await run(stmt, "email"):
            return hits
    if name and (clean := " ".join(name.split())):
        stmt = base.where(
            or_(
                func.lower(Party.company_name) == clean.lower(),
                func.lower(Party.display_name) == clean.lower(),
            )
        )
        if hits := await run(stmt, "name"):
            return hits
    return []


# ---------- Dateien ----------


@dataclass(frozen=True)
class FileInfo:
    id: uuid.UUID
    filename: str
    content_type: str
    size: int
    sha256: str
    created_at: datetime


def _file_info(f: StoredFile) -> FileInfo:
    return FileInfo(f.id, f.filename, f.content_type, f.size, f.sha256, f.created_at)


async def save_file(
    session: AsyncSession,
    settings: Settings,
    *,
    filename: str,
    data: bytes,
    content_type: str | None = None,
    created_by: uuid.UUID | None = None,
    purpose: Literal["document", "image"] = "document",
) -> FileInfo:
    """Datei verschlüsselt ablegen: "document" für Belege (z. B. PDF einer Rechnung),
    "image" für Bilder (z. B. Artikelbilder; Format vorher mit `image_type()` prüfen)."""
    stored = await _save_file(
        session,
        settings,
        purpose=purpose,
        filename=filename,
        content_type=content_type,
        data=data,
        created_by=created_by,
    )
    await session.refresh(stored, ["created_at"])
    return _file_info(stored)


async def read_file(
    session: AsyncSession, settings: Settings, file_id: uuid.UUID
) -> tuple[FileInfo, bytes]:
    stored = await session.get(StoredFile, file_id)
    if stored is None:
        raise LookupError(f"Datei {file_id} nicht gefunden")
    return _file_info(stored), await _read_file(session, settings, stored)


async def file_infos(
    session: AsyncSession, file_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, FileInfo]:
    """Angaben zu Dateien samt Prüfsumme, ohne sie zu entschlüsseln (seit 0.77)."""
    rows = await session.scalars(select(StoredFile).where(StoredFile.id.in_(file_ids)))
    return {f.id: _file_info(f) for f in rows}


async def delete_file(session: AsyncSession, file_id: uuid.UUID) -> None:
    """Eigene Datei eines Moduls (Zweck "document", "image" oder "incoming_mail") löschen,
    z. B. ein ersetztes Bild oder eine aufgeräumte empfangene Mail (seit 0.46).
    Festgeschriebene Belege nie löschen (GoBD)."""
    stored = await session.get(StoredFile, file_id)
    if stored is None:
        return
    if stored.purpose not in ("document", "image", "incoming_mail"):
        raise PermissionError("Nur Dateien von Modulen dürfen gelöscht werden")
    await session.delete(stored)


# ---------- Eigene Felder ----------


async def check_custom_fields(
    session: AsyncSession,
    entity: str,
    data: dict[str, Any] | None,
    current: dict[str, Any] | None = None,
    *,
    creating: bool,
    loc: tuple = ("body", "custom"),
) -> dict[str, Any]:
    """Eingaben für eigene Felder eines Objekts prüfen und das neue `custom` liefern.

    Je Schlüssel: Wert übernehmen, `null` entfernt. Fehler meldet die Funktion gesammelt
    als 422 an `<loc>.<schlüssel>` (so ordnet das Frontend sie den Feldern zu).
    """
    errors: list[tuple[tuple, str]] = []
    result = _check_custom(
        await _load_definitions(session, entity),
        data,
        current,
        creating=creating,
        loc=loc,
        errors=errors,
    )
    raise_errors(errors)
    return result


async def searchable_custom_fields(session: AsyncSession, entity: str) -> list[str]:
    """Schlüssel der eigenen Felder, die in der Suche berücksichtigt werden sollen."""
    return list(
        await session.scalars(
            select(FieldDefinition.key).where(
                FieldDefinition.entity == entity,
                FieldDefinition.searchable.is_(True),
                FieldDefinition.archived_at.is_(None),
            )
        )
    )


async def ensure_field_definition(
    session: AsyncSession,
    *,
    entity: str,
    key: str,
    label: str,
    field_type: str,
    options: Sequence[tuple[str, str]] = (),
    group_name: str | None = None,
    help_text: str | None = None,
) -> bool:
    """Eigenes Feld anlegen, falls es den Schlüssel noch nicht gibt (für Importe).

    Gibt es das Feld schon (auch archiviert), bleibt es unverändert; bei Auswahlfeldern
    werden nur fehlende Optionen ergänzt. Datenschutz-Angaben pflegt der Mandant danach in
    der Oberfläche. True, wenn das Feld neu angelegt wurde. ImportRejected bei ungültigen
    Angaben (Schlüssel, Typ, Objekt).
    """
    existing = await session.scalar(
        select(FieldDefinition).where(FieldDefinition.entity == entity, FieldDefinition.key == key)
    )
    if existing is not None:
        known = {o["key"] for o in existing.config.get("options", [])}
        missing = [{"key": k, "label": v} for k, v in options if k not in known]
        if missing and existing.field_type in ("select", "multiselect"):
            existing.config = {
                **existing.config,
                "options": [*existing.config.get("options", []), *missing],
            }
        return False
    config: dict[str, Any] = {}
    if options:
        config["options"] = [{"key": k, "label": v} for k, v in options]
    try:
        data = FieldDefinitionCreate(
            entity=entity,
            key=key,
            label=label,
            field_type=field_type,
            config=config,
            group_name=group_name,
            help_text=help_text,
        )
    except ValidationError as exc:
        raise ImportRejected(german_errors(exc)) from exc
    errors, values = check_definition(data)
    if errors:
        raise ImportRejected([msg for _, msg in errors])
    session.add(FieldDefinition(**values))
    await session.flush()
    return True


# ---------- Einstellungen der Module ----------


async def module_active(session: AsyncSession, module_id: str) -> bool:
    """Ist das Modul im Mandanten der Sitzung eingeschaltet (seit 0.27)?

    Für Haken, die ein Modul bei einem anderen anmeldet und die nur greifen sollen, wo es
    aktiv ist (z. B. E-Rechnung beim Festschreiben von Rechnungen).
    """
    from .modules.tenant import active_modules

    return module_id in await active_modules(session)


async def module_settings[M: BaseModel](
    session: AsyncSession, settings: Settings, model: type[M]
) -> M:
    """Einstellungen des Moduls im Mandanten der Sitzung (angemeldet mit `ctx.add_settings`).

    Ohne gespeicherte Werte gelten die Standardwerte des Modells; Geheimnisse kommen
    entschlüsselt als `SecretStr`. `settings` ist `request.app.state.settings`.
    """
    from .modules.settings import definition_for, load

    return await load(session, settings, definition_for(model))  # type: ignore[return-value]


# ---------- Hintergrundaufgaben ----------


@dataclass(frozen=True)
class JobStatus:
    """Letzter Lauf einer Hintergrundaufgabe im Mandanten (seit 0.29)."""

    started_at: datetime
    finished_at: datetime | None
    result: int | None
    error: str | None
    last_success_at: datetime | None


async def job_status(session: AsyncSession, key: str) -> JobStatus | None:
    """Stand der Aufgabe `<modul>.<name>` (angemeldet mit `ctx.add_job`) im Mandanten der
    Sitzung, z. B. „Postfach zuletzt abgeholt“; None, wenn sie dort noch nie lief."""
    from .modules.models import ModuleJob

    row = await session.scalar(select(ModuleJob).where(ModuleJob.job_key == key))  # RLS: Mandant
    if row is None:
        return None
    return JobStatus(row.started_at, row.finished_at, row.result, row.error, row.last_success_at)


# ---------- Nummernkreise ----------


async def reserve_numbers(
    session: AsyncSession, key: str, last_used: int, *, number_format: str | None = None
) -> None:
    """Nach einem Import alter Nummern: der Kreis vergibt danach ab `last_used + 1`.

    Solange aus dem Kreis noch keine Nummer vergeben wurde, werden Startwert und
    number_format (z. B. `{nr:06}` für 000076) gesetzt. Danach läuft der Zähler nur weiter
    (nie rückwärts); ImportRejected, wenn er schon Nummern im alten Bereich vergeben hat.
    """
    if key not in RANGES:
        raise ImportRejected([f"Nummernkreis {key} ist nicht angemeldet"])
    row = await get_range(session, key)
    label = RANGES[key].label
    changes: dict[str, list] = {}
    if number_format is not None and number_format != row.format:
        try:
            validate_format(number_format)
        except ValueError as exc:
            raise ImportRejected([f"{label}: {exc}"]) from exc
        if row.last_issued_at is not None:
            raise ImportRejected(
                [f"{label}: Format lässt sich nicht mehr ändern, es wurden schon Nummern vergeben"]
            )
        changes["format"] = [row.format, number_format]
        row.format = number_format
    if row.last_issued_at is None:
        # noch nichts vergeben: Startwert direkt hinter die alten Nummern legen
        if row.next_value != last_used + 1:
            changes["next_value"] = [row.next_value, last_used + 1]
            row.next_value = last_used + 1
    elif row.next_value <= last_used:
        raise ImportRejected(
            [
                f"{label}: Nummern ab {row.next_value} wurden schon vergeben, die alten "
                f"reichen bis {last_used}; es entstünden doppelte Nummern"
            ]
        )
    if changes:
        record(
            session,
            tenant_id=_tenant(session),
            category="data",
            action="number_range.updated",
            summary=f"Nummernkreis „{label}“ nach Import angepasst",
            entity_type="number_range",
            entity_id=key,
            changes=changes,
        )
    await session.flush()


# ---------- Geheimnisse für Module (seit 0.46) ----------


def encrypt_text(settings: Settings, purpose: str, value: str) -> str:
    """Text mit einem aus AUVO_SECRET_KEY abgeleiteten Zweck-Schlüssel verschlüsseln.

    Für Geheimnisse, die ein Modul je Benutzer oder Datensatz speichern muss (z. B. das
    Postfach-Passwort eines Benutzers); das Modul bekommt weder Schlüssel noch Algorithmus
    zu sehen und liest den Wert nie an die Oberfläche zurück.
    """
    return _encrypt_text(settings, purpose, value)


def decrypt_text(settings: Settings, purpose: str, value: str) -> str:
    """Mit `encrypt_text` verschlüsselten Text mit demselben Zweck entschlüsseln."""
    return _decrypt_text(settings, purpose, value, "Geheimnis nicht lesbar (Schlüssel geändert?)")


# ---------- Mail ----------


async def enqueue_mail(
    session: AsyncSession,
    *,
    purpose: str,
    to: Sequence[str],
    subject: str,
    body: str,
    kind: str = "external",
    cc: Sequence[str] = (),
    bcc: Sequence[str] = (),
    party_id: uuid.UUID | None = None,
    created_by: uuid.UUID | None = None,
    attachments: Sequence[uuid.UUID] = (),
) -> uuid.UUID:
    """Mail in den Postausgang legen, Anhänge als IDs aus `save_file`. Liefert die Mail-ID.

    purpose: Konto je Zweck (`invoice`, `offer`, `general` …, Rückfall auf `general`);
    ohne Konto MailNotConfigured. kind: `external` (6 Jahre) oder `internal` (12 Monate).
    """
    mail = await _enqueue(
        session,
        tenant_id=_tenant(session),
        purpose=purpose,
        kind=kind,
        to=to,
        subject=subject,
        body=body,
        cc=cc,
        bcc=bcc,
        party_id=party_id,
        created_by=created_by,
    )
    for pos, file_id in enumerate(attachments):
        session.add(MailAttachment(mail_id=mail.id, file_id=file_id, position=pos))
    await session.flush()
    return mail.id


# ---------- Firmendaten und Belege ----------


@dataclass(frozen=True)
class CompanyInfo:
    name: str
    street: str
    postal_code: str
    city: str
    country: str
    email: str | None
    tax_number: str | None
    vat_id: str | None
    iban: str | None
    bic: str | None
    bank_holder: str | None
    # Kleinunternehmer (§ 19 UStG): keine Umsatzsteuer ausweisen
    small_business: bool
    small_business_note: str
    # weitere Angaben, z. B. für die E-Rechnung (seit 0.27)
    street2: str | None = None
    phone: str | None = None
    website: str | None = None
    managers: str | None = None
    register_court: str | None = None
    register_number: str | None = None
    bank_name: str | None = None


async def company(session: AsyncSession) -> CompanyInfo | None:
    """Firmendaten des Mandanten (System → Firmendaten), None solange nicht erfasst."""
    c = await _get_company(session)
    if c is None:
        return None
    return CompanyInfo(
        name=c.company_name or "",
        street=c.street or "",
        postal_code=c.postal_code or "",
        city=c.city or "",
        country=c.country,
        email=c.email,
        tax_number=c.tax_number,
        vat_id=c.vat_id,
        iban=c.iban,
        bic=c.bic,
        bank_holder=c.bank_holder,
        small_business=c.small_business,
        small_business_note=c.small_business_note or SMALL_BUSINESS_NOTE,
        street2=c.street2,
        phone=c.phone,
        website=c.website,
        managers=c.managers,
        register_court=c.register_court,
        register_number=c.register_number,
        bank_name=c.bank_name,
    )


async def render_document(
    session: AsyncSession,
    settings: Settings,
    *,
    kind: str,
    values: dict,
    rows: dict | None = None,
    party_id: uuid.UUID | None = None,
    contact_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    payment: tuple[Decimal, str] | None = None,
    template_id: uuid.UUID | None = None,
    pdf: bool = True,
) -> bytes:
    """Beleg aus der Vorlage der Belegart (`ctx.add_document_kind`) als PDF/A-3.

    values: eigene Platzhalter (`object_*`, schon formatiert, z. B. mit `format_money`);
    rows: Zeilenschleifen, z. B. {"lines": [{"line_qty": "2", …}]}. Firmendaten, Kunde,
    Ansprechpartner und Bearbeiter füllt der Kern. payment=(Betrag, Verwendungszweck) setzt
    den GiroCode ein. Fehler: DocumentError (Vorlage, Kunde), PdfError (LibreOffice).
    """
    return await _render_document(
        session,
        settings,
        kind=kind,
        values=values,
        rows=rows,
        party_id=party_id,
        contact_id=contact_id,
        user_id=user_id,
        payment=payment,
        template_id=template_id,
        pdf=pdf,
    )


# ---------- Rechte ----------


def has_permission(auth: AuthContext, permission: str) -> bool:
    """Hat der angemeldete Benutzer dieses Recht (Muster wie `*` oder `parties.*` gelten)?
    Für Prüfungen innerhalb einer Route, z. B. eine Zusatzaktion mit einem Recht aus einem
    anderen Bereich (seit 0.23). Routen selbst weiter mit `require(...)` schützen."""
    return _has_permission(auth.permissions, permission)


async def user_names(session: AsyncSession, user_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, str]:
    """Anzeigenamen von Benutzern des aktuellen Mandanten, z. B. „gebucht von“ (seit 0.39).
    Benutzer ohne Zugang zum Mandanten fehlen im Ergebnis."""
    ids = {i for i in user_ids if i is not None}
    if not ids:
        return {}
    rows = await session.execute(
        select(User.id, User.display_name)
        .join(Membership, Membership.user_id == User.id)
        .where(User.id.in_(ids), Membership.tenant_id == func.auvo_current_tenant())
    )
    return dict(rows.all())


# ---------- Kundenportal ----------


@asynccontextmanager
async def portal_session(
    request: Request, tenant_id: uuid.UUID, module_id: str
) -> AsyncIterator[AsyncSession]:
    """Sitzung für eine Route des Kundenportals (seit 0.85), gebunden an den Mandanten, zu dem
    der Zugang gehört. Der Aufrufer prüft den Zugang selbst. LookupError, wenn es den Mandanten
    nicht gibt oder das Modul dort nicht aktiv ist. Im Audit-Log steht „Kundenportal“."""
    from .audit.service import Actor, set_actor
    from .tenants.models import Tenant
    from .tenants.service import set_tenant_now

    async with request.app.state.sessionmaker() as session:
        await set_tenant_now(session, tenant_id)
        tenant = await session.get(Tenant, tenant_id)
        if tenant is None or tenant.archived_at is not None:
            raise LookupError("Mandant nicht gefunden")
        if not await module_active(session, module_id):
            raise LookupError("Modul nicht aktiv")
        ip = request.client.host if request.client else None
        set_actor(session, Actor(None, "Kundenportal", ip), tenant_id)
        yield session


async def portal_tenants(request: Request, module_id: str) -> list[uuid.UUID]:
    """Mandanten, in denen das Modul aktiv ist (seit 0.86): für Portalseiten ohne Link, z. B.
    den Widerruf."""
    from .tenants.models import Tenant
    from .tenants.service import set_tenant_now

    async with request.app.state.sessionmaker() as session:
        ids = list(await session.scalars(select(Tenant.id).where(Tenant.archived_at.is_(None))))
        found = []
        for tenant_id in ids:
            await set_tenant_now(session, tenant_id)
            if await module_active(session, module_id):
                found.append(tenant_id)
        return found


# ---------- Audit-Log ----------


def record_event(
    session: AsyncSession,
    *,
    action: str,
    summary: str,
    entity_type: str | None = None,
    entity_id: object = None,
    changes: dict | None = None,
) -> None:
    """Fachliches Ereignis protokollieren (10 Jahre), z. B. "rechnungen.festgeschrieben".

    Änderungen an eigenen Tabellen protokolliert `audited(Model, AuditSpec(...))` automatisch.
    """
    record(
        session,
        tenant_id=_tenant(session),
        category="data",
        action=action,
        summary=summary,
        entity_type=entity_type,
        entity_id=entity_id,
        changes=changes,
    )


async def flow_docs(
    session: AsyncSession, auth: AuthContext, refs: Iterable[tuple[str, uuid.UUID]]
) -> list[FlowDoc]:
    """Belege aus dem Belegfluss zu `(Belegart, ID)`, nur mit Leserecht und aus aktiven Modulen
    (seit 0.76)."""
    from .modules.tenant import active_modules

    active = await active_modules(session)
    known = [r for r in refs if r[0] in _FLOW_KINDS and _FLOW_KINDS[r[0]].module in active]
    return await _load_flow(session, known, lambda p: has_permission(auth, p))
