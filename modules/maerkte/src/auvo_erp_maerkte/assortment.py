"""Sortiment eines Markts und Übertragung in PayPal POS."""

import uuid
from collections import defaultdict
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from auvo_erp import core_api
from auvo_erp_artikel import public as artikel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from . import pos, service
from .models import (
    SPECIALS,
    AssortmentItem,
    PosGroup,
    PosGroupVariant,
    PosProduct,
    Sale,
    SaleLine,
)
from .schemas import AssortmentOut, PushOut

try:
    from auvo_erp_lager import public as _stock
except ImportError:  # Modul Lager nicht installiert
    _stock = None


async def stock_api(session: AsyncSession):
    """Schnittstelle des Moduls Lager, wenn installiert und aktiv."""
    if _stock is None or not await core_api.module_active(session, "lager"):
        return None
    return _stock


async def stocks(session: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, Decimal]:
    """Bestände der Artikel, deren Bestand geführt wird."""
    api = await stock_api(session)
    found = await api.stock(session, ids) if api and ids else {}
    return {item_id: info.stock for item_id, info in found.items() if info.tracked}


async def find(
    session: AsyncSession, market_id: uuid.UUID, item_id: uuid.UUID
) -> AssortmentItem | None:
    return await session.scalar(
        select(AssortmentItem).where(
            AssortmentItem.market_id == market_id, AssortmentItem.item_id == item_id
        )
    )


async def entries(
    session: AsyncSession, market_id: uuid.UUID
) -> list[tuple[AssortmentItem, artikel.ItemInfo]]:
    """Sortiment mit Artikeln nach Bezeichnung, Varianten eines Artikels beieinander; gelöschte
    Artikel fehlen."""
    out = []
    for row in await session.scalars(
        select(AssortmentItem).where(AssortmentItem.market_id == market_id)
    ):
        item = await artikel.get_item(session, row.item_id)
        if item is not None:
            out.append((row, item))
    return sorted(out, key=lambda r: (r[1].name.casefold(), str(r[1].parent_id or ""), r[1].number))


def price_of(row: AssortmentItem, item: artikel.ItemInfo) -> Decimal:
    return cents(item.price_gross) if row.price is None else row.price


def cents(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), ROUND_HALF_UP)


async def _small_business(session: AsyncSession) -> bool:
    company = await core_api.company(session)
    return bool(company and company.small_business)


def _pos_item(
    product: PosProduct, row: AssortmentItem, item: artikel.ItemInfo, small: bool
) -> pos.PosItem:
    return pos.PosItem(
        product.product_uuid,
        product.variant_uuid,
        item.display_name[:200],
        price_of(row, item),
        Decimal(0) if small else item.tax_rate,
        item.number,
        item.ean,
    )


@dataclass(frozen=True)
class Group:
    """Varianten eines Grundartikels, die zusammen ein Produkt der App werden."""

    parent_id: uuid.UUID
    name: str
    definitions: tuple[tuple[str, tuple[str, ...]], ...]
    members: list[tuple[AssortmentItem, artikel.ItemInfo, tuple[str, ...]]]

    def data(
        self, product_uuid: str, variant_uuids: dict[uuid.UUID, str], small: bool
    ) -> pos.PosVariants:
        """Fehlt einer Variante noch die Kennung, bleibt sie leer (nur zum Vergleichen)."""
        return pos.PosVariants(
            product_uuid,
            self.name[:200],
            self.definitions,
            tuple(
                (
                    pos.PosItem(
                        product_uuid,
                        variant_uuids.get(item.id, ""),
                        (item.variant_label or item.number)[:200],
                        price_of(row, item),
                        Decimal(0) if small else item.tax_rate,
                        item.number,
                        item.ean,
                    ),
                    values,
                )
                for row, item, values in self.members
            ),
        )


async def _parent_names(
    session: AsyncSession, found: list[tuple[AssortmentItem, artikel.ItemInfo]]
) -> dict[uuid.UUID, str]:
    out = {}
    for _, item in found:
        if item.parent_id is not None and item.parent_id not in out:
            parent = await artikel.get_item(session, item.parent_id)
            out[item.parent_id] = parent.name if parent else item.name
    return out


async def _groups(
    session: AsyncSession, found: list[tuple[AssortmentItem, artikel.ItemInfo]]
) -> tuple[dict[uuid.UUID, Group], dict[uuid.UUID, str]]:
    """Produkte mit Varianten je Grundartikel und, wo die App das nicht kann, der Grund.
    Archivierte Varianten zählen nicht mit."""
    by_parent: dict[uuid.UUID, list[tuple[AssortmentItem, artikel.ItemInfo]]] = defaultdict(list)
    for row, item in found:
        if item.parent_id is not None and not item.archived:
            by_parent[item.parent_id].append((row, item))
    names = await _parent_names(session, found)
    groups, singles = {}, {}
    for parent_id, entries_ in by_parent.items():
        details = {v.info.id: v for v in await artikel.variants_of(session, parent_id)}
        first = [name for name, _ in details[entries_[0][1].id].options]
        order: dict[str, dict[str, int]] = {name: {} for name in first}
        members = []
        for row, item in entries_:
            detail = details[item.id]
            options = dict(detail.options)
            if not options or len(options) != len(detail.options) or options.keys() != order.keys():
                singles[parent_id] = "Die Varianten haben keine einheitlichen Merkmale"
                break
            for (name, value), position in zip(detail.options, detail.positions, strict=True):
                order[name][value] = position
            members.append((row, item, tuple(options[name] for name in first)))
        else:
            if len(first) > pos.MAX_OPTIONS:
                singles[parent_id] = f"Die App erlaubt höchstens {pos.MAX_OPTIONS} Merkmale"
            elif len(members) > pos.MAX_VARIANTS:
                singles[parent_id] = f"Die App erlaubt höchstens {pos.MAX_VARIANTS} Varianten"
            elif len({values for *_, values in members}) < len(members):
                singles[parent_id] = "Zwei Varianten haben dieselben Ausprägungen"
            else:
                definitions = tuple(
                    (name, tuple(sorted(values, key=lambda v: (values[v], v))))
                    for name, values in order.items()
                )
                rank = {n: {v: i for i, v in enumerate(values)} for n, values in definitions}
                members.sort(
                    key=lambda m: [rank[n][v] for n, v in zip(first, m[2], strict=True)]  # noqa: B023
                )
                groups[parent_id] = Group(parent_id, names[parent_id], definitions, members)
    return groups, singles


async def _variant_uuids(session: AsyncSession) -> dict[uuid.UUID, str]:
    return {
        item_id: variant
        for item_id, variant in await session.execute(
            select(PosGroupVariant.item_id, PosGroupVariant.variant_uuid)
        )
    }


async def leftovers(session: AsyncSession) -> list[tuple[PosProduct, artikel.ItemInfo]]:
    """Einzeln übertragene Varianten, deren Artikel inzwischen als gemeinsames Produkt in der App
    ist; auch solche, die in diesem nicht (mehr) vorkommen."""
    groups = {
        parent_id: at
        for parent_id, at in await session.execute(
            select(PosGroup.parent_item_id, PosGroup.pushed_at).where(
                PosGroup.pushed_at.is_not(None)
            )
        )
    }
    if not groups:
        return []
    out = []
    for row in await session.scalars(
        select(PosProduct).where(PosProduct.item_id.is_not(None), PosProduct.pushed_at.is_not(None))
    ):
        item = await artikel.get_item(session, row.item_id)
        if item is not None and item.parent_id in groups:
            if groups[item.parent_id] > row.pushed_at:
                out.append((row, item))
    return sorted(out, key=lambda r: r[1].number)


async def rows(session: AsyncSession, market_id: uuid.UUID) -> list[AssortmentOut]:
    found = await entries(session, market_id)
    ids = [item.id for _, item in found]
    stock = await stocks(session, ids)
    sold: dict[uuid.UUID, Decimal] = defaultdict(Decimal)
    for item_id, quantity in await session.execute(
        select(SaleLine.item_id, func.sum(SaleLine.quantity))
        .join(Sale, Sale.id == SaleLine.sale_id)
        .where(Sale.market_id == market_id, SaleLine.item_id.is_not(None))
        .group_by(SaleLine.item_id)
    ):
        sold[item_id] = quantity
    products = {
        p.item_id: p
        for p in await session.scalars(select(PosProduct).where(PosProduct.item_id.in_(ids)))
    }
    small = await _small_business(session)
    groups, singles = await _groups(session, found)
    names = await _parent_names(session, found)
    uuids = await _variant_uuids(session) if groups else {}
    records = {
        g.parent_item_id: g
        for g in await session.scalars(select(PosGroup).where(PosGroup.parent_item_id.in_(groups)))
    }
    unchanged = {
        parent_id
        for parent_id, record in records.items()
        if groups[parent_id].data(record.product_uuid, uuids, small).fingerprint() == record.pushed
    }
    rank = {
        item.id: i for g in groups.values() for i, (_, item, _) in enumerate(g.members, start=1)
    }
    found.sort(
        key=lambda r: (r[1].name.casefold(), str(r[1].parent_id or ""), rank.get(r[1].id, 0))
    )
    out = []
    for row, item in found:
        product = products.get(item.id)
        app = "missing"
        if item.parent_id in groups:
            record = records.get(item.parent_id)
            known = uuids.get(item.id)
            if record is not None and record.pushed and known and known in record.pushed:
                app = "current" if item.parent_id in unchanged else "changed"
        elif product is not None and product.pushed_at is not None:
            same = _pos_item(product, row, item, small).fingerprint() == product.pushed
            app = "current" if same else "changed"
        out.append(
            AssortmentOut(
                item_id=item.id,
                number=item.number,
                name=item.display_name,
                unit=item.unit_label,
                quantity=row.quantity,
                price=row.price,
                item_price=cents(item.price_gross),
                packed=row.packed,
                archived=item.archived,
                stock=stock.get(item.id),
                sold=sold[item.id],
                app=app,
                parent_id=item.parent_id,
                parent_name=names.get(item.parent_id),
                variant_label=item.variant_label,
                single=singles.get(item.parent_id),
            )
        )
    return out


async def copy(session: AsyncSession, source: uuid.UUID, target: uuid.UUID) -> int:
    present = {row.item_id for row, _ in await entries(session, target)}
    added = 0
    for row, item in await entries(session, source):
        if item.id in present or item.archived or not item.can_sell:
            continue
        session.add(
            AssortmentItem(
                market_id=target,
                item_id=item.id,
                quantity=row.quantity,
                price=row.price,
                packed=False,
            )
        )
        added += 1
    return added


async def _product(session: AsyncSession, **key) -> PosProduct:
    row = await session.scalar(select(PosProduct).filter_by(**key))
    if row is None:
        row = PosProduct(product_uuid=pos.new_uuid(), variant_uuid=pos.new_uuid(), **key)
        session.add(row)
        await session.commit()  # vor der Anfrage, siehe PosProduct
    return row


async def _group(session: AsyncSession, group: Group) -> tuple[PosGroup, dict[uuid.UUID, str]]:
    """Produkt des Grundartikels mit den Kennungen seiner Varianten; fehlende entstehen hier."""
    record = await session.scalar(
        select(PosGroup).where(PosGroup.parent_item_id == group.parent_id)
    )
    if record is None:
        record = PosGroup(parent_item_id=group.parent_id, product_uuid=pos.new_uuid())
        session.add(record)
        await session.flush()
    known = await _variant_uuids(session)
    for _, item, _ in group.members:
        if item.id not in known:
            known[item.id] = pos.new_uuid()
            session.add(
                PosGroupVariant(group_id=record.id, item_id=item.id, variant_uuid=known[item.id])
            )
    await session.commit()  # vor der Anfrage, siehe PosProduct
    return record, known


async def push(session: AsyncSession, settings, market_id: uuid.UUID) -> PushOut:
    """Neue und geänderte Produkte übertragen, Varianten eines Artikels als ein Produkt. Jedes
    wird gleich vermerkt; bricht es ab, macht der nächste Versuch dort weiter. Gelöscht wird in
    der App kein Produkt; ein Produkt enthält aber nur die Varianten dieses Markts."""
    access = await service.access(session, settings)
    small = await _small_business(session)
    todo: list[tuple[PosProduct | PosGroup, pos.PosItem | pos.PosVariants]] = []
    found = await entries(session, market_id)
    groups, _ = await _groups(session, found)
    for group in groups.values():
        record, uuids = await _group(session, group)
        todo.append((record, group.data(record.product_uuid, uuids, small)))
    for row, item in found:
        if item.archived or item.parent_id in groups:
            continue
        product = await _product(session, item_id=item.id)
        todo.append((product, _pos_item(product, row, item, small)))
    # ohne festen Preis; der Steuersatz ist der übliche
    rate = Decimal(0) if small else Decimal(19)
    for special, name in SPECIALS.items():
        product = await _product(session, special=special)
        todo.append(
            (product, pos.PosItem(product.product_uuid, product.variant_uuid, name, None, rate))
        )
    result = PushOut(created=0, updated=0, unchanged=0)
    for product, data in todo:
        exists = product.pushed_at is not None
        if exists and product.pushed == data.fingerprint():
            result.unchanged += 1
            continue
        await pos.push_item(access, data, exists=exists)
        product.pushed, product.pushed_at = data.fingerprint(), service.now()
        await session.commit()
        if exists:
            result.updated += 1
        else:
            result.created += 1
    return result
