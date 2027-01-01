"""Artikel aus Altsystemen übernehmen (z. B. Dolibarr), über `public.import_item`.

Wiederholbar: Artikel und Varianten tragen die ID aus dem Altsystem (`dolibarr_id`). Ein
zweiter Lauf aktualisiert, was sich geändert hat, und legt nichts doppelt an. Es gelten die
Prüfregeln der API (`ItemCreate`, eigene Felder); das Audit-Log schreibt der Kern.

Varianten: Merkmale und Ausprägungen werden über ihre Bezeichnung gefunden oder angelegt,
am Grundartikel als wählbare Ausprägungen (ohne Aufpreis) eingetragen. Der Preis jeder
Variante kommt fest aus dem Altsystem (`price_manual`), Aufpreise werden nicht zurückgerechnet.
"""

import re
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from auvo_erp import core_api
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from .models import LABELS, Attribute, AttributeValue, Category, Item, ItemOption
from .schemas import ItemCreate

NUMBER_RANGE = "artikel.artikel"
ENTITY = "artikel.item"
_FIELDS = (
    "kind",
    "name",
    "description",
    "unit",
    "tax_rate",
    "price_gross",
    "purchase_price_net",
    "ean",
    "notes",
)
INHERITED = ("kind", "name", "description", "unit", "tax_rate", "category_id")


@dataclass(frozen=True)
class VariantValue:
    attribute: str  # Merkmal, z. B. "Größe"
    label: str  # Ausprägung, z. B. "XL"
    code: str | None = None  # Kürzel für die Variantennummer; leer: aus der Bezeichnung


@dataclass(frozen=True)
class ImportVariant:
    dolibarr_id: int | None  # None: ohne Altsystem (z. B. aus einem Shop), erkannt an Merkmalen
    number: str
    values: Sequence[VariantValue]
    price_gross: Decimal
    ean: str | None = None
    purchase_price_net: Decimal | None = None
    archived: bool = False


@dataclass(frozen=True)
class ItemImportResult:
    item_id: uuid.UUID
    created: bool
    # Bezeichnungen der geänderten Angaben am Artikel (leer: neu oder unverändert)
    changed: list[str]
    variants_created: int = 0
    variants_changed: int = 0


def _code(label: str) -> str:
    code = re.sub(r"[^A-Za-z0-9]", "", label).upper()[:10]
    return code or "X"


def _snapshot(item: Item) -> dict[str, Any]:
    snap = {f: getattr(item, f) for f in (*_FIELDS, "number", "category_id")}
    snap["archived_at"] = item.archived_at is not None
    snap["custom"] = dict(item.custom or {})
    if item.parent_id is not None:
        snap["price_manual"] = item.price_manual
    return snap


def _diff(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    labels = {**LABELS, "archived_at": "Archiviert", "custom": "Eigene Felder"}
    changed = []
    for k in before:
        a, b = before[k], after[k]
        if isinstance(a, Decimal) and isinstance(b, Decimal):
            if a.compare(b) == 0:
                continue
        elif a == b:
            continue
        changed.append(labels.get(k, k))
    return changed


async def _number_free(session: AsyncSession, number: str, own: uuid.UUID | None) -> None:
    clash = await session.scalar(
        select(Item.name).where(Item.number == number, Item.id != (own or uuid.uuid4()))
    )
    if clash is not None:
        raise core_api.ImportRejected([f"Artikelnummer {number} ist schon vergeben ({clash})"])


async def _category(session: AsyncSession, name: str | None, kind: str) -> uuid.UUID | None:
    """Warengruppe bzw. Dienstleistungsgruppe (je Art, seit 0.9) nach Name."""
    if not name or not name.strip():
        return None
    name = name.strip()[:100]
    cat = await session.scalar(select(Category).where(Category.name == name, Category.kind == kind))
    if cat is None:
        cat = Category(name=name, kind=kind)
        session.add(cat)
        await session.flush()
    return cat.id


async def _value(session: AsyncSession, v: VariantValue, kind: str) -> AttributeValue:
    attr_name = v.attribute.strip()[:100]
    label = v.label.strip()[:100]
    if not attr_name or not label:
        raise core_api.ImportRejected(["Variante: Merkmal oder Ausprägung ohne Bezeichnung"])
    attr = await session.scalar(
        select(Attribute)
        .where(Attribute.name == attr_name, Attribute.kind == kind)
        .options(selectinload(Attribute.values))
    )
    if attr is None:
        attr = Attribute(name=attr_name, kind=kind)
        attr.values = []
        session.add(attr)
        await session.flush()
    found = next((x for x in attr.values if x.label == label), None)
    if found is not None:
        return found
    code = _code(v.code or label)
    taken = {x.code for x in attr.values}
    base, n = code, 2
    while code in taken:  # Kürzel je Merkmal eindeutig
        suffix = str(n)
        code = base[: 10 - len(suffix)] + suffix
        n += 1
    value = AttributeValue(attribute_id=attr.id, label=label, code=code, position=len(attr.values))
    attr.values.append(value)
    await session.flush()
    return value


async def import_item(
    session: AsyncSession,
    *,
    dolibarr_id: int | None,
    data: Mapping[str, Any],
    category: str | None = None,
    archived: bool = False,
    variants: Sequence[ImportVariant] = (),
) -> ItemImportResult:
    """Artikel (Grundartikel) anlegen oder aktualisieren, erkannt an `dolibarr_id`. Ohne Commit.
    Ohne `dolibarr_id` (seit 0.49, z. B. Übernahme aus einem Shop) wird immer neu angelegt.

    data: Felder wie beim Anlegen über die API (`ItemCreate`, ohne `dolibarr_id` und
    `category_id`); `number` leer → nächste Nummer aus dem Kreis „artikel.artikel“.
    category: Warengruppe (bei Leistungen Dienstleistungsgruppe) nach Name, wird bei Bedarf
    angelegt; Merkmale der Varianten ebenso je Art.
    variants: Varianten mit festem Preis, erkannt an ihrer `dolibarr_id`.

    core_api.ImportRejected: Prüfregeln verletzt oder Nummer schon vergeben.
    """
    try:
        model = ItemCreate.model_validate({**data, "dolibarr_id": dolibarr_id})
    except ValidationError as exc:
        raise core_api.ImportRejected(core_api.german_errors(exc)) from exc

    item = (
        await session.scalar(
            select(Item).where(Item.dolibarr_id == dolibarr_id).options(selectinload(Item.options))
        )
        if dolibarr_id is not None
        else None
    )
    if item is not None and item.parent_id is not None:
        raise core_api.ImportRejected(
            ["Dolibarr-ID gehört zu einer Variante, nicht zum Grundartikel"]
        )
    if model.number:
        await _number_free(session, model.number, item.id if item else None)

    custom = await _custom(session, model.custom, item.custom if item else None)
    fields = {f: getattr(model, f) for f in _FIELDS}
    fields["category_id"] = await _category(session, category, model.kind)
    archived_at = datetime.now(UTC) if archived else None

    before = None
    if item is None:
        item = Item(
            **fields,
            number=model.number or await core_api.issue_number(session, NUMBER_RANGE),
            custom=custom,
            dolibarr_id=dolibarr_id,
            archived_at=archived_at,
        )
        item.options = []
        session.add(item)
    else:
        before = _snapshot(item)
        for name, value in fields.items():
            setattr(item, name, value)
        if model.number:
            item.number = model.number
        item.custom = custom
        if archived and item.archived_at is None:
            item.archived_at = archived_at
        elif not archived:
            item.archived_at = None
    await session.flush()

    created = changed = 0
    for v in variants:
        new, diff = await _import_variant(session, item, v)
        created += new
        changed += bool(diff)

    # Varianten übernehmen die geerbten Angaben des Grundartikels
    for variant in await session.scalars(select(Item).where(Item.parent_id == item.id)):
        for name in INHERITED:
            setattr(variant, name, getattr(item, name))
    await session.flush()
    return ItemImportResult(
        item_id=item.id,
        created=before is None,
        changed=[] if before is None else _diff(before, _snapshot(item)),
        variants_created=created,
        variants_changed=changed,
    )


async def _custom(session, data: dict[str, Any], current: dict | None) -> dict[str, Any]:
    if not data and current is not None:
        return current
    try:
        return await core_api.check_custom_fields(
            session, ENTITY, data, current, creating=current is None, loc=("custom",)
        )
    except RequestValidationError as exc:  # 422 aus raise_errors: in Gründe übersetzen
        msgs = [f"Eigenes Feld, {e['loc'][-1]}: {e['msg']}" for e in exc.errors()]
        raise core_api.ImportRejected(msgs) from exc


async def _import_variant(session: AsyncSession, base: Item, v: ImportVariant) -> tuple[bool, list]:
    if not v.values:
        raise core_api.ImportRejected([f"Variante {v.number}: keine Ausprägungen"])
    values = [await _value(session, x, base.kind) for x in v.values]
    ids = sorted({x.id for x in values}, key=str)
    key = ",".join(str(i) for i in ids)
    label = " / ".join(x.label for x in values)

    known = {o.value_id for o in base.options}
    for x in values:
        if x.id not in known:
            base.options.append(ItemOption(value_id=x.id, surcharge_kind="amount", surcharge=0))
            known.add(x.id)

    variant = (
        await session.scalar(select(Item).where(Item.dolibarr_id == v.dolibarr_id))
        if v.dolibarr_id is not None
        else None
    )
    if variant is None:  # gleiche Kombination schon da (z. B. in AuVo erzeugt): übernehmen
        variant = await session.scalar(
            select(Item).where(Item.parent_id == base.id, Item.variant_key == key)
        )
    elif variant.parent_id != base.id:
        raise core_api.ImportRejected(
            [f"Variante {v.number} gehört in AuVo zu einem anderen Grundartikel"]
        )
    number = v.number.strip()[:40]
    await _number_free(session, number, variant.id if variant else None)
    try:
        checked = ItemCreate.model_validate(
            {
                "name": base.name,
                "price_gross": v.price_gross,
                "purchase_price_net": v.purchase_price_net,
                "ean": v.ean,
            }
        )
    except ValidationError as exc:
        raise core_api.ImportRejected(
            [f"Variante {number}: {m}" for m in core_api.german_errors(exc)]
        ) from exc

    before = None
    if variant is None:
        variant = Item(**{k: getattr(base, k) for k in INHERITED}, parent_id=base.id)
        session.add(variant)
    else:
        before = _snapshot(variant)
    variant.number = number
    variant.dolibarr_id = v.dolibarr_id
    variant.variant_value_ids = [x.id for x in values]
    variant.variant_key = key
    variant.variant_label = label
    variant.price_gross = checked.price_gross
    variant.price_manual = True
    variant.purchase_price_net = checked.purchase_price_net
    variant.ean = checked.ean
    if v.archived and variant.archived_at is None:
        variant.archived_at = datetime.now(UTC)
    elif not v.archived:
        variant.archived_at = None
    await session.flush()
    return before is None, [] if before is None else _diff(before, _snapshot(variant))
