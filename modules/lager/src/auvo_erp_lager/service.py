"""Fachlogik Lager: Bestand, Bewegungen, Wareneingang, Inventur.

Alle Funktionen arbeiten im Mandanten der Sitzung und committen nicht. Fachliche Fehler
melden sie als `Invalid` (Eingabe, 422) oder `Conflict` (Zustand, 409).
"""

import hashlib
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from auvo_erp import core_api
from auvo_erp_artikel import public as artikel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from . import purchases
from .models import (
    LagerInventory,
    LagerInventoryLine,
    LagerMovement,
    LagerReceipt,
    LagerReceiptLine,
    LagerStockItem,
)

NUMBER_RANGE = "lager.wareneingang"
MAX_FILE_SIZE = 20 * 1024 * 1024
QTY = Decimal("0.001")
ZERO = Decimal("0")
BERLIN = ZoneInfo("Europe/Berlin")


class Invalid(ValueError):
    """Eingabe passt nicht (422); `field` benennt das Feld, wenn bekannt."""

    def __init__(self, message: str, field: tuple | None = None):
        super().__init__(message)
        self.field = field


class Conflict(Exception):
    """Aktion passt nicht zum Zustand (409)."""


def today() -> date:
    return datetime.now(BERLIN).date()


def now() -> datetime:
    return datetime.now(UTC)


def qty(value: Decimal) -> Decimal:
    return Decimal(value).quantize(QTY)


def qty_text(value: Decimal) -> str:
    """Menge für Meldungen und Listen: ohne überflüssige Nachkommastellen, deutsches Komma."""
    text = format(Decimal(value).quantize(QTY).normalize(), "f")
    return text.replace(".", ",")


# ---------- Artikel ----------


@dataclass(frozen=True)
class Settings:
    """Lagerangaben eines Artikels (Standard, wenn keine Zeile existiert)."""

    tracked: bool = True
    min_stock: Decimal | None = None
    bin: str | None = None
    note: str | None = None


async def stockable(session: AsyncSession, item_id: uuid.UUID) -> artikel.ItemInfo:
    """Artikel, der einen Bestand haben kann: Produkt ohne Varianten oder eine Variante."""
    info = await artikel.get_item(session, item_id)
    if info is None:
        raise LookupError("Artikel nicht gefunden")
    if info.kind != "product":
        raise Invalid("Leistungen haben keinen Bestand")
    if info.parent_id is None and await variants_of(session, item_id):
        raise Invalid("Der Bestand wird je Variante geführt")
    return info


async def variants_of(session: AsyncSession, item_id: uuid.UUID) -> list[artikel.ItemInfo]:
    """Aktive Varianten eines Grundartikels (leer, wenn er keine hat)."""
    found, _total = await artikel.list_products(session, parent_id=item_id, limit=500)
    return [v for v in found if v.id != item_id]


async def all_products(
    session: AsyncSession, *, category_id: uuid.UUID | None = None, q: str = ""
) -> list[artikel.ItemInfo]:
    """Alle lagerfähigen Artikel (seitenweise geholt)."""
    result: list[artikel.ItemInfo] = []
    while True:
        page, total = await artikel.list_products(
            session, q=q, category_id=category_id, limit=500, offset=len(result)
        )
        result.extend(page)
        if not page or len(result) >= total:
            return result


async def products_by_id(
    session: AsyncSession, ids: Iterable[uuid.UUID], *, include_archived: bool = True
) -> dict[uuid.UUID, artikel.ItemInfo]:
    wanted = list(dict.fromkeys(ids))
    if not wanted:
        return {}
    found, _ = await artikel.list_products(
        session, ids=wanted, include_archived=include_archived, limit=len(wanted)
    )
    return {i.id: i for i in found}


# ---------- Bestand ----------


async def stock_of(
    session: AsyncSession, item_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, Decimal]:
    """Bestand je Artikel (fehlende = 0)."""
    ids = list(item_ids)
    result = dict.fromkeys(ids, ZERO)
    if not ids:
        return result
    rows = await session.execute(
        select(LagerMovement.item_id, func.sum(LagerMovement.quantity))
        .where(LagerMovement.item_id.in_(ids))
        .group_by(LagerMovement.item_id)
    )
    for item_id, total in rows.all():
        result[item_id] = Decimal(total)
    return result


async def all_stock(session: AsyncSession) -> dict[uuid.UUID, Decimal]:
    """Bestand aller Artikel mit Bewegungen (auch 0)."""
    rows = await session.execute(
        select(LagerMovement.item_id, func.sum(LagerMovement.quantity)).group_by(
            LagerMovement.item_id
        )
    )
    return {i: Decimal(t) for i, t in rows.all()}


async def settings_of(
    session: AsyncSession, item_ids: Sequence[uuid.UUID] | None = None
) -> dict[uuid.UUID, Settings]:
    """Lagerangaben je Artikel (nur vorhandene Zeilen; None = alle)."""
    stmt = select(LagerStockItem)
    if item_ids is not None:
        ids = list(item_ids)
        if not ids:
            return {}
        stmt = stmt.where(LagerStockItem.item_id.in_(ids))
    return {
        r.item_id: Settings(r.tracked, r.min_stock, r.bin, r.note)
        for r in await session.scalars(stmt)
    }


async def save_settings(
    session: AsyncSession,
    item_id: uuid.UUID,
    *,
    tracked: bool,
    min_stock: Decimal | None,
    bin: str | None,
    note: str | None,
) -> LagerStockItem:
    await stockable(session, item_id)
    row = await session.scalar(select(LagerStockItem).where(LagerStockItem.item_id == item_id))
    if row is None:
        row = LagerStockItem(item_id=item_id)
        session.add(row)
    row.tracked = tracked
    row.min_stock = qty(min_stock) if min_stock is not None else None
    row.bin = (bin or "").strip() or None
    row.note = (note or "").strip() or None
    await session.flush()
    return row


def negative_warning(number: str, name: str, stock: Decimal) -> str:
    return f"{number} {name}: Bestand jetzt {qty_text(stock)} (negativ)"


async def add_movement(
    session: AsyncSession,
    *,
    item_id: uuid.UUID,
    quantity: Decimal,
    kind: str,
    movement_date: date,
    reason: str | None = None,
    source: str | None = None,
    source_id: uuid.UUID | None = None,
    source_label: str | None = None,
    user_id: uuid.UUID | None = None,
    reason_kind: str | None = None,
    reverses_id: uuid.UUID | None = None,
) -> LagerMovement:
    movement = LagerMovement(
        item_id=item_id,
        quantity=qty(quantity),
        kind=kind,
        movement_date=movement_date,
        reason=reason,
        reason_kind=reason_kind,
        reverses_id=reverses_id,
        source=source,
        source_id=source_id,
        source_label=source_label,
        created_by=user_id,
    )
    session.add(movement)
    return movement


async def correct(
    session: AsyncSession,
    item_id: uuid.UUID,
    *,
    quantity: Decimal,
    reason: str | None,
    movement_date: date | None,
    user_id: uuid.UUID | None,
    reason_kind: str = "correction",
) -> tuple[LagerMovement, Decimal, list[str]]:
    """Umbuchung von Hand (Eigenverbrauch, Bruch/Schwund, Muster, Korrektur, Sonstiges) mit
    Notiz; bei „Sonstiges“ ist die Notiz Pflicht. Rückgabe: Bewegung, neuer Bestand,
    Warnungen."""
    info = await stockable(session, item_id)
    if qty(quantity) == 0:
        raise Invalid("Die Menge darf nicht 0 sein", ("body", "quantity"))
    reason = (reason or "").strip() or None
    if reason_kind == "other" and not reason:
        raise Invalid("Bitte den Grund beschreiben", ("body", "reason"))
    day = movement_date or today()
    if day > today():
        raise Invalid("Das Datum liegt in der Zukunft", ("body", "movement_date"))
    movement = await add_movement(
        session,
        item_id=item_id,
        quantity=quantity,
        kind="correction",
        movement_date=day,
        reason=reason,
        reason_kind=reason_kind,
        user_id=user_id,
    )
    await session.flush()
    stock = (await stock_of(session, [item_id]))[item_id]
    warnings = [negative_warning(info.number, info.display_name, stock)] if stock < 0 else []
    return movement, stock, warnings


async def reverse(
    session: AsyncSession, movement_id: uuid.UUID, user_id: uuid.UUID | None
) -> tuple[LagerMovement, Decimal, list[str]]:
    """Umbuchung stornieren: Gegenbuchung mit heutigem Datum und Verweis auf die Bewegung.
    Nur Umbuchungen von Hand, jede höchstens einmal, ein Storno selbst nicht."""
    original = await session.get(LagerMovement, movement_id)
    if original is None:
        raise LookupError(movement_id)
    if original.kind != "correction":
        raise Invalid("Nur Umbuchungen lassen sich hier stornieren")
    if original.reverses_id is not None:
        raise Invalid("Ein Storno lässt sich nicht stornieren")
    done = await session.scalar(
        select(LagerMovement.id).where(LagerMovement.reverses_id == movement_id)
    )
    if done is not None:
        raise Invalid("Die Umbuchung ist schon storniert")
    info = await stockable(session, original.item_id)
    movement = await add_movement(
        session,
        item_id=original.item_id,
        quantity=-original.quantity,
        kind="correction",
        movement_date=today(),
        reason=f"Storno der Umbuchung vom {original.movement_date:%d.%m.%Y}",
        reason_kind=original.reason_kind,
        reverses_id=original.id,
        user_id=user_id,
    )
    await session.flush()
    stock = (await stock_of(session, [original.item_id]))[original.item_id]
    warnings = [negative_warning(info.number, info.display_name, stock)] if stock < 0 else []
    return movement, stock, warnings


# ---------- Wareneingang ----------


@dataclass(frozen=True)
class LineData:
    item_id: uuid.UUID
    quantity: Decimal
    note: str | None = None


async def set_lines(
    session: AsyncSession, receipt: LagerReceipt, lines: Sequence[LineData]
) -> None:
    """Positionen eines Entwurfs ersetzen; Nummer und Bezeichnung der Artikel als Kopie."""
    errors: list[tuple[tuple, str]] = []
    infos: list[artikel.ItemInfo | None] = []
    for i, line in enumerate(lines):
        try:
            infos.append(await stockable(session, line.item_id))
        except LookupError:
            infos.append(None)
            errors.append((("body", "lines", i, "item_id"), "Artikel nicht gefunden"))
        except Invalid as exc:
            infos.append(None)
            errors.append((("body", "lines", i, "item_id"), str(exc)))
        if qty(line.quantity) <= 0:
            errors.append((("body", "lines", i, "quantity"), "Die Menge muss größer als 0 sein"))
    if errors:
        core_api.raise_errors(errors)
    receipt.lines.clear()
    await session.flush()
    for pos, (line, info) in enumerate(zip(lines, infos, strict=True), start=1):
        assert info is not None
        receipt.lines.append(
            LagerReceiptLine(
                position=pos,
                item_id=line.item_id,
                item_number=info.number,
                item_name=info.display_name[:400],
                quantity=qty(line.quantity),
                note=(line.note or "").strip() or None,
            )
        )


def ensure_draft(receipt: LagerReceipt) -> None:
    if receipt.status != "draft":
        raise Conflict("Ein gebuchter Wareneingang lässt sich nicht mehr ändern")


async def book_receipt(
    session: AsyncSession, receipt: LagerReceipt, user_id: uuid.UUID | None
) -> None:
    """Wareneingang buchen: Nummer vergeben, je Position ein Zugang."""
    ensure_draft(receipt)
    if not receipt.lines:
        raise Invalid("Der Wareneingang hat keine Positionen")
    if receipt.receipt_date > today():
        raise Invalid("Das Eingangsdatum liegt in der Zukunft", ("body", "receipt_date"))
    receipt.number = await core_api.issue_number(session, NUMBER_RANGE)
    receipt.status = "booked"
    receipt.booked_at = now()
    receipt.booked_by = user_id
    for line in receipt.lines:
        await add_movement(
            session,
            item_id=line.item_id,
            quantity=line.quantity,
            kind="receipt",
            movement_date=receipt.receipt_date,
            reason=line.note,
            source="lager.receipt",
            source_id=receipt.id,
            source_label=receipt.number,
            user_id=user_id,
        )
    await session.flush()
    await purchases.notify(session, receipt)


async def cancel_receipt(
    session: AsyncSession, receipt: LagerReceipt, reason: str, user_id: uuid.UUID | None
) -> list[str]:
    """Gebuchten Wareneingang stornieren: Gegenbuchung je Position. Warnungen bei negativem
    Bestand danach."""
    if receipt.status != "booked":
        raise Conflict("Nur gebuchte Wareneingänge lassen sich stornieren")
    reason = (reason or "").strip()
    if not reason:
        raise Invalid("Bitte einen Grund angeben", ("body", "reason"))
    receipt.status = "cancelled"
    receipt.cancelled_at = now()
    receipt.cancelled_by = user_id
    receipt.cancel_reason = reason
    for line in receipt.lines:
        await add_movement(
            session,
            item_id=line.item_id,
            quantity=-line.quantity,
            kind="receipt",
            movement_date=today(),
            reason=f"Storno: {reason}",
            source="lager.receipt",
            source_id=receipt.id,
            source_label=receipt.number,
            user_id=user_id,
        )
    await session.flush()
    await purchases.notify(session, receipt)
    stock = await stock_of(session, [line.item_id for line in receipt.lines])
    seen: set[uuid.UUID] = set()
    warnings = []
    for line in receipt.lines:
        if line.item_id not in seen and stock[line.item_id] < 0:
            warnings.append(negative_warning(line.item_number, line.item_name, stock[line.item_id]))
        seen.add(line.item_id)
    return warnings


def sniff(data: bytes) -> str | None:
    """Erlaubte Formate für den Lieferschein-Scan am Inhalt erkennen."""
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    return None


async def attach_scan(
    session: AsyncSession,
    settings,
    receipt: LagerReceipt,
    *,
    filename: str,
    data: bytes,
    user_id: uuid.UUID | None,
) -> None:
    """Scan des Lieferscheins ablegen (PDF, PNG, JPEG, höchstens 20 MB). Im Entwurf ersetzt er
    einen vorhandenen; nach dem Buchen nur, wenn noch keiner da ist."""
    if receipt.status != "draft" and receipt.file_id is not None:
        raise Conflict("Der Scan eines gebuchten Wareneingangs lässt sich nicht ersetzen")
    if receipt.status == "cancelled":
        raise Conflict("Der Wareneingang ist storniert")
    if not data:
        raise Invalid("Die Datei ist leer", ("body", "file"))
    if len(data) > MAX_FILE_SIZE:
        raise Invalid("Die Datei ist größer als 20 MB", ("body", "file"))
    content_type = sniff(data)
    if content_type is None:
        raise Invalid("Nur PDF, PNG oder JPEG", ("body", "file"))
    old = receipt.file_id
    name = (filename or "lieferschein").strip()[-200:] or "lieferschein"
    stored = await core_api.save_file(
        session, settings, filename=name, data=data, content_type=content_type, created_by=user_id
    )
    receipt.file_id = stored.id
    receipt.file_name = name
    receipt.file_sha256 = hashlib.sha256(data).hexdigest()
    await session.flush()
    if old is not None:
        await core_api.delete_file(session, old)


async def remove_scan(session: AsyncSession, receipt: LagerReceipt) -> None:
    ensure_draft(receipt)
    old = receipt.file_id
    receipt.file_id = None
    receipt.file_name = None
    receipt.file_sha256 = None
    await session.flush()
    if old is not None:
        await core_api.delete_file(session, old)


async def delete_receipt(session: AsyncSession, receipt: LagerReceipt) -> None:
    ensure_draft(receipt)
    old = receipt.file_id
    await session.delete(receipt)
    await session.flush()
    if old is not None:
        await core_api.delete_file(session, old)


# ---------- Inventur ----------


async def open_inventory(session: AsyncSession) -> LagerInventory | None:
    return await session.scalar(select(LagerInventory).where(LagerInventory.status == "open"))


async def start_inventory(
    session: AsyncSession,
    *,
    category_id: uuid.UUID | None,
    count_date: date | None,
    note: str | None,
    user_id: uuid.UUID | None,
) -> LagerInventory:
    """Inventur starten: alle geführten Artikel (oder eine Warengruppe) mit dem Bestand von
    jetzt als Soll, sortiert nach Lagerplatz und Nummer."""
    if await open_inventory(session) is not None:
        raise Conflict("Es läuft schon eine Inventur; bitte zuerst abschließen oder verwerfen")
    category_name = None
    if category_id is not None:
        names = {c.id: c.name for c in await artikel.categories(session)}
        if category_id not in names:
            raise Invalid("Warengruppe nicht gefunden", ("body", "category_id"))
        category_name = names[category_id]
    products = await all_products(session, category_id=category_id)
    config = await settings_of(session, [p.id for p in products])
    products = [p for p in products if config.get(p.id, Settings()).tracked]
    if not products:
        raise Invalid("Keine geführten Artikel für diese Inventur")
    stock = await stock_of(session, [p.id for p in products])

    def order(p: artikel.ItemInfo) -> tuple:
        bin_ = config.get(p.id, Settings()).bin
        return (bin_ is None, (bin_ or "").lower(), p.number)

    inv = LagerInventory(
        category_id=category_id,
        category_name=category_name,
        count_date=count_date or today(),
        note=(note or "").strip() or None,
        started_by=user_id,
    )
    for pos, p in enumerate(sorted(products, key=order), start=1):
        inv.lines.append(
            LagerInventoryLine(
                position=pos,
                item_id=p.id,
                item_number=p.number,
                item_name=p.display_name[:400],
                bin=config.get(p.id, Settings()).bin,
                expected=qty(stock[p.id]),
            )
        )
    session.add(inv)
    await session.flush()
    return inv


def ensure_open(inv: LagerInventory) -> None:
    if inv.status != "open":
        raise Conflict("Die Inventur ist abgeschlossen")


def count_line(
    inv: LagerInventory, line: LagerInventoryLine, counted: Decimal | None, user_id
) -> None:
    ensure_open(inv)
    if counted is not None and counted < 0:
        raise Invalid("Die gezählte Menge darf nicht negativ sein", ("body", "counted"))
    line.counted = qty(counted) if counted is not None else None
    line.counted_by = user_id if counted is not None else None
    line.counted_at = now() if counted is not None else None


async def close_inventory(
    session: AsyncSession, inv: LagerInventory, user_id: uuid.UUID | None
) -> tuple[int, int]:
    """Inventur abschließen: Für jede gezählte Position die Differenz zum Bestand von jetzt
    buchen (Bewegungen seit dem Start bleiben so erhalten). Nicht gezählte Positionen bleiben
    unverändert. Rückgabe: (gebuchte Differenzen, nicht gezählte Positionen)."""
    ensure_open(inv)
    counted = [line for line in inv.lines if line.counted is not None]
    if not counted:
        raise Invalid("Es wurde noch nichts gezählt")
    stock = await stock_of(session, [line.item_id for line in counted])
    booked = 0
    for line in counted:
        diff = qty(line.counted - stock[line.item_id])
        line.booked = diff
        if diff != 0:
            booked += 1
            await add_movement(
                session,
                item_id=line.item_id,
                quantity=diff,
                kind="inventory",
                movement_date=inv.count_date,
                reason=f"Inventur: gezählt {qty_text(line.counted)}",
                source="lager.inventory",
                source_id=inv.id,
                source_label=f"Inventur {inv.count_date:%d.%m.%Y}",
                user_id=user_id,
            )
    inv.status = "closed"
    inv.closed_at = now()
    inv.closed_by = user_id
    await session.flush()
    return booked, len(inv.lines) - len(counted)
