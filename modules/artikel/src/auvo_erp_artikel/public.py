"""Schnittstelle für andere Module (Angebote, Aufträge, Rechnungen): Artikel suchen, lesen und
den Preis für eine Menge bestimmen; für Importmodule `import_item` (seit 0.2). Andere Module
importieren nur hieraus, nie die Modelle.

Belegzeilen übernehmen die Angaben als Kopie (Nummer, Bezeichnung, Text, Einheit, Steuersatz,
Preis): Spätere Änderungen am Artikel ändern keine bestehenden Belege.

Staffelpreise: Die Menge zählt über alle Varianten desselben Grundartikels. `line_prices()`
fasst die Mengen eines Belegs dafür zusammen.

Lieferantenartikel (seit 0.3, für Eingangsrechnungen): `match_supplier_item` und `match_ean`
erkennen den Artikel einer Einkaufsposition, `learn_supplier_item` merkt sich Artikelnummer und
Preis des Lieferanten, `record_purchase_price` setzt den Einkaufspreis am Artikel (nur, wenn der
Beleg nicht älter ist als der bisherige Preis).

Für das Lager (seit 0.5): `list_products` listet lagerfähige Artikel (Produkte ohne
Varianten und einzelne Varianten) mit Warengruppe und Einkaufspreis, `categories` die
Warengruppen, `suppliers_for` die Lieferantenartikel (bei Varianten auch die des Grundartikels).

Alle Funktionen arbeiten im Mandanten der Sitzung und committen nicht.
"""

import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from . import pricing
from .importer import ImportVariant, ItemImportResult, VariantValue, import_item
from .models import UNITS, Attribute, AttributeValue, Category, Item, SupplierItem
from .schemas import normalize_ean

__all__ = [
    "CategoryInfo",
    "ImportVariant",
    "ItemImportResult",
    "ItemInfo",
    "UNITS",
    "SupplierInfo",
    "VariantDetail",
    "VariantValue",
    "item_by_number",
    "variants_of",
    "dolibarr_item_ids",
    "get_item",
    "import_item",
    "learn_supplier_item",
    "categories",
    "line_prices",
    "list_products",
    "match_ean",
    "match_supplier_item",
    "record_purchase_price",
    "search_items",
    "search_orderable",
    "suppliers_for",
    "unit_price",
]


@dataclass(frozen=True)
class ItemInfo:
    id: uuid.UUID
    number: str
    kind: str  # product | service
    name: str
    # Bezeichnung der Variante, z. B. "XL / Rot"; None beim Grundartikel
    variant_label: str | None
    description: str | None
    unit: str  # UN/ECE Rec 20, z. B. "C62"; Klartext in UNITS
    tax_rate: Decimal  # 0, 7 oder 19
    price_gross: Decimal  # Einzelpreis ohne Staffel
    ean: str | None
    parent_id: uuid.UUID | None
    archived: bool
    custom: dict
    purchase_account: str | None = None  # Einkaufskonto (Modul Buchhaltung), seit 0.4
    # seit 0.5 (Lager): Warengruppe und Einkaufspreis netto, bei Varianten ohne eigenen Preis
    # der des Grundartikels
    category_id: uuid.UUID | None = None
    purchase_price_net: Decimal | None = None
    # Produktionseigenschaften (seit 0.47)
    is_raw_material: bool = False
    is_finished_product: bool = False
    can_order: bool = True
    can_produce: bool = False
    can_sell: bool = True
    can_process: bool = True

    @property
    def unit_label(self) -> str:
        return UNITS.get(self.unit, self.unit)

    @property
    def display_name(self) -> str:
        """Bezeichnung für Belegzeilen, bei Varianten mit Ausprägungen."""
        return f"{self.name} ({self.variant_label})" if self.variant_label else self.name


def _info(item: Item, parent: Item | None = None) -> ItemInfo:
    """`parent`: Grundartikel einer Variante, für Warengruppe und Einkaufspreis."""
    price = item.purchase_price_net
    if price is None and parent is not None:
        price = parent.purchase_price_net
    return ItemInfo(
        id=item.id,
        number=item.number,
        kind=item.kind,
        name=item.name,
        variant_label=item.variant_label,
        description=item.description,
        unit=item.unit,
        tax_rate=item.tax_rate,
        price_gross=item.price_gross,
        ean=item.ean,
        parent_id=item.parent_id,
        archived=item.archived_at is not None,
        custom=dict(item.custom or {}),
        purchase_account=item.purchase_account,
        category_id=item.category_id or (parent.category_id if parent else None),
        purchase_price_net=price,
        is_raw_material=item.is_raw_material,
        is_finished_product=item.is_finished_product,
        can_order=item.can_order,
        can_produce=item.can_produce,
        can_sell=item.can_sell,
        can_process=item.can_process,
    )


async def get_item(session: AsyncSession, item_id: uuid.UUID) -> ItemInfo | None:
    """Artikel oder Variante (auch archiviert), sonst None."""
    item = await session.get(Item, item_id)
    if item is None:
        return None
    parent = await session.get(Item, item.parent_id) if item.parent_id else None
    return _info(item, parent)


async def search_items(
    session: AsyncSession,
    q: str = "",
    *,
    include_archived: bool = False,
    limit: int = 20,
) -> list[ItemInfo]:
    """Suche nach Nummer, Bezeichnung, EAN oder Variante. Liefert verkaufbare Artikel:
    Grundartikel ohne Varianten und einzelne Varianten (Grundartikel mit Varianten nicht)."""
    with_variants = select(Item.parent_id).where(
        Item.parent_id.is_not(None), Item.archived_at.is_(None)
    )
    stmt = (
        select(Item)
        .where(Item.id.not_in(with_variants))
        .order_by(Item.name, Item.number)
        .limit(min(max(limit, 1), 200))
    )
    if not include_archived:
        stmt = stmt.where(Item.archived_at.is_(None))
    if q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Item.number.ilike(like),
                Item.name.ilike(like),
                Item.ean.ilike(like),
                Item.variant_label.ilike(like),
            )
        )
    return [_info(i) for i in await session.scalars(stmt)]


async def search_orderable(
    session: AsyncSession, q: str, *, limit: int = 20
) -> list[tuple[ItemInfo, int]]:
    """Suche für den Einkauf (seit 0.72): bestellbare Artikel nach Nummer, Bezeichnung, EAN
    oder Nummer beim Lieferanten. Rückgabe je Treffer (Artikel, Zahl der Varianten);
    Grundartikel stehen vor ihren Varianten, damit sich mehrere Größen auf einmal wählen
    lassen."""
    term = q.strip()
    if not term:
        return []
    like = f"%{term}%"
    numbers = select(SupplierItem.item_id).where(SupplierItem.supplier_number.ilike(like))
    stmt = (
        select(Item)
        .where(
            Item.archived_at.is_(None),
            Item.can_order.is_(True),
            or_(
                Item.number.ilike(like),
                Item.name.ilike(like),
                Item.ean.ilike(like),
                Item.variant_label.ilike(like),
                Item.id.in_(numbers),
            ),
        )
        .order_by(Item.parent_id.is_not(None), Item.name, Item.number)
        .limit(min(max(limit, 1), 100))
    )
    items = list(await session.scalars(stmt))
    counts = dict(
        (
            await session.execute(
                select(Item.parent_id, func.count())
                .where(Item.parent_id.in_([i.id for i in items]), Item.archived_at.is_(None))
                .group_by(Item.parent_id)
            )
        ).all()
    )
    return [(_info(i), counts.get(i.id, 0)) for i in items]


# ---------- Lager (seit 0.5) ----------


@dataclass(frozen=True)
class CategoryInfo:
    id: uuid.UUID
    name: str
    # „product“ = Warengruppe, „service“ = Dienstleistungsgruppe (seit 0.9)
    kind: str = "product"


@dataclass(frozen=True)
class SupplierInfo:
    """Lieferantenartikel: wer den Artikel liefert, unter welcher Nummer, zuletzt zu welchem
    Netto-Einzelpreis."""

    item_id: uuid.UUID  # der abgefragte Artikel (auch wenn die Angabe vom Grundartikel stammt)
    party_id: uuid.UUID
    supplier_number: str | None
    last_price_net: Decimal | None
    last_price_date: date | None
    # Angabe stammt vom Grundartikel (seit 0.72): die Nummer meint dann nicht die Variante
    inherited: bool = False


async def list_products(
    session: AsyncSession,
    *,
    q: str = "",
    category_id: uuid.UUID | None = None,
    parent_id: uuid.UUID | None = None,
    ids: Sequence[uuid.UUID] | None = None,
    include_archived: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[ItemInfo], int]:
    """Lagerfähige Artikel: Produkte (keine Leistungen) ohne Varianten und einzelne Varianten
    (Grundartikel mit Varianten nicht), nach Bezeichnung, Nummer und Variante. Filter: Suche
    (Nummer, Bezeichnung, EAN, Variante), Warengruppe (Varianten über den Grundartikel),
    `parent_id` (Varianten eines Grundartikels bzw. der Artikel selbst, wenn er keine hat),
    `ids`. Rückgabe: Treffer und Gesamtzahl."""
    parent = Item.__table__.alias("parent")
    with_variants = select(Item.parent_id).where(
        Item.parent_id.is_not(None), Item.archived_at.is_(None)
    )
    stmt = (
        select(Item)
        .outerjoin(parent, parent.c.id == Item.parent_id)
        .where(Item.kind == "product", Item.id.not_in(with_variants))
    )
    if not include_archived:
        stmt = stmt.where(Item.archived_at.is_(None))
    if q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Item.number.ilike(like),
                Item.name.ilike(like),
                Item.ean.ilike(like),
                Item.variant_label.ilike(like),
            )
        )
    if category_id is not None:
        stmt = stmt.where(func.coalesce(Item.category_id, parent.c.category_id) == category_id)
    if parent_id is not None:
        stmt = stmt.where(or_(Item.parent_id == parent_id, Item.id == parent_id))
    if ids is not None:
        stmt = stmt.where(Item.id.in_(list(ids)))
    total = await session.scalar(select(func.count()).select_from(stmt.subquery()))
    stmt = stmt.order_by(Item.name, Item.number, Item.variant_label, Item.id)
    items = list(await session.scalars(stmt.limit(min(max(limit, 1), 500)).offset(offset)))
    parents = {
        p.id: p
        for p in await session.scalars(
            select(Item).where(Item.id.in_({i.parent_id for i in items if i.parent_id}))
        )
    }
    return [_info(i, parents.get(i.parent_id)) for i in items], total or 0


async def categories(session: AsyncSession, kind: str | None = None) -> list[CategoryInfo]:
    """Gruppen (ohne archivierte), nach Namen; `kind="product"` nur Warengruppen, `"service"`
    nur Dienstleistungsgruppen (seit 0.9), ohne Angabe alle."""
    stmt = select(Category).where(Category.archived_at.is_(None)).order_by(Category.name)
    if kind:
        stmt = stmt.where(Category.kind == kind)
    return [CategoryInfo(c.id, c.name, c.kind) for c in await session.scalars(stmt)]


async def suppliers_for(
    session: AsyncSession, item_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, list[SupplierInfo]]:
    """Lieferantenartikel je Artikel, zuletzt gekaufte zuerst. Hat eine Variante keine eigenen,
    gelten die des Grundartikels."""
    ids = list(item_ids)
    if not ids:
        return {}
    parents = dict(
        (await session.execute(select(Item.id, Item.parent_id).where(Item.id.in_(ids)))).all()
    )
    wanted = set(ids) | {p for p in parents.values() if p}
    rows = list(
        await session.scalars(
            select(SupplierItem)
            .where(SupplierItem.item_id.in_(wanted))
            .order_by(SupplierItem.last_price_date.desc().nulls_last(), SupplierItem.created_at)
        )
    )
    found: dict[uuid.UUID, list[SupplierItem]] = defaultdict(list)
    for r in rows:
        found[r.item_id].append(r)
    out = {}
    for item_id in ids:
        own = found.get(item_id) or found.get(parents.get(item_id), [])
        out[item_id] = [
            SupplierInfo(
                item_id,
                r.party_id,
                r.supplier_number,
                r.last_price_net,
                r.last_price_date,
                inherited=r.item_id != item_id,
            )
            for r in own
        ]
    return out


async def _base_with_tiers(session: AsyncSession, item_id: uuid.UUID) -> Item:
    item = await session.scalar(
        select(Item)
        .where(Item.id == item_id)
        .options(selectinload(Item.tiers), selectinload(Item.options))
    )
    if item is None:
        raise LookupError(f"Artikel {item_id} nicht gefunden")
    return item


async def unit_price(
    session: AsyncSession,
    item_id: uuid.UUID,
    quantity: Decimal,
    *,
    group_quantity: Decimal | None = None,
) -> Decimal:
    """Einzelpreis brutto für die Menge. `group_quantity`: Menge über alle Varianten desselben
    Grundartikels für die Staffel (Standard: `quantity`)."""
    item = await session.get(Item, item_id)
    if item is None:
        raise LookupError(f"Artikel {item_id} nicht gefunden")
    base = await _base_with_tiers(session, item.parent_id or item.id)
    qty = Decimal(group_quantity if group_quantity is not None else quantity)
    tiers = [(t.min_qty, t.price_gross) for t in base.tiers]
    if item.parent_id is None:
        return pricing.unit_price(base_price=item.price_gross, tiers=tiers, qty=qty)
    wanted = set(item.variant_value_ids or ())
    return pricing.unit_price(
        base_price=base.price_gross,
        tiers=tiers,
        qty=qty,
        surcharges=[
            pricing.Surcharge(o.surcharge_kind, o.surcharge)
            for o in base.options
            if o.value_id in wanted
        ],
        manual_price=item.price_gross if item.price_manual else None,
    )


async def line_prices(
    session: AsyncSession, lines: Sequence[tuple[uuid.UUID, Decimal]]
) -> list[Decimal]:
    """Einzelpreise für die Zeilen eines Belegs [(artikel_id, menge), …] in gleicher
    Reihenfolge; Staffeln nach der Summe je Grundartikel."""
    parents: dict[uuid.UUID, uuid.UUID] = {}
    for item_id, parent_id in (
        await session.execute(
            select(Item.id, Item.parent_id).where(Item.id.in_({i for i, _ in lines}))
        )
    ).all():
        parents[item_id] = parent_id or item_id
    missing = [i for i, _ in lines if i not in parents]
    if missing:
        raise LookupError(f"Artikel {missing[0]} nicht gefunden")
    totals: defaultdict[uuid.UUID, Decimal] = defaultdict(Decimal)
    for item_id, qty in lines:
        totals[parents[item_id]] += Decimal(qty)
    return [
        await unit_price(session, item_id, qty, group_quantity=totals[parents[item_id]])
        for item_id, qty in lines
    ]


async def dolibarr_item_ids(session: AsyncSession) -> dict[int, uuid.UUID]:
    """Zuordnung Dolibarr-ID → Artikel oder Variante (für den Import von Belegzeilen)."""
    rows = await session.execute(
        select(Item.dolibarr_id, Item.id).where(Item.dolibarr_id.is_not(None))
    )
    return {d: i for d, i in rows.all()}


# ---------- Lieferantenartikel ----------


def _supplier_number(value: str | None) -> str | None:
    value = (value or "").strip()[:60]
    return value or None


async def _single(session: AsyncSession, stmt) -> ItemInfo | None:
    rows = (await session.scalars(stmt.where(Item.archived_at.is_(None)).limit(2))).all()
    return _info(rows[0]) if len(rows) == 1 else None


async def match_supplier_item(
    session: AsyncSession, party_id: uuid.UUID, supplier_number: str | None
) -> ItemInfo | None:
    """Artikel zur Artikelnummer des Lieferanten (Groß-/Kleinschreibung egal), sonst None."""
    number = _supplier_number(supplier_number)
    if number is None:
        return None
    return await _single(
        session,
        select(Item)
        .join(SupplierItem, SupplierItem.item_id == Item.id)
        .where(
            SupplierItem.party_id == party_id,
            func.upper(SupplierItem.supplier_number) == number.upper(),
        ),
    )


async def match_ean(session: AsyncSession, ean: str | None) -> ItemInfo | None:
    """Artikel oder Variante mit dieser EAN, nur wenn sie eindeutig ist; sonst None."""
    try:
        value = normalize_ean(ean)
    except ValueError:
        return None
    if value is None:
        return None
    return await _single(session, select(Item).where(Item.ean == value))


async def record_purchase_price(
    session: AsyncSession, item_id: uuid.UUID, price_net: Decimal, price_date: date
) -> bool:
    """Einkaufspreis netto je Einheit am Artikel setzen, wenn der Beleg nicht älter ist als der
    bisherige Preis. True, wenn gesetzt."""
    item = await session.get(Item, item_id)
    if item is None or price_net < 0:
        return False
    if item.purchase_price_date is not None and price_date < item.purchase_price_date:
        return False
    item.purchase_price_net = Decimal(price_net).quantize(Decimal("0.0001"))
    item.purchase_price_date = price_date
    return True


async def learn_supplier_item(
    session: AsyncSession,
    *,
    item_id: uuid.UUID,
    party_id: uuid.UUID,
    supplier_number: str | None = None,
    price_net: Decimal | None = None,
    price_date: date | None = None,
) -> None:
    """Artikel beim Lieferanten merken: Artikelnummer (gehört sie bisher zu einem anderen
    Artikel dieses Lieferanten, wandert sie hierher) und zuletzt gezahlter Netto-Einzelpreis.
    Mit Preis und Datum wird auch der Einkaufspreis am Artikel gesetzt (`record_purchase_price`)."""
    if await session.get(Item, item_id) is None:
        raise LookupError(f"Artikel {item_id} nicht gefunden")
    number = _supplier_number(supplier_number)
    if number is not None:
        # über das ORM, damit das Audit-Log den Wechsel festhält; vor dem Setzen festschreiben,
        # sonst stößt die Eindeutigkeit je Lieferant an
        others = await session.scalars(
            select(SupplierItem).where(
                SupplierItem.party_id == party_id,
                SupplierItem.item_id != item_id,
                func.upper(SupplierItem.supplier_number) == number.upper(),
            )
        )
        for other in others:
            other.supplier_number = None
        await session.flush()
    row = await session.scalar(
        select(SupplierItem).where(
            SupplierItem.item_id == item_id, SupplierItem.party_id == party_id
        )
    )
    if row is None:
        row = SupplierItem(item_id=item_id, party_id=party_id)
        session.add(row)
    if number is not None:
        row.supplier_number = number
    if price_net is not None and price_date is not None and price_net >= 0:
        if row.last_price_date is None or price_date >= row.last_price_date:
            row.last_price_net = Decimal(price_net).quantize(Decimal("0.0001"))
            row.last_price_date = price_date
        await record_purchase_price(session, item_id, price_net, price_date)
    await session.flush()


@dataclass(frozen=True)
class VariantDetail:
    """Variante mit ihren Ausprägungen (seit 0.49, z. B. für Shops)."""

    info: ItemInfo
    options: tuple[tuple[str, str], ...]  # (Merkmal, Ausprägung), z. B. ("Größe", "XL")
    positions: tuple[int, ...] = ()  # Reihenfolge der Ausprägungen (seit 0.72), wie `options`


async def variants_of(session: AsyncSession, item_id: uuid.UUID) -> list[VariantDetail]:
    """Varianten eines Grundartikels (auch archivierte) mit Merkmalen, nach Nummer."""
    base = await session.get(Item, item_id)
    if base is None:
        return []
    variants = (
        await session.scalars(select(Item).where(Item.parent_id == item_id).order_by(Item.number))
    ).all()
    value_ids = {v for item in variants for v in item.variant_value_ids or []}
    labels: dict[uuid.UUID, tuple[str, str]] = {}
    positions: dict[uuid.UUID, int] = {}
    if value_ids:
        rows = await session.execute(
            select(AttributeValue.id, Attribute.name, AttributeValue.label, AttributeValue.position)
            .join(Attribute, Attribute.id == AttributeValue.attribute_id)
            .where(AttributeValue.id.in_(value_ids))
        )
        for vid, name, label, position in rows.all():
            labels[vid] = (name, label)
            positions[vid] = position
    return [
        VariantDetail(
            _info(item, base),
            tuple(labels[v] for v in item.variant_value_ids or [] if v in labels),
            tuple(positions[v] for v in item.variant_value_ids or [] if v in positions),
        )
        for item in variants
    ]


async def item_by_number(session: AsyncSession, number: str | None) -> ItemInfo | None:
    """Artikel oder Variante mit genau dieser Nummer (seit 0.49), sonst None."""
    if not number or not number.strip():
        return None
    item = await session.scalar(select(Item).where(Item.number == number.strip()))
    if item is None:
        return None
    parent = await session.get(Item, item.parent_id) if item.parent_id else None
    return _info(item, parent)
