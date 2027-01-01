"""Abgleich mit dem Shop. Das ERP führt die Artikel.

Ein Lauf je Verbindung, ohne Commit (der Aufrufer committet je Verbindung):

1. Produkte des Shops lesen und zuordnen (Zuordnung, sonst Artikelnummer = SKU, sonst EAN).
2. Für den Shop freigegebene Artikel mit ihren Varianten im Shop anlegen, verknüpfte Artikel
   pflegen (Name, Beschreibung, Preis, EAN; nur bei Änderungen, leere Felder bleiben im Shop).
3. Verfügbaren Bestand (Bestand − Reservierungen) je Artikel bzw. Variante schreiben.
4. Bestellungen ab dem Stichtag lesen (danach nur geänderte): Kunde finden oder anlegen,
   Auftrag mit Artikeln, Rabatten und Versand anlegen; ist alles zugeordnet und stimmt die
   Summe, wird er bestätigt. Sonst bleibt er Entwurf bzw. die Bestellung wartet auf Klärung.
5. Erledigte Aufträge an den Shop melden.

Kategorien (Shopware, mit Verkaufskanal): Der erste Abgleich übernimmt den Baum unter der
Startkategorie des Verkaufskanals und die Kategorien der vorgefundenen Produkte; danach führt
das ERP. Später im Shop angelegte Kategorien bleiben stehen und werden als „nur im Shop“
gezeigt (übernehmen oder löschen).

Alles läuft über die öffentlichen Schnittstellen von Artikel, Aufträge, Lager und `core_api`.
"""

import asyncio
import hashlib
import json
import logging
import re
import uuid
from collections import defaultdict
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from auvo_erp import core_api
from auvo_erp_artikel import public as artikel
from auvo_erp_auftraege import public as auftraege
from auvo_erp_lager import public as lager
from fastapi.exceptions import RequestValidationError
from sqlalchemy import delete, select, text

from .clients import (
    CatalogItem,
    CategoryData,
    CategoryWrite,
    ConnConf,
    Http,
    OrderData,
    ProductData,
    ShopError,
    client_for,
    order_from_json,
    order_to_json,
)
from .models import (
    SECRET_PURPOSE,
    ShopCategory,
    ShopConnection,
    ShopCustomer,
    ShopOrder,
    ShopProduct,
    ShopProductCategory,
)
from .settings import ShopSettings

log = logging.getLogger("auvo_erp.shop")

TOLERANCE = Decimal("0.05")  # Abweichung der Summe durch Rundung je Position
OVERLAP = timedelta(minutes=10)  # Bestellungen etwas vor dem letzten Stand erneut lesen
TAX_RATES = (0, 7, 19)
CANCELLED_AFTER = "Im Shop storniert – Auftrag im ERP prüfen"
GONE = "Im Shop nicht mehr gefunden"


class SyncBusy(RuntimeError):
    pass


def conf_for(app_settings, conn: ShopConnection) -> ConnConf:
    def plain(value: str | None) -> str | None:
        if not value:
            return None
        return core_api.decrypt_text(app_settings, SECRET_PURPOSE, value)

    return ConnConf(
        system=conn.system,
        base_url=conn.base_url,
        username=conn.username,
        client_id=conn.client_id,
        secret=plain(conn.secret_encrypted) or "",
        secret2=plain(conn.secret2_encrypted),
    )


def make_client(app_settings, conn: ShopConnection) -> Http:
    return client_for(conf_for(app_settings, conn))


async def _call(fn, *args, **kwargs):
    """Adapter laufen synchron (httpx) im Thread."""
    return await asyncio.to_thread(fn, *args, **kwargs)


# ---------- Artikel ----------


def _catalog(info, options: tuple = ()) -> CatalogItem:
    return CatalogItem(
        sku=info.number,
        name=info.name,
        price_gross=info.price_gross,
        tax_rate=info.tax_rate,
        description=info.description,
        ean=info.ean,
        active=not info.archived,
        options=tuple(options),
    )


def _hash(item: CatalogItem) -> str:
    data = json.dumps(asdict(item), default=str, sort_keys=True)
    return hashlib.sha256(data.encode()).hexdigest()


async def _rows(session, conn_id) -> list[ShopProduct]:
    return list(
        (
            await session.scalars(select(ShopProduct).where(ShopProduct.connection_id == conn_id))
        ).all()
    )


async def release_item(session, conn: ShopConnection, item_id: uuid.UUID) -> int:
    """Artikel mit allen (nicht archivierten) Varianten für den Shop freigeben; der nächste
    Abgleich legt sie an. Liefert die Zahl neu freigegebener Artikel/Varianten."""
    info = await artikel.get_item(session, item_id)
    if info is None:
        raise ValueError("Artikel nicht gefunden")
    if info.kind != "product":
        raise ValueError("Nur Produkte lassen sich im Shop anbieten, keine Leistungen")
    if info.parent_id is not None:
        info = await artikel.get_item(session, info.parent_id)
    if info.archived:
        raise ValueError("Der Artikel ist archiviert")
    variants = [v for v in await artikel.variants_of(session, info.id) if not v.info.archived]
    known = {r.item_id for r in await _rows(session, conn.id) if r.item_id}
    added = 0
    for entry, is_variant in [(info, False)] + [(v.info, True) for v in variants]:
        if entry.id in known:
            continue
        session.add(
            ShopProduct(
                connection_id=conn.id,
                item_id=entry.id,
                is_variant=is_variant,
                sku=entry.number,
                name=entry.display_name,
            )
        )
        added += 1
    await session.flush()
    return added


async def link_product(session, row: ShopProduct, item_id: uuid.UUID) -> None:
    """Shop-Produkt von Hand einem Artikel zuordnen."""
    info = await artikel.get_item(session, item_id)
    if info is None:
        raise ValueError("Artikel nicht gefunden")
    other = await session.scalar(
        select(ShopProduct).where(
            ShopProduct.connection_id == row.connection_id,
            ShopProduct.item_id == item_id,
            ShopProduct.id != row.id,
        )
    )
    if other is not None and other.external_id:
        raise ValueError(f"Artikel {info.number} ist schon einem anderen Shop-Produkt zugeordnet")
    if other is not None:  # freigegeben, aber noch nicht angelegt: dieses Produkt nehmen
        await session.delete(other)
        await session.flush()
    row.item_id = item_id
    row.pushed_hash = None  # beim nächsten Abgleich die ERP-Daten schreiben
    row.pushed_stock = None
    row.last_error = None
    await session.flush()


async def unlink_product(session, row: ShopProduct) -> None:
    """Zuordnung lösen (im Shop bleibt alles, wie es ist). Ein nur freigegebener Artikel
    verschwindet aus der Liste; bei einem Grundartikel auch seine Varianten."""
    rows = [row]
    if row.item_id and not row.is_variant:
        variant_ids = {v.info.id for v in await artikel.variants_of(session, row.item_id)}
        rows += [
            r
            for r in await _rows(session, row.connection_id)
            if r.item_id in variant_ids and r.id != row.id
        ]
    await session.execute(
        delete(ShopProductCategory).where(ShopProductCategory.product_id.in_([r.id for r in rows]))
    )
    for r in rows:
        if r.external_id:
            r.item_id = None
            r.pushed_hash = None
            r.pushed_stock = None
            r.adopt_categories = True
            r.last_error = None
        else:
            await session.delete(r)
    await session.flush()


def _strip_html(value: str | None) -> str | None:
    if not value:
        return None
    plain = re.sub(r"<br\s*/?>|</p>", "\n", value, flags=re.I)
    plain = re.sub(r"<[^>]+>", "", plain)
    plain = re.sub(r"\n{3,}", "\n\n", plain).strip()
    return plain or None


async def import_from_shop(app_settings, session, conn: ShopConnection, row: ShopProduct) -> str:
    """Shop-Produkt (mit Varianten) einmalig als Artikel anlegen, z. B. beim Einrichten.
    Danach führt das ERP. Liefert die Artikelnummer."""
    if row.item_id:
        raise ValueError("Das Produkt ist schon einem Artikel zugeordnet")
    if row.is_variant:
        raise ValueError("Bitte das Produkt übernehmen, nicht einzelne Varianten")
    client = make_client(app_settings, conn)
    products = await _call(client.list_products)
    parent = next((p for p in products if p.external_id == row.external_id), None)
    if parent is None:
        raise ValueError(GONE)
    children = [p for p in products if p.parent_id == parent.external_id]
    if not parent.sku:
        raise ValueError("Das Produkt hat im Shop keine Artikelnummer")
    rate = int(parent.tax_rate) if parent.tax_rate in TAX_RATES else 19
    variants = []
    for child in children:
        if not child.sku or not child.options:
            raise ValueError(
                f"Variante {child.sku or child.external_id}: Nummer oder Merkmale fehlen"
            )
        variants.append(
            artikel.ImportVariant(
                None,
                number=child.sku,
                values=[artikel.VariantValue(g, o) for g, o in child.options],
                price_gross=child.price_gross or parent.price_gross or Decimal(0),
                ean=child.ean,
            )
        )
    try:
        result = await artikel.import_item(
            session,
            dolibarr_id=None,
            data={
                "kind": "product",
                "number": parent.sku,
                "name": parent.name or parent.sku,
                "description": _strip_html(parent.description),
                "price_gross": parent.price_gross or Decimal(0),
                "tax_rate": rate,
                "ean": parent.ean,
            },
            variants=variants,
        )
    except core_api.ImportRejected as exc:
        raise ValueError("; ".join(exc.messages)) from exc
    rows = {r.external_id: r for r in await _rows(session, conn.id) if r.external_id}
    for product in [parent, *children]:
        target = rows.get(product.external_id)
        info = (
            await artikel.get_item(session, result.item_id)
            if product is parent
            else await artikel.item_by_number(session, product.sku)
        )
        if target is None or info is None:
            continue
        target.item_id = info.id
        options = () if product is parent else product.options
        # gerade aus dem Shop übernommen: nichts zurückschreiben, bis sich im ERP etwas ändert
        target.pushed_hash = _hash(_catalog(info, options))
    await session.flush()
    return parent.sku


async def _refresh_products(session, conn, products: list[ProductData], counts) -> set[str]:
    """Produkte des Shops zuordnen; liefert die externen IDs, die es im Shop nicht mehr gibt."""
    rows = await _rows(session, conn.id)
    by_ext = {r.external_id: r for r in rows if r.external_id}
    by_item = {r.item_id: r for r in rows if r.item_id}
    seen: set[str] = set()
    for p in products:
        seen.add(p.external_id)
        row = by_ext.get(p.external_id)
        if row is None:
            info = await artikel.item_by_number(session, p.sku)
            if info is None and p.ean:
                info = await artikel.match_ean(session, p.ean)
            pending = by_item.get(info.id) if info else None
            if pending is not None and pending.external_id is None:
                row = pending  # freigegeben und schon im Shop: nicht doppelt anlegen
                row.external_id = p.external_id
                row.adopt_categories = True
            elif info is not None and pending is None:
                row = ShopProduct(
                    connection_id=conn.id,
                    item_id=info.id,
                    external_id=p.external_id,
                    adopt_categories=True,
                )
                session.add(row)
                by_item[info.id] = row
            else:
                row = ShopProduct(
                    connection_id=conn.id, external_id=p.external_id, adopt_categories=True
                )
                session.add(row)
            by_ext[p.external_id] = row
            counts["products_found"] += 1
        row.external_parent_id = p.parent_id
        row.is_variant = p.parent_id is not None
        row.sku = p.sku
        label = " / ".join(o for _g, o in p.options)
        row.name = (f"{p.name} ({label})" if label else p.name)[:400] or p.sku
        if row.last_error == GONE:
            row.last_error = None
    gone = set()
    for row in rows:
        if row.external_id and row.external_id not in seen:
            if row.item_id is None:
                await session.delete(row)
            else:
                row.last_error = GONE
                gone.add(row.external_id)
    await session.flush()
    return gone


async def _groups(session, rows: list[ShopProduct]):
    """Zeilen mit Artikel je Grundartikel: (Grundartikel, Variantendetails, Zeilen)."""
    groups: dict[uuid.UUID, list[tuple[ShopProduct, Any]]] = defaultdict(list)
    for row in rows:
        if row.item_id is None:
            continue
        info = await artikel.get_item(session, row.item_id)
        if info is None:
            row.last_error = "Artikel im ERP nicht gefunden"
            continue
        groups[info.parent_id or info.id].append((row, info))
    out = []
    for base_id, members in groups.items():
        base = await artikel.get_item(session, base_id)
        details = {v.info.id: v for v in await artikel.variants_of(session, base_id)}
        out.append((base, details, members))
    return out


async def _push_products(session, conn, client: Http, settings, gone: set[str], counts) -> None:
    by_item = {r.item_id: r for r in await _rows(session, conn.id) if r.item_id}
    for base, details, members in await _groups(session, list(by_item.values())):
        base_row = by_item.get(base.id)
        pending = [(r, i) for r, i in members if r.external_id is None]
        try:
            if base_row is not None and base_row.external_id is None:
                new_variants = [
                    (r, details[i.id]) for r, i in pending if i.id in details and i.id != base.id
                ]
                ext, ids = await _call(
                    client.create_product,
                    _catalog(base),
                    [_catalog(d.info, d.options) for _r, d in new_variants],
                    sales_channel_id=conn.sales_channel_id,
                    active=settings.new_products_active,
                )
                base_row.external_id = ext
                base_row.pushed_hash = _hash(_catalog(base))
                for row, detail in new_variants:
                    row.external_id = ids.get(detail.info.number)
                    row.external_parent_id = ext
                    row.is_variant = True
                    row.pushed_hash = _hash(_catalog(detail.info, detail.options))
                counts["products_created"] += 1
                await session.flush()
        except ShopError as exc:
            base_row.last_error = str(exc)
            counts["errors"] += 1
            continue
        for row, info in members:
            if row.external_id and row.external_id in gone:
                continue
            detail = details.get(info.id)
            item = _catalog(info, detail.options if detail else ())
            try:
                if row.external_id is None:
                    if base_row is None or base_row.external_id is None or detail is None:
                        row.last_error = "Grundartikel ist nicht für den Shop freigegeben"
                        continue
                    row.external_id = await _call(client.add_variant, base_row.external_id, item)
                    row.external_parent_id = base_row.external_id
                    row.is_variant = True
                    row.pushed_hash = _hash(item)
                    counts["products_created"] += 1
                elif _hash(item) != row.pushed_hash:
                    await _call(
                        client.update_product, row.external_id, item, is_variant=row.is_variant
                    )
                    row.pushed_hash = _hash(item)
                    counts["products_updated"] += 1
                row.last_error = None
            except ShopError as exc:
                row.last_error = str(exc)
                counts["errors"] += 1
    await session.flush()


async def _push_stock(session, conn, client: Http, gone: set[str], counts) -> None:
    rows = [
        r
        for r in await _rows(session, conn.id)
        if r.item_id and r.external_id and r.external_id not in gone
    ]
    if not rows:
        return
    # Grundartikel mit Varianten haben keinen eigenen Bestand
    parents = {r.external_parent_id for r in rows if r.external_parent_id}
    rows = [r for r in rows if r.external_id not in parents]
    infos = await lager.stock(session, [r.item_id for r in rows])
    for row in rows:
        info = infos.get(row.item_id)
        if info is None or not info.tracked:
            continue
        quantity = max(info.available, Decimal(0))
        if row.pushed_stock is not None and quantity == row.pushed_stock:
            continue
        try:
            await _call(client.set_stock, row.external_id, quantity)
            row.pushed_stock = quantity
            counts["stock_pushed"] += 1
        except ShopError as exc:
            row.last_error = str(exc)
            counts["errors"] += 1
    await session.flush()


# ---------- Kategorien ----------


async def categories_of(session, conn_id) -> list[ShopCategory]:
    """Kategorien einer Verbindung (ohne gelöschte), nach Lage im Baum sortierbar."""
    stmt = select(ShopCategory).where(
        ShopCategory.connection_id == conn_id, ShopCategory.deleted_at.is_(None)
    )
    return list((await session.scalars(stmt)).all())


def _positions(cats: list[CategoryData]) -> dict[str, int]:
    """Position je Kategorie aus der Verkettung „steht hinter“ des Shops."""
    by_parent: dict[str | None, list[CategoryData]] = defaultdict(list)
    for c in cats:
        by_parent[c.parent_id].append(c)
    out: dict[str, int] = {}
    for siblings in by_parent.values():
        ids = {c.external_id for c in siblings}
        following = {c.after_id: c for c in siblings if c.after_id in ids}
        order: list[CategoryData] = []
        seen: set[str] = set()
        for first in sorted((c for c in siblings if c.after_id not in ids), key=lambda c: c.name):
            current: CategoryData | None = first
            while current is not None and current.external_id not in seen:
                order.append(current)
                seen.add(current.external_id)
                current = following.get(current.external_id)
        order += [c for c in siblings if c.external_id not in seen]
        for index, c in enumerate(order):
            out[c.external_id] = index
    return out


async def _sync_categories(session, conn, client: Http, counts) -> bool:
    """Kategoriebaum abgleichen (ERP führt). Ohne Commit; falsch, wenn es nichts abzugleichen
    gibt."""
    root = await _call(client.category_root, conn.sales_channel_id)
    stmt = select(ShopCategory).where(ShopCategory.connection_id == conn.id)
    first = conn.category_root_id != root
    if first:
        # erster Abgleich oder anderer Verkaufskanal: Baum und Zuordnungen aus dem Shop
        await session.execute(delete(ShopCategory).where(ShopCategory.connection_id == conn.id))
        for product in await _rows(session, conn.id):
            product.adopt_categories = bool(product.external_id)
        conn.category_root_id = root
        await session.flush()
    rows = list((await session.scalars(stmt.execution_options(populate_existing=True))).all())
    shop = await _call(client.list_categories, root)
    positions = _positions(shop)
    by_ext = {r.external_id: r for r in rows if r.external_id}
    fresh: set[str] = set()
    for c in shop:
        row = by_ext.get(c.external_id)
        if row is None:
            row = ShopCategory(
                id=uuid.uuid4(), connection_id=conn.id, external_id=c.external_id, managed=first
            )
            session.add(row)
            rows.append(row)
            by_ext[c.external_id] = row
            fresh.add(c.external_id)
            if not first:
                counts["categories_found"] += 1
        if not row.managed or c.external_id in fresh:  # Stand aus dem Shop
            row.name = (c.name or "–")[:255]
            row.active = c.active
            row.position = positions.get(c.external_id, 0)
    for c in shop:
        row = by_ext[c.external_id]
        if not row.managed or c.external_id in fresh:
            parent = by_ext.get(c.parent_id) if c.parent_id else None
            row.parent_id = parent.id if parent else None
    # im Shop verschwunden: geführte legt das ERP wieder an, andere fallen weg
    seen = {c.external_id for c in shop}
    dropped = []
    for row in rows:
        if row.external_id and row.external_id not in seen:
            if row.managed and row.deleted_at is None:
                row.external_id = None
            else:
                dropped.append(row.id)
    await session.flush()

    # im ERP gelöscht: im Shop löschen (Unterkategorien gehen dort mit)
    by_id = {r.id: r for r in rows}
    deleted = {r.id for r in rows if r.deleted_at is not None}
    failed: set[uuid.UUID] = set()
    for row in rows:
        if row.id in deleted and row.parent_id not in deleted and row.external_id in seen:
            try:
                await _call(client.delete_category, row.external_id)
                counts["categories_deleted"] += 1
            except ShopError as exc:
                row.last_error = str(exc)
                counts["errors"] += 1
                failed.add(row.id)

    def top(row: ShopCategory) -> ShopCategory:
        while row.parent_id in deleted:
            row = by_id[row.parent_id]
        return row

    gone = {i for i in deleted if top(by_id[i]).id not in failed} | set(dropped)
    # was bleibt, aber unter einer wegfallenden Kategorie hing, rückt nach oben
    for row in rows:
        if row.id not in gone:
            while row.parent_id in gone:
                row.parent_id = by_id[row.parent_id].parent_id
    await session.flush()
    if gone:
        await session.execute(delete(ShopCategory).where(ShopCategory.id.in_(gone)))
    rows = [r for r in rows if r.id not in gone]
    if failed:
        rows = [r for r in rows if r.deleted_at is None]

    # anlegen und pflegen, von oben nach unten, je Ebene in der Reihenfolge des ERP
    current = {c.external_id: c for c in shop}
    children: dict[uuid.UUID | None, list[ShopCategory]] = defaultdict(list)
    for row in rows:
        children[row.parent_id].append(row)
    level: list[ShopCategory | None] = [None]
    while level:
        nxt: list[ShopCategory | None] = []
        for parent in level:
            siblings = sorted(
                children.get(parent.id if parent else None, []), key=lambda r: (r.position, r.name)
            )
            after: str | None = None
            for row in siblings:
                nxt.append(row)
                if row.managed:  # Reihenfolge nur unter den geführten Kategorien
                    await _write_category(client, root, row, parent, after, current, counts)
                    after = row.external_id or after
        level = nxt
    await session.flush()
    return True


async def _write_category(client, root, row, parent, after, current, counts) -> None:
    if parent is not None and parent.external_id is None:
        row.last_error = "Oberkategorie ist im Shop noch nicht angelegt"
        return
    wanted = CategoryWrite(
        name=row.name,
        parent_id=parent.external_id if parent else None,
        active=row.active,
        after_id=after,
    )
    try:
        if row.external_id is None:
            row.external_id = await _call(client.create_category, root, wanted)
            counts["categories_created"] += 1
        else:
            shop = current.get(row.external_id)
            if shop is None or (shop.name, shop.parent_id, shop.active, shop.after_id) != (
                wanted.name,
                wanted.parent_id,
                wanted.active,
                wanted.after_id,
            ):
                await _call(client.update_category, root, row.external_id, wanted)
                counts["categories_updated"] += 1
        row.last_error = None
    except ShopError as exc:
        row.last_error = str(exc)
        counts["errors"] += 1


async def _push_product_categories(session, conn, client: Http, products, gone, counts) -> None:
    """Kategorien der verknüpften Produkte (Grundartikel) schreiben; vorgefundene Produkte
    bringen ihre Kategorien aus dem Shop einmal mit."""
    cats = await categories_of(session, conn.id)
    by_ext = {c.external_id: c for c in cats if c.external_id}
    managed = {ext for ext, c in by_ext.items() if c.managed}
    in_shop = {p.external_id: set(p.category_ids) for p in products if p.parent_id is None}
    rows = [
        r
        for r in await _rows(session, conn.id)
        if r.item_id and r.external_id and not r.is_variant and r.external_id not in gone
    ]
    assigned: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    links = await session.scalars(
        select(ShopProductCategory).where(ShopProductCategory.product_id.in_([r.id for r in rows]))
    )
    for link in links:
        assigned[link.product_id].add(link.category_id)
    ext_of = {c.id: c.external_id for c in cats}
    for row in rows:
        current = in_shop.get(row.external_id, set())
        if row.adopt_categories:
            for ext in current:
                cat = by_ext.get(ext)
                if cat is not None and cat.id not in assigned[row.id]:
                    session.add(ShopProductCategory(product_id=row.id, category_id=cat.id))
                    assigned[row.id].add(cat.id)
            row.adopt_categories = False
        wanted = {ext_of[c] for c in assigned[row.id] if ext_of.get(c) in managed}
        add = sorted(wanted - current)
        remove = sorted((current & managed) - wanted)
        if not add and not remove:
            continue
        try:
            await _call(client.set_product_categories, row.external_id, add, remove)
            counts["product_categories"] += 1
        except ShopError as exc:
            row.last_error = str(exc)
            counts["errors"] += 1
    await session.flush()


async def create_category(session, conn, name: str, parent_id: uuid.UUID | None, active: bool):
    if parent_id is not None:
        await _category_of(session, conn.id, parent_id)
    siblings = [c for c in await categories_of(session, conn.id) if c.parent_id == parent_id]
    row = ShopCategory(
        connection_id=conn.id,
        parent_id=parent_id,
        name=name,
        active=active,
        position=max((c.position for c in siblings), default=-1) + 1,
    )
    session.add(row)
    await session.flush()
    return row


async def _category_of(session, conn_id, category_id) -> ShopCategory:
    row = await session.get(ShopCategory, category_id)
    if row is None or row.connection_id != conn_id or row.deleted_at is not None:
        raise ValueError("Kategorie nicht gefunden")
    return row


async def move_category(
    session, row: ShopCategory, parent_id: uuid.UUID | None, position: int
) -> None:
    """Kategorie unter `parent_id` an Stelle `position` (0 = zuerst) setzen."""
    cats = await categories_of(session, row.connection_id)
    by_id = {c.id: c for c in cats}
    check = parent_id
    while check is not None:
        if check == row.id:
            raise ValueError("Eine Kategorie kann nicht unter sich selbst stehen")
        if check not in by_id:
            raise ValueError("Oberkategorie nicht gefunden")
        check = by_id[check].parent_id
    siblings = sorted(
        (c for c in cats if c.parent_id == parent_id and c.id != row.id),
        key=lambda c: (c.position, c.name),
    )
    siblings.insert(max(0, min(position, len(siblings))), row)
    row.parent_id = parent_id
    for index, c in enumerate(siblings):
        c.position = index
    if parent_id is not None and not by_id[parent_id].managed:
        by_id[parent_id].managed = True  # wer darunter einsortiert, übernimmt die Oberkategorie
    await session.flush()


async def delete_category(session, row: ShopCategory) -> None:
    """Kategorie mit Unterkategorien löschen; im Shop beim nächsten Abgleich."""
    cats = await categories_of(session, row.connection_id)
    subtree = {row.id}
    changed = True
    while changed:
        changed = False
        for c in cats:
            if c.parent_id in subtree and c.id not in subtree:
                subtree.add(c.id)
                changed = True
    now = datetime.now(UTC)
    for c in cats:
        if c.id in subtree:
            if c.external_id is None:
                continue
            c.deleted_at = now
            c.managed = True
    unsaved = [c.id for c in cats if c.id in subtree and c.external_id is None]
    if unsaved:
        await session.execute(delete(ShopCategory).where(ShopCategory.id.in_(unsaved)))
    await session.execute(
        delete(ShopProductCategory).where(ShopProductCategory.category_id.in_(subtree))
    )
    await session.flush()


async def adopt_category(session, row: ShopCategory) -> None:
    """Kategorie aus dem Shop übernehmen (mit ihren Oberkategorien); danach führt das ERP."""
    cats = {c.id: c for c in await categories_of(session, row.connection_id)}
    current: ShopCategory | None = row
    while current is not None:
        current.managed = True
        current = cats.get(current.parent_id) if current.parent_id else None
    await session.flush()


async def set_categories(
    session, conn, product_ids: list[uuid.UUID], add: list[uuid.UUID], remove: list[uuid.UUID]
) -> int:
    """Kategorien von Produkten (Grundartikel mit Artikel im ERP) ändern; liefert die Zahl der
    geänderten Produkte. Geschrieben wird beim nächsten Abgleich."""
    for category_id in {*add, *remove}:
        await _category_of(session, conn.id, category_id)
    rows = [
        r
        for r in await _rows(session, conn.id)
        if r.id in set(product_ids) and r.item_id and not r.is_variant
    ]
    if len(rows) != len(set(product_ids)):
        raise ValueError("Kategorien nur für Artikel im ERP, nicht für Varianten")
    ids = [r.id for r in rows]
    existing = {
        (link.product_id, link.category_id)
        for link in await session.scalars(
            select(ShopProductCategory).where(ShopProductCategory.product_id.in_(ids))
        )
    }
    if remove:
        await session.execute(
            delete(ShopProductCategory).where(
                ShopProductCategory.product_id.in_(ids),
                ShopProductCategory.category_id.in_(remove),
            )
        )
    for row in rows:
        for category_id in add:
            if (row.id, category_id) not in existing and category_id not in remove:
                session.add(ShopProductCategory(product_id=row.id, category_id=category_id))
    await session.flush()
    return len(rows)


# ---------- Bestellungen ----------


def _tax(rate: Decimal | None) -> int | None:
    return int(rate) if rate is not None and rate in TAX_RATES else None


def _when(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.astimezone()  # ohne Zeitzone (PrestaShop) ist es die Ortszeit des Shops


def _party_data(order: OrderData) -> dict[str, Any]:
    b = order.billing
    company = (b.company or "").strip()
    data: dict[str, Any] = {
        "kind": "company" if company else "person",
        "email": order.email,
        "phone": b.phone,
        "vat_id": order.vat_id or None,
        "is_customer": True,
    }
    if company:
        data["company_name"] = company
        if b.last_name:
            data["contacts"] = [
                {
                    "first_name": b.first_name,
                    "last_name": b.last_name,
                    "email": order.email,
                    "is_primary": True,
                }
            ]
    else:
        data["first_name"] = b.first_name
        data["last_name"] = b.last_name
    if b.street and b.zip_code and b.city:
        data["addresses"] = [
            {
                "kind": "billing",
                "street": b.street,
                "street2": b.extra,
                "postal_code": b.zip_code,
                "city": b.city,
                "country": (b.country or "DE").upper(),
                "is_default": True,
            }
        ]
    return data


async def _party_for(session, conn, order: OrderData) -> tuple[uuid.UUID | None, str | None]:
    key = order.customer_key()
    if key:
        known = await session.scalar(
            select(ShopCustomer.party_id).where(
                ShopCustomer.connection_id == conn.id, ShopCustomer.external_id == key
            )
        )
        if known:
            return known, None
    party_id = None
    if order.email:
        ids = {m.party.id for m in await core_api.party_by_email(session, order.email)}
        if len(ids) > 1:
            return None, f"Die E-Mail {order.email} passt zu mehreren Kunden"
        party_id = ids.pop() if ids else None
    if party_id is None:
        data = _party_data(order)
        if not (data.get("company_name") or data.get("last_name")):
            return None, "Kunde ohne Namen"
        contacts = data.pop("contacts", [])
        try:
            async with session.begin_nested():
                party_id = (
                    await core_api.create_party(session, data=data, contacts=contacts)
                ).party_id
        except core_api.ImportRejected as exc:
            return None, "Kunde: " + "; ".join(exc.messages)
    if key:
        session.add(ShopCustomer(connection_id=conn.id, external_id=key, party_id=party_id))
        await session.flush()
    return party_id, None


async def _order_lines(session, conn, order: OrderData) -> tuple[list[dict], list[str]]:
    lines: list[dict] = []
    missing: list[str] = []
    for line in order.lines:
        price = line.unit_price_gross.quantize(Decimal("0.0001"))
        if line.kind != "product":
            lines.append(
                {
                    "kind": "free",
                    "name": line.name[:200],
                    "quantity": line.quantity,
                    "unit_price_gross": price,
                    "tax_rate": _tax(line.tax_rate),
                }
            )
            continue
        item_id = None
        if line.external_id:
            item_id = await session.scalar(
                select(ShopProduct.item_id).where(
                    ShopProduct.connection_id == conn.id,
                    ShopProduct.external_id == line.external_id,
                )
            )
        if item_id is None and line.sku:
            info = await artikel.item_by_number(session, line.sku)
            item_id = info.id if info else None
        if item_id is None:
            missing.append(f"{line.name} ({line.sku or 'ohne Artikelnummer'})")
            continue
        lines.append(
            {
                "kind": "item",
                "item_id": item_id,
                "quantity": line.quantity,
                "unit_price_gross": price,
                "tax_rate": _tax(line.tax_rate),
            }
        )
    return lines, missing


def _review(row: ShopOrder, order: OrderData, message: str, counts) -> None:
    row.state = "review"
    row.message = message
    row.data = order_to_json(order)
    counts["orders_review"] += 1


def _errors(exc: Exception) -> str:
    if isinstance(exc, RequestValidationError):
        return "; ".join(str(e.get("msg")) for e in exc.errors())[:500]
    return str(exc)[:500]


async def _import(app_settings, session, settings, conn, row: ShopOrder, order: OrderData, counts):
    party_id, problem = await _party_for(session, conn, order)
    if party_id is None:
        return _review(row, order, problem or "Kunde nicht gefunden", counts)
    lines, missing = await _order_lines(session, conn, order)
    if missing:
        return _review(row, order, "Artikel nicht zugeordnet: " + ", ".join(missing), counts)
    if not lines:
        return _review(row, order, "Bestellung ohne Positionen", counts)
    delivery = "\n".join(order.shipping.lines()) if order.shipping else None
    ordered = _when(order.ordered_at)
    try:
        async with session.begin_nested():
            created = await auftraege.create_order(
                session,
                app_settings,
                party_id=party_id,
                lines=lines,
                order_date=ordered.date() if ordered else None,
                customer_reference=(order.number or order.external_id)[:100],
                subject=f"Shop-Bestellung {order.number or order.external_id} ({conn.name})"[:200],
                delivery_address=(delivery or None) and delivery[:1000],
            )
    except (ValueError, RequestValidationError) as exc:
        return _review(row, order, f"Auftrag nicht angelegt: {_errors(exc)}", counts)
    message = None
    if order.total_gross is not None and abs(created.total_gross - order.total_gross) > TOLERANCE:
        message = (
            f"Summe weicht ab: Shop {order.total_gross} €, Auftrag {created.total_gross} € – "
            "Entwurf bitte prüfen"
        )
    elif settings.auto_confirm_orders:
        try:
            async with session.begin_nested():
                await auftraege.confirm_order(session, app_settings, created.id)
            counts["orders_confirmed"] += 1
        except ValueError as exc:
            message = f"Nicht bestätigt: {exc}"
    row.state = "imported"
    row.order_id = created.id
    row.message = message
    row.data = None
    counts["orders_imported"] += 1


def _fill(row: ShopOrder, order: OrderData) -> None:
    row.number = (order.number or "")[:100] or None
    row.ordered_at = _when(order.ordered_at)
    name = order.billing.company or order.billing.person() or order.email
    row.customer_name = (name or "")[:300] or None
    row.total_gross = order.total_gross
    row.shop_state = order.state
    row.payment_state = (order.payment_state or "")[:50] or None


async def _handle_order(app_settings, session, settings, conn, row, order, counts) -> None:
    _fill(row, order)
    if row.state == "imported":
        if order.state == "cancelled" and row.message != CANCELLED_AFTER:
            row.message = CANCELLED_AFTER
            counts["orders_cancelled"] += 1
        return
    if order.state == "cancelled":
        row.state, row.message, row.data = "skipped", "Im Shop storniert", None
        return
    await _import(app_settings, session, settings, conn, row, order, counts)


async def _sync_orders(app_settings, session, settings, conn, client: Http, counts) -> None:
    if conn.orders_since is None:
        counts["hint_no_since"] = 1
        return
    started = datetime.now(UTC)
    changed_after = conn.orders_watermark - OVERLAP if conn.orders_watermark else None
    orders = await _call(client.list_orders, conn.orders_since, changed_after)
    fetched = set()
    for order in orders:
        fetched.add(order.external_id)
        row = await session.scalar(
            select(ShopOrder).where(
                ShopOrder.connection_id == conn.id, ShopOrder.external_id == order.external_id
            )
        )
        if row is None:
            row = ShopOrder(connection_id=conn.id, external_id=order.external_id, state="review")
            session.add(row)
            counts["orders_new"] += 1
        await _handle_order(app_settings, session, settings, conn, row, order, counts)
        await session.flush()
    # wartende Bestellungen erneut versuchen (z. B. nach einer Zuordnung von Hand)
    waiting = (
        await session.scalars(
            select(ShopOrder).where(
                ShopOrder.connection_id == conn.id,
                ShopOrder.state == "review",
                ShopOrder.data.is_not(None),
            )
        )
    ).all()
    for row in waiting:
        if row.external_id not in fetched:
            await _import(
                app_settings, session, settings, conn, row, order_from_json(row.data), counts
            )
    conn.orders_watermark = started
    await session.flush()


async def retry_order(app_settings, session, conn: ShopConnection, row: ShopOrder) -> None:
    """Wartende Bestellung erneut übernehmen (nach Zuordnung von Kunde oder Artikel)."""
    if row.state != "review" or not row.data:
        raise ValueError("Die Bestellung wartet nicht auf Klärung")
    settings = await core_api.module_settings(session, app_settings, ShopSettings)
    counts: dict[str, int] = defaultdict(int)
    await _import(app_settings, session, settings, conn, row, order_from_json(row.data), counts)


async def assign_customer(session, conn: ShopConnection, row: ShopOrder, party_id) -> None:
    """Kunden einer wartenden Bestellung von Hand festlegen (gilt für künftige Bestellungen
    desselben Shop-Kunden)."""
    if not row.data:
        raise ValueError("Die Bestellung wartet nicht auf Klärung")
    key = order_from_json(row.data).customer_key()
    if not key:
        raise ValueError("Die Bestellung nennt weder Kundenkonto noch E-Mail")
    existing = await session.scalar(
        select(ShopCustomer).where(
            ShopCustomer.connection_id == conn.id, ShopCustomer.external_id == key
        )
    )
    if existing is None:
        session.add(ShopCustomer(connection_id=conn.id, external_id=key, party_id=party_id))
    else:
        existing.party_id = party_id
    await session.flush()


async def _push_status(session, conn, client: Http, counts) -> None:
    rows = (
        await session.scalars(
            select(ShopOrder).where(
                ShopOrder.connection_id == conn.id,
                ShopOrder.state == "imported",
                ShopOrder.order_id.is_not(None),
                ShopOrder.status_pushed_at.is_(None),
            )
        )
    ).all()
    for row in rows:
        info = await auftraege.get_order(session, row.order_id)
        if info is None or info.status != "done" or row.shop_state in ("completed", "cancelled"):
            continue
        try:
            await _call(client.set_fulfilled, row.external_id)
            row.status_pushed_at = datetime.now(UTC)
            counts["status_pushed"] += 1
        except ShopError as exc:
            row.message = f"Status nicht gemeldet: {exc}"[:500]
            counts["errors"] += 1
    await session.flush()


# ---------- Lauf ----------


async def sync_connection(app_settings, session, conn: ShopConnection) -> dict[str, int]:
    """Einen Shop abgleichen; liefert Zähler. Ohne Commit. SyncBusy, wenn gerade ein anderer
    Lauf dieselbe Verbindung abgleicht."""
    busy = not await session.scalar(
        text("SELECT pg_try_advisory_xact_lock(hashtext(:key))"), {"key": f"shop:{conn.id}"}
    )
    if busy:
        raise SyncBusy("Der Abgleich dieser Verbindung läuft gerade")
    settings = await core_api.module_settings(session, app_settings, ShopSettings)
    client = make_client(app_settings, conn)
    counts: dict[str, int] = defaultdict(int)
    products = await _call(client.list_products)
    gone = await _refresh_products(session, conn, products, counts)
    if client.catalog and settings.push_products:
        await _push_products(session, conn, client, settings, gone, counts)
    if client.catalog and settings.push_categories and conn.sales_channel_id:
        if await _sync_categories(session, conn, client, counts):
            await _push_product_categories(session, conn, client, products, gone, counts)
    if settings.push_stock:
        await _push_stock(session, conn, client, gone, counts)
    if settings.pull_orders:
        await _sync_orders(app_settings, session, settings, conn, client, counts)
    if settings.push_status:
        await _push_status(session, conn, client, counts)
    conn.last_sync_at = datetime.now(UTC)
    conn.last_error = None
    conn.last_result = dict(counts)
    await session.flush()
    return dict(counts)


def error_text(exc: Exception) -> str:
    """Fehler für die Oberfläche: Meldungen der Adapter (ohne Zugangsdaten), sonst allgemein."""
    if isinstance(exc, ShopError | SyncBusy | ValueError):
        return str(exc)[:500]
    return "Abgleich gescheitert (siehe Protokoll des Workers)"


async def sync_job(session, settings) -> int | None:
    """Hintergrundaufgabe: alle aktiven Verbindungen abgleichen, jede in eigener Transaktion."""
    conns = (
        await session.scalars(select(ShopConnection).where(ShopConnection.enabled.is_(True)))
    ).all()
    total = 0
    for conn_id in [c.id for c in conns]:
        conn = await session.get(ShopConnection, conn_id)
        if conn is None:
            continue
        try:
            counts = await sync_connection(settings, session, conn)
            total += counts.get("orders_imported", 0) + counts.get("products_created", 0)
            await session.commit()
        except SyncBusy:
            await session.rollback()
        except Exception as exc:  # noqa: BLE001 – eine Verbindung darf die anderen nicht stoppen
            await session.rollback()
            session.expunge_all()
            fresh = await session.get(ShopConnection, conn_id)
            if fresh is not None:
                fresh.last_error = error_text(exc)
                fresh.last_sync_at = datetime.now(UTC)
                await session.commit()
            log.exception("Shop-Verbindung %s ließ sich nicht abgleichen", conn_id)
    return total or None
