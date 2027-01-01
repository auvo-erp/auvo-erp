"""Kunden aus Altsystemen übernehmen (z. B. Dolibarr), für Module über `core_api`.

Wiederholbar: Kunden und Ansprechpartner tragen die ID aus dem Altsystem (`dolibarr_id`).
Ein zweiter Lauf aktualisiert, was sich geändert hat, und legt nichts doppelt an. Es gelten
dieselben Prüfregeln wie in der API (Schemas, eigene Felder); das Audit-Log schreibt der
`before_flush`-Hook wie bei jeder Änderung.
"""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ..fields.models import FieldDefinition
from ..fields.validation import check_custom, load_definitions
from ..privacy.models import PrivacyErasure
from ..tenants.numbers import issue, party_range
from .models import PARTY_LABELS, Address, Contact, Party, PartyBankAccount, display_name_for
from .schemas import BankAccountIn, ContactIn, PartyCreate, skonto_errors

_PARTY_FIELDS = (
    "kind",
    "company_name",
    "legal_form",
    "salutation",
    "first_name",
    "last_name",
    "is_customer",
    "is_supplier",
    "is_prospect",
    "email",
    "phone",
    "website",
    "vat_id",
    "tax_number",
    "leitweg_id",
    "invoice_format",
    "payment_terms_days",
    "tags",
    "notes",
)
# Felder, die Dolibarr nicht kennt: nur beim Import aus Dateien gesetzt (`_save_party(…, full)`)
_EXTRA_FIELDS = ("invoice_email", "skonto_percent", "skonto_days", "no_marketing")
_CONTACT_FIELDS = tuple(f for f in ContactIn.model_fields if f not in ("custom", "is_primary"))
_ADDRESS_FIELDS = ("street", "street2", "postal_code", "city", "country")

_SECTIONS = {
    "contacts": "Ansprechpartner",
    "addresses": "Adresse",
    "custom": "Eigenes Feld",
    "bank_accounts": "Bankverbindungen",
}


class ImportRejected(ValueError):
    """Datensatz lässt sich nicht übernehmen; `messages` nennt die Gründe auf Deutsch."""

    def __init__(self, messages: Sequence[str]) -> None:
        self.messages = list(messages)
        super().__init__("; ".join(self.messages))


@dataclass(frozen=True)
class PartyImportResult:
    party_id: uuid.UUID
    created: bool
    # Bezeichnungen der geänderten Angaben (leer: neu angelegt oder unverändert)
    changed: list[str]
    # Hinweise, die den Kunden nicht verhindern (z. B. ungültige IBAN ausgelassen)
    warnings: list[str] = field(default_factory=list)


def _where(loc: Sequence[Any]) -> str:
    parts: list[str] = []
    for p in loc:
        if isinstance(p, int):
            parts[-1:] = [f"{parts[-1]} {p + 1}"] if parts else [str(p + 1)]
        elif p in _SECTIONS:
            parts.append(_SECTIONS[p])
        else:
            parts.append(PARTY_LABELS.get(str(p), str(p)))
    return ", ".join(parts)


def _german(e: Mapping[str, Any]) -> str:
    kind = e.get("type", "")
    ctx = e.get("ctx") or {}
    if kind == "missing":
        text = "fehlt"
    elif kind in ("string_too_long", "too_long"):
        text = f"zu lang (höchstens {ctx.get('max_length', '?')} Zeichen)"
    elif kind == "string_too_short":
        text = "darf nicht leer sein"
    elif kind == "value_error" and "email" in str(e.get("msg", "")).lower():
        text = "keine gültige E-Mail-Adresse"
    elif kind in ("value_error", "assertion_error"):
        text = str(ctx.get("error") or e.get("msg", "ungültig"))
    elif kind == "string_pattern_mismatch":
        text = "ungültiges Format"
    elif kind == "literal_error":
        text = f"unbekannter Wert (erlaubt: {ctx.get('expected', '')})"
    elif kind.startswith(("greater", "less")):
        text = "außerhalb des erlaubten Bereichs"
    else:
        text = "ungültige Angabe"
    where = _where(e.get("loc", ()))
    return f"{where}: {text}" if where else text


def german_errors(exc: ValidationError) -> list[str]:
    return [_german(e) for e in exc.errors(include_url=False)]


def _custom_errors(errors: list[tuple[tuple, str]]) -> list[str]:
    return [f"{_where(loc)}: {msg}" for loc, msg in errors]


def _snapshot(party: Party) -> dict[str, Any]:
    snap: dict[str, Any] = {
        f: getattr(party, f) for f in (*_PARTY_FIELDS, *_EXTRA_FIELDS, "number")
    }
    snap["archived_at"] = party.archived_at is not None
    snap["custom"] = dict(party.custom or {})
    snap["contacts"] = sorted(
        (
            (c.dolibarr_id or 0, *(getattr(c, f) for f in _CONTACT_FIELDS), repr(c.custom))
            for c in party.contacts
        ),
        key=repr,
    )
    snap["bank_accounts"] = sorted((b.iban, b.bic, b.holder) for b in party.bank_accounts)
    snap["addresses"] = sorted(
        (
            (a.kind, a.is_default, *(getattr(a, f) for f in _ADDRESS_FIELDS))
            for a in party.addresses
        ),
        key=repr,
    )
    return snap


def _diff(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    labels = {**PARTY_LABELS, **_SECTIONS, "archived_at": "Archiviert", "custom": "Eigene Felder"}
    return [labels.get(k, k) for k in before if before[k] != after[k]]


async def dolibarr_party_ids(session: AsyncSession) -> dict[int, uuid.UUID]:
    """Zuordnung Dolibarr-ID → Kunde im aktuellen Mandanten."""
    rows = await session.execute(
        select(Party.dolibarr_id, Party.id).where(Party.dolibarr_id.is_not(None))
    )
    return {d: i for d, i in rows.all()}


async def import_party(
    session: AsyncSession,
    *,
    dolibarr_id: int,
    data: Mapping[str, Any],
    contacts: Sequence[Mapping[str, Any]] = (),
    archived: bool = False,
    bank_accounts: Sequence[Mapping[str, Any]] = (),
) -> PartyImportResult:
    """Kunden anlegen oder aktualisieren, erkannt an `dolibarr_id`. Ohne Commit.

    data: Felder wie beim Anlegen über die API (`PartyCreate`, mit `addresses` und
    `custom`, ohne `contacts`); `number` leer → nächste Nummer aus dem Kreis „party“.
    contacts: Ansprechpartner wie `ContactIn`, jeweils mit `dolibarr_id`.
    bank_accounts: Bankverbindungen wie `BankAccountIn` (`iban`, `bic`, `holder`, `note`);
    erkannt an der IBAN, fehlende werden ergänzt, BIC und Inhaber aktualisiert, keine gelöscht.
    Ungültige werden ausgelassen und in `warnings` genannt (seit 0.22).

    Beim Aktualisieren gilt: Felder werden überschrieben, eigene Felder je Schlüssel
    übernommen, je Adressart wird die Standardadresse angepasst (sonst neu angelegt),
    Ansprechpartner werden an ihrer `dolibarr_id` erkannt. Was es im Altsystem nicht mehr
    gibt, bleibt stehen (in AuVo ergänzte Ansprechpartner und Adressen gehen nicht verloren).

    ImportRejected: Prüfregeln verletzt oder Kundennummer schon vergeben.
    """
    return await _save_party(
        session,
        dolibarr_id=dolibarr_id,
        data=data,
        contacts=contacts,
        archived=archived,
        bank_accounts=bank_accounts,
    )


async def create_party(
    session: AsyncSession,
    *,
    data: Mapping[str, Any],
    contacts: Sequence[Mapping[str, Any]] = (),
    bank_accounts: Sequence[Mapping[str, Any]] = (),
) -> PartyImportResult:
    """Neuen Kunden oder Lieferanten anlegen (seit 0.30), z. B. aus einer erkannten Rechnung.
    Ohne Commit. Wie `import_party`, aber ohne Altsystem: legt immer neu an, Ansprechpartner
    ohne `dolibarr_id`. Ob es den Partner schon gibt, prüft der Aufrufer vorher (z. B. mit
    `find_parties`). Lieferanten bekommen ihre Nummer aus dem Kreis „supplier“.

    ImportRejected: Prüfregeln verletzt (deutsche Gründe in `messages`).
    """
    return await _save_party(
        session, dolibarr_id=None, data=data, contacts=contacts, bank_accounts=bank_accounts
    )


def _overlay(target: Any, fields: Sequence[str], values: Mapping[str, Any]) -> dict[str, Any]:
    """Vorhandene Werte, überschrieben mit den neuen (nichts wird geleert)."""
    return {**({f: getattr(target, f) for f in fields} if target is not None else {}), **values}


def _same_contact(party: Party, values: Mapping[str, Any]) -> Contact | None:
    """Vorhandener Ansprechpartner mit gleicher Mail oder gleichem Namen."""

    def low(v: str | None) -> str:
        return (v or "").strip().casefold()

    email, last = low(values.get("email")), low(values.get("last_name"))
    first = low(values.get("first_name"))
    if email and (hit := next((c for c in party.contacts if low(c.email) == email), None)):
        return hit
    return next(
        (
            c
            for c in party.contacts
            if last
            and low(c.last_name) == last
            and low(c.first_name) == first
            and not (email and c.email)
        ),
        None,
    )


async def save_table_party(
    session: AsyncSession,
    party: Party | None,
    *,
    data: Mapping[str, Any],
    addresses: Sequence[Mapping[str, Any]] = (),
    contacts: Sequence[Mapping[str, Any]] = (),
    bank_accounts: Sequence[Mapping[str, Any]] = (),
    definitions: tuple[list[FieldDefinition], list[FieldDefinition]] | None = None,
) -> PartyImportResult:
    """Partner aus einer Tabelle anlegen (party None) oder ergänzen (seit 0.92). Ohne Commit.

    Beim Ergänzen zählen nur die Angaben in `data`, `addresses` und `contacts`; was dort fehlt,
    bleibt. `party` braucht geladene Ansprechpartner, Adressen und Bankverbindungen.
    definitions: eigene Felder für Partner und Ansprechpartner, einmal je Lauf geladen.
    """
    if party is None:
        merged, full, matched = dict(data), list(addresses), [None] * len(contacts)
    else:
        merged = _overlay(party, (*_PARTY_FIELDS, *_EXTRA_FIELDS), data)
        full = [_overlay(_address_of(party, a["kind"]), _ADDRESS_FIELDS, a) for a in addresses]
        matched = [_same_contact(party, c) for c in contacts]
        contacts = [
            _overlay(old, _CONTACT_FIELDS, c) for old, c in zip(matched, contacts, strict=True)
        ]
    return await _save_party(
        session,
        dolibarr_id=None,
        data={**merged, "addresses": full},
        contacts=contacts,
        archived=party is not None and party.archived_at is not None,
        bank_accounts=bank_accounts,
        existing=party,
        matched=matched,
        full=True,
        definitions=definitions,
    )


def _address_of(party: Party, kind: str) -> Address | None:
    """Standardadresse dieser Art, sonst die erste."""
    same = [a for a in party.addresses if a.kind == kind]
    return next((a for a in same if a.is_default), same[0] if same else None)


async def _save_party(
    session: AsyncSession,
    *,
    dolibarr_id: int | None,
    data: Mapping[str, Any],
    contacts: Sequence[Mapping[str, Any]] = (),
    archived: bool = False,
    bank_accounts: Sequence[Mapping[str, Any]] = (),
    existing: Party | None = None,
    matched: Sequence[Contact | None] | None = None,
    full: bool = False,
    definitions: tuple[list[FieldDefinition], list[FieldDefinition]] | None = None,
) -> PartyImportResult:
    """Gemeinsamer Teil: ohne `dolibarr_id` und ohne `existing` immer neu anlegen.
    matched: zu jedem Ansprechpartner der vorhandene (sonst erkannt an der `dolibarr_id`)."""
    contact_ids: list[int | None] = []
    contact_data: list[dict[str, Any]] = []
    for c in contacts:
        values = dict(c)
        cid = values.pop("dolibarr_id", None)
        if dolibarr_id is not None and not isinstance(cid, int):
            raise ImportRejected(["Ansprechpartner ohne Dolibarr-ID"])
        contact_ids.append(cid)
        contact_data.append(values)
    try:
        model = PartyCreate.model_validate({**data, "contacts": contact_data})
    except ValidationError as exc:
        raise ImportRejected(german_errors(exc)) from exc
    if full and (
        problems := skonto_errors(model.skonto_percent, model.skonto_days, model.payment_terms_days)
    ):
        raise ImportRejected([msg for _, msg in problems])

    party = (
        existing
        if dolibarr_id is None  # neu anlegen (== None hieße: alle ohne Dolibarr-ID)
        else await session.scalar(
            select(Party)
            .where(Party.dolibarr_id == dolibarr_id)
            .options(
                selectinload(Party.contacts),
                selectinload(Party.addresses),
                selectinload(Party.bank_accounts),
            )
        )
    )
    if party is not None and party.locked_at is not None:
        raise ImportRejected(["Kunde ist gesperrt (Datenschutz) und bleibt unverändert"])
    if party is None and dolibarr_id is not None:
        erased = await session.scalar(
            select(PrivacyErasure.id)
            .where(PrivacyErasure.dolibarr_id == dolibarr_id, PrivacyErasure.kind == "deleted")
            .limit(1)
        )
        if erased is not None:
            raise ImportRejected(["Kunde wurde gelöscht (Datenschutz) und wird nicht neu angelegt"])
    if model.number:
        clash = await session.scalar(
            select(Party.display_name).where(
                Party.number == model.number,
                Party.id != (party.id if party else uuid.uuid4()),
            )
        )
        if clash is not None:
            raise ImportRejected([f"Kundennummer {model.number} ist schon vergeben ({clash})"])

    if definitions is not None:
        party_defs, contact_defs = definitions
    else:
        party_defs = await load_definitions(session, "party")
        contact_defs = await load_definitions(session, "contact") if model.contacts else []
    errors: list[tuple[tuple, str]] = []
    creating = party is None
    if matched is None:
        known = {c.dolibarr_id: c for c in party.contacts if c.dolibarr_id} if party else {}
        matched = [known.get(cid) for cid in contact_ids]

    custom = check_custom(
        party_defs,
        model.custom,
        None if creating else party.custom,
        creating=creating,
        loc=("custom",),
        errors=errors,
    )
    contact_customs = []
    for i, (old, c) in enumerate(zip(matched, model.contacts, strict=True)):
        contact_customs.append(
            check_custom(
                contact_defs,
                c.custom,
                old.custom if old else None,
                creating=old is None,
                loc=("contacts", i, "custom"),
                errors=errors,
            )
        )
    if errors:
        raise ImportRejected(_custom_errors(errors))

    names = (*_PARTY_FIELDS, *_EXTRA_FIELDS) if full else _PARTY_FIELDS
    fields = {f: getattr(model, f) for f in names}
    archived_at = datetime.now(UTC) if archived else None

    if party is None:
        party = Party(
            **fields,
            number=model.number or await issue(session, party_range(model.is_supplier)),
            custom=custom,
            dolibarr_id=dolibarr_id,
            archived_at=archived_at,
            display_name=display_name_for(
                model.kind, model.company_name, model.first_name, model.last_name
            ),
        )
        party.contacts = []
        party.addresses = []
        party.bank_accounts = []
        session.add(party)
        before = None
    else:
        before = _snapshot(party)
        for name, value in fields.items():
            setattr(party, name, value)
        if model.number:
            party.number = model.number
        party.custom = custom
        if archived and party.archived_at is None:
            party.archived_at = archived_at
        elif not archived:
            party.archived_at = None
        party.display_name = display_name_for(
            party.kind, party.company_name, party.first_name, party.last_name
        )

    for a in model.addresses:
        target = _address_of(party, a.kind)
        if target is None:
            party.addresses.append(Address(**a.model_dump(exclude={"is_default"}), is_default=True))
        else:
            for name in _ADDRESS_FIELDS:
                setattr(target, name, getattr(a, name))

    for cid, target, c, ccustom in zip(
        contact_ids, matched, model.contacts, contact_customs, strict=True
    ):
        if target is None:
            target = Contact(dolibarr_id=cid, is_primary=False)
            party.contacts.append(target)
        for name in _CONTACT_FIELDS:
            setattr(target, name, getattr(c, name))
        target.custom = ccustom
        if c.is_primary:
            for other in party.contacts:
                other.is_primary = other is target
    if party.contacts and not any(c.is_primary for c in party.contacts):
        party.contacts[0].is_primary = True

    warnings: list[str] = []
    for i, raw in enumerate(bank_accounts):
        try:
            account = BankAccountIn.model_validate(raw)
        except ValidationError as exc:
            reasons = ", ".join(
                str(e.get("msg", "")).removeprefix("Value error, ") for e in exc.errors()
            )
            warnings.append(f"Bankverbindung {i + 1} ausgelassen: {reasons}")
            continue
        target = next((b for b in party.bank_accounts if b.iban == account.iban), None)
        if target is None:
            party.bank_accounts.append(PartyBankAccount(**account.model_dump()))
            continue
        for name in ("bic", "holder"):
            value = getattr(account, name)
            if value is not None:
                setattr(target, name, value)

    await session.flush()
    changed = [] if before is None else _diff(before, _snapshot(party))
    return PartyImportResult(
        party_id=party.id, created=before is None, changed=changed, warnings=warnings
    )
