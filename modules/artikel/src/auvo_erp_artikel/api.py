"""REST-API für Artikel: /api/artikel/…"""

import itertools
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from urllib.parse import quote
from zoneinfo import ZoneInfo

from auvo_erp import core_api
from fastapi import APIRouter, File, HTTPException, Query, Request, Response, UploadFile, status
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from . import accounts, pricing
from .models import (
    Attribute,
    AttributeValue,
    Category,
    Item,
    ItemImage,
    ItemOption,
    Manufacturer,
    PriceTier,
    SupplierItem,
)
from .schemas import (
    AccountHit,
    AttributeIn,
    AttributeOut,
    AttributePatch,
    CategoryIn,
    CategoryOut,
    CategoryPatch,
    GenerateResult,
    ImageOut,
    ItemCreate,
    ItemKind,
    ItemList,
    ItemListItem,
    ItemOut,
    ItemPatch,
    ManufacturerIn,
    ManufacturerOut,
    ManufacturerPatch,
    OptionIn,
    PriceOut,
    Quantity,
    SupplierItemIn,
    SupplierItemOut,
    SupplierItemPatch,
    TierIn,
    ValueIn,
    ValueOut,
    ValuePatch,
    VariantOut,
)
from .search import matches, with_variants

ENTITY = "artikel.item"
NUMBER_RANGE = "artikel.artikel"
READ = [core_api.require("artikel.read")]
WRITE = [core_api.require("artikel.write")]
# Felder, die Varianten vom Grundartikel übernehmen
INHERITED = (
    "kind",
    "name",
    "description",
    "unit",
    "tax_rate",
    "category_id",
    "purchase_account",
    "manufacturer_id",
    "msrp_gross",
    "material",
    "print_details",
)
MAX_VARIANTS = 500
MAX_IMAGES = 12
IMAGE_MAX_MB = 10
IMAGE_EXT = {"image/png": "png", "image/jpeg": "jpg"}

router = APIRouter(tags=["Artikel"])

Sort = Literal["name", "-name", "number", "-number", "price", "-price", "created", "-created"]


def _now() -> datetime:
    return datetime.now(UTC)


def _today() -> date:
    return datetime.now(ZoneInfo("Europe/Berlin")).date()


def _not_found(what: str = "Artikel") -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, f"{what} nicht gefunden")


CONFLICTS = {
    "uq_artikel_items_number": "Artikelnummer ist bereits vergeben",
    "uq_artikel_items_dolibarr_id": "Dolibarr-ID ist bereits einem Artikel zugeordnet",
    "uq_artikel_items_variant": "Diese Variante gibt es schon",
    "uq_artikel_categories_name": "Gruppe gibt es schon",
    "uq_artikel_manufacturers_name": "Hersteller gibt es schon",
    "uq_artikel_attributes_name": "Merkmal gibt es schon",
    "uq_artikel_attribute_values_code": "Kürzel ist bei diesem Merkmal schon vergeben",
    "uq_artikel_price_tiers_qty": "Jede Mindestmenge nur einmal",
    "artikel_item_options_value_id_fkey": "Ausprägung wird noch von Artikeln verwendet",
    "uq_artikel_supplier_items_item": "Dieser Lieferant ist beim Artikel schon eingetragen",
    "uq_artikel_supplier_items_number": (
        "Diese Artikelnummer des Lieferanten gehört schon zu einem anderen Artikel"
    ),
}


async def _commit(session) -> None:
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        text = str(exc.orig)
        for name, message in CONFLICTS.items():
            if name in text:
                raise HTTPException(status.HTTP_409_CONFLICT, message) from exc
        raise HTTPException(status.HTTP_409_CONFLICT, "Datenkonflikt beim Speichern") from exc


# ---------- Hersteller (seit 0.55) ----------


@router.get("/manufacturers", response_model=list[ManufacturerOut], dependencies=READ)
async def list_manufacturers(
    session: core_api.Session, archived: bool = False
) -> list[Manufacturer]:
    stmt = select(Manufacturer).order_by(func.lower(Manufacturer.name))
    if not archived:
        stmt = stmt.where(Manufacturer.archived_at.is_(None))
    return list(await session.scalars(stmt))


@router.post("/manufacturers", response_model=ManufacturerOut, status_code=201, dependencies=WRITE)
async def create_manufacturer(data: ManufacturerIn, session: core_api.Session) -> Manufacturer:
    manufacturer = Manufacturer(name=data.name.strip())
    session.add(manufacturer)
    await _commit(session)
    return manufacturer


@router.patch(
    "/manufacturers/{manufacturer_id}", response_model=ManufacturerOut, dependencies=WRITE
)
async def update_manufacturer(
    manufacturer_id: uuid.UUID, data: ManufacturerPatch, session: core_api.Session
) -> Manufacturer:
    manufacturer = await session.get(Manufacturer, manufacturer_id)
    if manufacturer is None:
        raise _not_found("Hersteller")
    if data.name is not None:
        manufacturer.name = data.name.strip()
    if data.archived is not None:
        manufacturer.archived_at = _now() if data.archived else None
    await _commit(session)
    await session.refresh(manufacturer)
    return manufacturer


async def _check_manufacturer(session, manufacturer_id: uuid.UUID | None) -> None:
    if manufacturer_id is not None and await session.get(Manufacturer, manufacturer_id) is None:
        core_api.raise_errors([(("body", "manufacturer_id"), "Hersteller nicht gefunden")])


# ---------- Warengruppen ----------


@router.get("/categories", response_model=list[CategoryOut], dependencies=READ)
async def list_categories(
    session: core_api.Session, archived: bool = False, kind: ItemKind | None = None
) -> list[Category]:
    """Warengruppen (`kind=product`) bzw. Dienstleistungsgruppen (`service`), ohne Angabe alle."""
    stmt = select(Category).order_by(Category.name)
    if kind:
        stmt = stmt.where(Category.kind == kind)
    if not archived:
        stmt = stmt.where(Category.archived_at.is_(None))
    return list(await session.scalars(stmt))


@router.post("/categories", response_model=CategoryOut, status_code=201, dependencies=WRITE)
async def create_category(data: CategoryIn, session: core_api.Session) -> Category:
    category = Category(name=data.name, kind=data.kind)
    session.add(category)
    await _commit(session)
    return category


@router.patch("/categories/{category_id}", response_model=CategoryOut, dependencies=WRITE)
async def update_category(
    category_id: uuid.UUID, data: CategoryPatch, session: core_api.Session
) -> Category:
    category = await session.get(Category, category_id)
    if category is None:
        raise _not_found("Warengruppe")
    if data.name is not None:
        category.name = data.name
    if data.archived is not None:
        category.archived_at = _now() if data.archived else None
    await _commit(session)
    await session.refresh(category)
    return category


# ---------- Merkmale und Ausprägungen ----------


async def _attribute(session, attribute_id: uuid.UUID) -> Attribute:
    attribute = await session.scalar(
        select(Attribute)
        .where(Attribute.id == attribute_id)
        .options(selectinload(Attribute.values))
        .execution_options(populate_existing=True)
    )
    if attribute is None:
        raise _not_found("Merkmal")
    return attribute


@router.get("/attributes", response_model=list[AttributeOut], dependencies=READ)
async def list_attributes(
    session: core_api.Session, archived: bool = False, kind: ItemKind | None = None
) -> list[Attribute]:
    """Merkmale für Produkte (`kind=product`) bzw. Leistungen (`service`), ohne Angabe alle."""
    stmt = (
        select(Attribute)
        .options(selectinload(Attribute.values))
        .order_by(Attribute.position, Attribute.name)
    )
    if kind:
        stmt = stmt.where(Attribute.kind == kind)
    if not archived:
        stmt = stmt.where(Attribute.archived_at.is_(None))
    return list(await session.scalars(stmt))


@router.post("/attributes", response_model=AttributeOut, status_code=201, dependencies=WRITE)
async def create_attribute(data: AttributeIn, session: core_api.Session) -> Attribute:
    codes = [v.code for v in data.values]
    if len(set(codes)) != len(codes):
        core_api.raise_errors([(("body", "values"), "Jedes Kürzel nur einmal")])
    attribute = Attribute(
        name=data.name,
        kind=data.kind,
        position=data.position,
        values=[AttributeValue(**v.model_dump()) for v in data.values],
    )
    session.add(attribute)
    await _commit(session)
    return await _attribute(session, attribute.id)


@router.patch("/attributes/{attribute_id}", response_model=AttributeOut, dependencies=WRITE)
async def update_attribute(
    attribute_id: uuid.UUID, data: AttributePatch, session: core_api.Session
) -> Attribute:
    attribute = await _attribute(session, attribute_id)
    changes = data.model_dump(exclude_unset=True)
    if (archived := changes.pop("archived", None)) is not None:
        attribute.archived_at = _now() if archived else None
    for key, value in changes.items():
        if value is not None:
            setattr(attribute, key, value)
    await _commit(session)
    return await _attribute(session, attribute_id)


@router.post(
    "/attributes/{attribute_id}/values",
    response_model=ValueOut,
    status_code=201,
    dependencies=WRITE,
)
async def add_value(
    attribute_id: uuid.UUID, data: ValueIn, session: core_api.Session
) -> AttributeValue:
    await _attribute(session, attribute_id)
    value = AttributeValue(**data.model_dump(), attribute_id=attribute_id)
    session.add(value)
    await _commit(session)
    return value


@router.patch("/values/{value_id}", response_model=ValueOut, dependencies=WRITE)
async def update_value(
    value_id: uuid.UUID, data: ValuePatch, session: core_api.Session
) -> AttributeValue:
    """Bezeichnung und Kürzel ändern bestehende Varianten nicht (Nummern bleiben stabil)."""
    value = await session.get(AttributeValue, value_id)
    if value is None:
        raise _not_found("Ausprägung")
    changes = data.model_dump(exclude_unset=True)
    if (archived := changes.pop("archived", None)) is not None:
        value.archived_at = _now() if archived else None
    for key, v in changes.items():
        if v is not None:
            setattr(value, key, v)
    await _commit(session)
    await session.refresh(value)
    return value


# ---------- Artikel ----------


async def _load(session, item_id: uuid.UUID) -> Item:
    item = await session.scalar(
        select(Item)
        .where(Item.id == item_id)
        .options(selectinload(Item.tiers), selectinload(Item.options), selectinload(Item.images))
        .execution_options(populate_existing=True)
    )
    if item is None:
        raise _not_found()
    return item


async def _variants(session, parent_id: uuid.UUID) -> list[Item]:
    return list(
        await session.scalars(
            select(Item)
            .where(Item.parent_id == parent_id)
            .order_by(Item.number)
            .execution_options(populate_existing=True)
        )
    )


async def _check_account(session, number: str | None) -> None:
    if error := await accounts.check(session, number):
        core_api.raise_errors([(("body", "purchase_account"), error)])


@router.get("/accounts", response_model=list[AccountHit], dependencies=READ)
async def list_accounts(session: core_api.Session) -> list[AccountHit]:
    """Konten zur Auswahl des Einkaufskontos (auch ausgeblendete, damit gespeicherte Werte
    angezeigt werden); leer ohne das Modul Buchhaltung."""
    kt = await accounts.konten(session)
    if kt is None:
        return []
    return [
        AccountHit(number=a.number, label=a.label, group=a.group, hidden=a.hidden)
        for a in await kt.accounts(session, include_hidden=True)
    ]


async def _out(session, item: Item) -> ItemOut:
    out = ItemOut.model_validate(item)
    if item.parent_id is None:
        out.variants = [VariantOut.model_validate(v) for v in await _variants(session, item.id)]
    else:
        out.parent_number = await session.scalar(
            select(Item.number).where(Item.id == item.parent_id)
        )
    return out


def _surcharges(options: list[ItemOption], value_ids) -> list[pricing.Surcharge]:
    wanted = set(value_ids or ())
    return [
        pricing.Surcharge(o.surcharge_kind, o.surcharge) for o in options if o.value_id in wanted
    ]


async def _reprice_variants(session, base: Item) -> None:
    """Preise der Varianten ohne Preis von Hand aus Grundpreis und Aufpreisen neu setzen."""
    for variant in await _variants(session, base.id):
        if not variant.price_manual:
            variant.price_gross = pricing.with_surcharges(
                base.price_gross, _surcharges(base.options, variant.variant_value_ids)
            )


GROUP_NOUN = {"product": "Warengruppe", "service": "Dienstleistungsgruppe"}


async def _check_category(
    session, category_id: uuid.UUID | None, kind: str, field: str = "category_id"
) -> None:
    """Gruppe muss zur Art des Artikels passen (Warengruppe für Produkte, Dienstleistungsgruppe
    für Leistungen, seit 0.9)."""
    if category_id is None:
        return
    category = await session.get(Category, category_id)
    if category is None:
        core_api.raise_errors([(("body", "category_id"), "Gruppe nicht gefunden")])
    if category.kind != kind:
        core_api.raise_errors(
            [
                (
                    (("body", field)),
                    f"Bitte eine {GROUP_NOUN[kind]} wählen, „{category.name}“ ist eine"
                    f" {GROUP_NOUN[category.kind]}",
                )
            ]
        )


async def _option_kinds(session, value_ids) -> set[str]:
    """Arten der Merkmale, zu denen die Ausprägungen gehören."""
    if not value_ids:
        return set()
    rows = await session.scalars(
        select(Attribute.kind)
        .join(AttributeValue, AttributeValue.attribute_id == Attribute.id)
        .where(AttributeValue.id.in_(list(value_ids)))
    )
    return set(rows)


@router.get("/items", response_model=ItemList, dependencies=READ)
async def list_items(
    session: core_api.Session,
    q: str | None = Query(None, description="Suche in Nummer, Bezeichnung, EAN, eigenen Feldern"),
    kind: Literal["product", "service"] | None = None,
    category_id: uuid.UUID | None = None,
    manufacturer_id: uuid.UUID | None = None,
    archived: bool = False,
    variants: bool = Query(False, description="Varianten als eigene Zeilen (z. B. für Belege)"),
    sort: Sort = "name",
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> ItemList:
    conditions = [Item.archived_at.is_not(None) if archived else Item.archived_at.is_(None)]
    if not variants:
        conditions.append(Item.parent_id.is_(None))
    if kind:
        conditions.append(Item.kind == kind)
    if category_id:
        conditions.append(Item.category_id == category_id)
    if manufacturer_id:
        conditions.append(Item.manufacturer_id == manufacturer_id)
    if q and q.strip():
        match = await matches(session, q)
        conditions.append(match if variants else with_variants(match))

    total = await session.scalar(select(func.count()).select_from(Item).where(*conditions))
    order = {
        "name": Item.name.asc(),
        "-name": Item.name.desc(),
        "number": Item.number.asc(),
        "-number": Item.number.desc(),
        "price": Item.price_gross.asc(),
        "-price": Item.price_gross.desc(),
        "created": Item.created_at.asc(),
        "-created": Item.created_at.desc(),
    }[sort]
    child = Item.__table__.alias("child")
    variant_count = (
        select(func.count())
        .where(child.c.parent_id == Item.id, child.c.archived_at.is_(None))
        .scalar_subquery()
    )
    image = (
        select(ItemImage.id)
        .where(ItemImage.item_id == func.coalesce(Item.parent_id, Item.id))
        .order_by(ItemImage.position, ItemImage.created_at)
        .limit(1)
        .scalar_subquery()
    )
    # eigenes Bild der Variante vor dem des Grundartikels
    own_image = (
        select(ItemImage.id)
        .where(ItemImage.item_id == Item.id)
        .order_by(ItemImage.position, ItemImage.created_at)
        .limit(1)
        .scalar_subquery()
    )
    rows = await session.execute(
        select(Item, variant_count, func.coalesce(own_image, image))
        .where(*conditions)
        .order_by(order, Item.id)
        .limit(limit)
        .offset(offset)
    )
    items = []
    for item, count, image_id in rows.all():
        entry = ItemListItem.model_validate(item)
        entry.variant_count, entry.image_id = count or 0, image_id
        items.append(entry)
    return ItemList(items=items, total=total or 0, limit=limit, offset=offset)


@router.post("/items", response_model=ItemOut, status_code=201, dependencies=WRITE)
async def create_item(data: ItemCreate, session: core_api.Session) -> ItemOut:
    item = await new_item(session, data)
    await _commit(session)
    return await _out(session, await _load(session, item.id))


async def new_item(session, data: ItemCreate) -> Item:
    """Artikel prüfen und anlegen, ohne Commit (auch für den Import aus Dateien)."""
    custom = await core_api.check_custom_fields(session, ENTITY, data.custom, creating=True)
    await _check_category(session, data.category_id, data.kind)
    await _check_manufacturer(session, data.manufacturer_id)
    await _check_account(session, data.purchase_account)
    fields = data.model_dump(exclude={"number", "custom"})
    if data.kind == "service":
        # Leistungen weder bestellen noch verarbeiten, wenn der Aufrufer nichts gesetzt hat
        for flag in ("can_order", "can_process"):
            if flag not in data.model_fields_set:
                fields[flag] = False
    item = Item(
        **fields,
        number=data.number or await core_api.issue_number(session, NUMBER_RANGE),
        custom=custom,
    )
    session.add(item)
    return item


@router.get("/items/{item_id}", response_model=ItemOut, dependencies=READ)
async def get_item(item_id: uuid.UUID, session: core_api.Session) -> ItemOut:
    return await _out(session, await _load(session, item_id))


VARIANT_FIELDS = {
    "number",
    "price_gross",
    "price_manual",
    "purchase_price_net",
    "ean",
    "notes",
    "archived",
    "custom",
    "dolibarr_id",
}


@router.patch("/items/{item_id}", response_model=ItemOut, dependencies=WRITE)
async def update_item(item_id: uuid.UUID, data: ItemPatch, session: core_api.Session) -> ItemOut:
    await apply_patch(session, await _load(session, item_id), data)
    await _commit(session)
    return await _out(session, await _load(session, item_id))


async def apply_patch(session, item: Item, data: ItemPatch) -> None:
    """Änderungen an einem mit `_load` geladenen Artikel prüfen und setzen, ohne Commit."""
    changes = data.model_dump(exclude_unset=True)
    is_variant = item.parent_id is not None

    if is_variant and (inherited := sorted(changes.keys() - VARIANT_FIELDS)):
        core_api.raise_errors(
            [(("body", k), "Bei Varianten am Grundartikel ändern") for k in inherited]
        )
    if not is_variant and "price_manual" in changes:
        core_api.raise_errors([(("body", "price_manual"), "Nur bei Varianten")])
    for key in ("number", "kind", "name", "unit", "tax_rate", "price_gross", "price_manual"):
        if key in changes and changes[key] is None:
            core_api.raise_errors([(("body", key), "Darf nicht leer sein")])

    if (custom := changes.pop("custom", None)) is not None:
        item.custom = await core_api.check_custom_fields(
            session, ENTITY, custom, item.custom, creating=False
        )
    if (archived := changes.pop("archived", None)) is not None:
        item.archived_at = _now() if archived else None
    if "category_id" in changes or "kind" in changes:
        kind = changes.get("kind", item.kind)
        category_id = changes.get("category_id", item.category_id)
        await _check_category(
            session, category_id, kind, "category_id" if "category_id" in changes else "kind"
        )
    if changes.get("kind", item.kind) != item.kind and (
        await _option_kinds(session, [o.value_id for o in item.options]) - {changes["kind"]}
    ):
        core_api.raise_errors(
            [(("body", "kind"), "Der Artikel hat Varianten mit Merkmalen der bisherigen Art")]
        )
    if changes.get("purchase_account") is not None:
        await _check_account(session, changes["purchase_account"])
    if changes.get("manufacturer_id") is not None:
        await _check_manufacturer(session, changes["manufacturer_id"])

    if is_variant:
        if "price_gross" in changes:
            item.price_manual = True
        if changes.pop("price_manual", None) is False and "price_gross" not in changes:
            item.price_manual = False
            parent = await _load(session, item.parent_id)
            item.price_gross = pricing.with_surcharges(
                parent.price_gross, _surcharges(parent.options, item.variant_value_ids)
            )

    if "purchase_price_net" in changes and changes["purchase_price_net"] != item.purchase_price_net:
        item.purchase_price_date = _today() if changes["purchase_price_net"] is not None else None
    for key, value in changes.items():
        setattr(item, key, value)

    if not is_variant:
        inherited_changes = {k: changes[k] for k in INHERITED if k in changes}
        if inherited_changes:
            await session.execute(
                update(Item).where(Item.parent_id == item.id).values(**inherited_changes)
            )
        if "price_gross" in changes:
            await session.flush()
            await _reprice_variants(session, item)


# ---------- Staffelpreise ----------


@router.put("/items/{item_id}/tiers", response_model=ItemOut, dependencies=WRITE)
async def put_tiers(item_id: uuid.UUID, data: list[TierIn], session: core_api.Session) -> ItemOut:
    """Staffeln ersetzen. Nur am Grundartikel; die Menge zählt über alle Varianten."""
    item = await _load(session, item_id)
    if item.parent_id is not None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Staffeln am Grundartikel")
    errors = []
    seen: set[Decimal] = set()
    for i, t in enumerate(data):
        if t.min_qty <= 1:
            errors.append((("body", i, "min_qty"), "Staffel ab einer Menge größer als 1"))
        if t.min_qty in seen:
            errors.append((("body", i, "min_qty"), "Jede Mindestmenge nur einmal"))
        seen.add(t.min_qty)
    if len(data) > 20:
        errors.append((("body",), "Höchstens 20 Staffeln"))
    core_api.raise_errors(errors)
    item.tiers.clear()
    await session.flush()
    for t in sorted(data, key=lambda t: t.min_qty):
        item.tiers.append(PriceTier(min_qty=t.min_qty, price_gross=t.price_gross))
    await _commit(session)
    return await _out(session, await _load(session, item_id))


# ---------- Varianten ----------


@router.put("/items/{item_id}/options", response_model=ItemOut, dependencies=WRITE)
async def put_options(
    item_id: uuid.UUID, data: list[OptionIn], session: core_api.Session
) -> ItemOut:
    """Ausprägungen für Varianten mit Aufpreisen festlegen; Preise der Varianten folgen."""
    item = await _load(session, item_id)
    if item.parent_id is not None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Varianten am Grundartikel")
    ids = [o.value_id for o in data]
    if len(set(ids)) != len(ids):
        core_api.raise_errors([(("body",), "Jede Ausprägung nur einmal")])
    found = dict(
        (
            await session.execute(
                select(AttributeValue.id, Attribute.kind)
                .join(Attribute, Attribute.id == AttributeValue.attribute_id)
                .where(AttributeValue.id.in_(ids))
            )
        ).all()
    )
    core_api.raise_errors(
        [
            (("body", i, "value_id"), "Ausprägung nicht gefunden")
            for i, o in enumerate(data)
            if o.value_id not in found
        ]
        + [
            (("body", i, "value_id"), "Merkmal gehört zu einer anderen Art")
            for i, o in enumerate(data)
            if o.value_id in found and found[o.value_id] != item.kind
        ]
    )
    existing = {o.value_id: o for o in item.options}
    for o in data:
        if o.value_id in existing:
            option = existing.pop(o.value_id)
            option.surcharge_kind, option.surcharge = o.surcharge_kind, o.surcharge
        else:
            item.options.append(ItemOption(**o.model_dump()))
    for option in existing.values():
        item.options.remove(option)
    await session.flush()
    await _reprice_variants(session, item)
    await _commit(session)
    return await _out(session, await _load(session, item_id))


@router.post(
    "/items/{item_id}/variants/generate", response_model=GenerateResult, dependencies=WRITE
)
async def generate_variants(item_id: uuid.UUID, session: core_api.Session) -> GenerateResult:
    """Alle Kombinationen der gewählten Ausprägungen anlegen, die noch fehlen.

    Archivierte (abgeschaltete) Varianten bleiben abgeschaltet und werden nicht neu angelegt.
    Nummer: Grundnummer plus Kürzel, z. B. 10001-XL-RT.
    """
    base = await _load(session, item_id)
    if base.parent_id is not None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Varianten am Grundartikel")
    values = {
        v.id: v
        for v in await session.scalars(
            select(AttributeValue)
            .join(Attribute)
            .where(
                AttributeValue.id.in_([o.value_id for o in base.options]),
                AttributeValue.archived_at.is_(None),
                Attribute.archived_at.is_(None),
            )
            .options(selectinload(AttributeValue.attribute))
        )
    }
    if not values:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Erst Ausprägungen für Varianten wählen"
        )
    groups: dict[uuid.UUID, list[AttributeValue]] = {}
    for v in values.values():
        groups.setdefault(v.attribute_id, []).append(v)
    ordered = sorted(
        groups.values(), key=lambda vs: (vs[0].attribute.position, vs[0].attribute.name)
    )
    for vs in ordered:
        vs.sort(key=lambda v: (v.position, v.label))
    combinations = list(itertools.product(*ordered))
    if len(combinations) > MAX_VARIANTS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"{len(combinations)} Kombinationen, höchstens {MAX_VARIANTS} erlaubt",
        )

    known = set(await session.scalars(select(Item.variant_key).where(Item.parent_id == base.id)))
    created = 0
    for combo in combinations:
        key = ",".join(sorted(str(v.id) for v in combo))
        if key in known:
            continue
        number = "-".join([base.number, *(v.code for v in combo)])
        if len(number) > 40:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, f"Variantennummer zu lang: {number}"
            )
        session.add(
            Item(
                **{k: getattr(base, k) for k in INHERITED},
                number=number,
                parent_id=base.id,
                variant_value_ids=[v.id for v in combo],
                variant_key=key,
                variant_label=" / ".join(v.label for v in combo),
                price_gross=pricing.with_surcharges(
                    base.price_gross, _surcharges(base.options, [v.id for v in combo])
                ),
            )
        )
        created += 1
    await _commit(session)
    return GenerateResult(created=created, existing=len(combinations) - created)


# ---------- Preis für eine Menge ----------


@router.get("/items/{item_id}/price", response_model=PriceOut, dependencies=READ)
async def get_price(
    item_id: uuid.UUID, session: core_api.Session, quantity: Quantity = Decimal(1)
) -> PriceOut:
    """Einzelpreis brutto für die Menge (bei Varianten: Menge über alle Varianten)."""
    from .public import unit_price

    item = await session.get(Item, item_id)
    if item is None:
        raise _not_found()
    return PriceOut(
        item_id=item_id,
        quantity=quantity,
        unit_price_gross=await unit_price(session, item_id, quantity),
        tax_rate=item.tax_rate,
    )


# ---------- Bilder ----------


@router.post(
    "/items/{item_id}/images", response_model=ImageOut, status_code=201, dependencies=WRITE
)
async def add_image(
    item_id: uuid.UUID,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
    file: Annotated[UploadFile, File()],
) -> ItemImage:
    item = await _load(session, item_id)
    if len(item.images) >= MAX_IMAGES:
        core_api.raise_errors([(("body", "file"), f"Höchstens {MAX_IMAGES} Bilder je Artikel")])
    limit = IMAGE_MAX_MB * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        core_api.raise_errors([(("body", "file"), f"Bild höchstens {IMAGE_MAX_MB} MB")])
    media_type = core_api.image_type(data)
    if media_type is None:
        core_api.raise_errors([(("body", "file"), "Bild als PNG oder JPEG hochladen")])
    stem = (file.filename or "bild").rsplit(".", 1)[0][:150] or "bild"
    filename = f"{stem}.{IMAGE_EXT[media_type]}"
    stored = await core_api.save_file(
        session,
        request.app.state.settings,
        filename=filename,
        data=data,
        content_type=media_type,
        created_by=auth.user_id,
        purpose="image",
    )
    position = max((i.position for i in item.images), default=-1) + 1
    image = ItemImage(
        item_id=item.id,
        file_id=stored.id,
        filename=filename,
        content_type=media_type,
        position=position,
    )
    session.add(image)
    await _commit(session)
    return image


async def _image(session, image_id: uuid.UUID) -> ItemImage:
    image = await session.get(ItemImage, image_id)
    if image is None:
        raise _not_found("Bild")
    return image


@router.get("/images/{image_id}", dependencies=READ)
async def get_image(image_id: uuid.UUID, request: Request, session: core_api.Session) -> Response:
    """Bild als Download (die Oberfläche zeigt es über eine Objekt-URL an)."""
    image = await _image(session, image_id)
    _, data = await core_api.read_file(session, request.app.state.settings, image.file_id)
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(image.filename)}",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, max-age=3600",
        },
    )


@router.post("/images/{image_id}/main", response_model=ItemOut, dependencies=WRITE)
async def make_main_image(image_id: uuid.UUID, session: core_api.Session) -> ItemOut:
    """Bild an die erste Stelle setzen (Hauptbild)."""
    image = await _image(session, image_id)
    item = await _load(session, image.item_id)
    for pos, other in enumerate([image, *(i for i in item.images if i.id != image.id)]):
        other.position = pos
    await _commit(session)
    return await _out(session, await _load(session, item.id))


@router.delete("/images/{image_id}", status_code=204, dependencies=WRITE)
async def delete_image(image_id: uuid.UUID, session: core_api.Session) -> Response:
    image = await _image(session, image_id)
    file_id = image.file_id
    await session.delete(image)
    await session.flush()
    await core_api.delete_file(session, file_id)
    await _commit(session)
    return Response(status_code=204)


# ---------- Lieferantenartikel ----------


async def _supplier_out(session, row: SupplierItem) -> SupplierItemOut:
    out = SupplierItemOut.model_validate(row)
    party = await core_api.get_party(session, row.party_id)
    if party is not None:
        out.party_number, out.party_name = party.number, party.display_name
    return out


async def _supplier_item(session, supplier_item_id: uuid.UUID) -> SupplierItem:
    row = await session.get(SupplierItem, supplier_item_id)
    if row is None:
        raise _not_found("Lieferantenartikel")
    return row


@router.get("/items/{item_id}/suppliers", response_model=list[SupplierItemOut], dependencies=READ)
async def list_supplier_items(
    item_id: uuid.UUID, session: core_api.Session
) -> list[SupplierItemOut]:
    await _load(session, item_id)
    rows = await session.scalars(
        select(SupplierItem)
        .where(SupplierItem.item_id == item_id)
        .order_by(SupplierItem.last_price_date.desc().nulls_last(), SupplierItem.created_at)
    )
    return [await _supplier_out(session, r) for r in rows]


@router.post(
    "/items/{item_id}/suppliers",
    response_model=SupplierItemOut,
    status_code=201,
    dependencies=WRITE,
)
async def add_supplier_item(
    item_id: uuid.UUID, data: SupplierItemIn, session: core_api.Session
) -> SupplierItemOut:
    await _load(session, item_id)
    party = await core_api.get_party(session, data.party_id)
    if party is None:
        core_api.raise_errors([(("body", "party_id"), "Lieferant nicht gefunden")])
    row = SupplierItem(
        item_id=item_id, party_id=data.party_id, supplier_number=data.supplier_number
    )
    session.add(row)
    await _commit(session)
    return await _supplier_out(session, row)


@router.patch(
    "/supplier-items/{supplier_item_id}", response_model=SupplierItemOut, dependencies=WRITE
)
async def update_supplier_item(
    supplier_item_id: uuid.UUID, data: SupplierItemPatch, session: core_api.Session
) -> SupplierItemOut:
    row = await _supplier_item(session, supplier_item_id)
    if "supplier_number" in data.model_fields_set:
        row.supplier_number = data.supplier_number
    await _commit(session)
    return await _supplier_out(session, row)


@router.delete("/supplier-items/{supplier_item_id}", status_code=204, dependencies=WRITE)
async def delete_supplier_item(supplier_item_id: uuid.UUID, session: core_api.Session) -> Response:
    await session.delete(await _supplier_item(session, supplier_item_id))
    await _commit(session)
    return Response(status_code=204)
