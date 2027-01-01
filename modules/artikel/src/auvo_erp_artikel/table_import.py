"""Import von Artikeln und Leistungen aus CSV und Excel (seit 0.92), angemeldet mit
`ctx.add_import`. Es gelten die Regeln der API (`api.new_item`, `api.apply_patch`).

Varianten (seit 0.93) nennen in der Spalte „Grundartikel“ dessen Nummer und haben je Merkmal eine
Spalte. Merkmale, Ausprägungen und ein fehlender Grundartikel werden angelegt. Der Preis folgt dem
Grundartikel, solange er gleich ist oder fehlt, sonst gilt er als von Hand gesetzt."""

import re
import uuid
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from auvo_erp import core_api
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from . import api, importer, pricing
from .models import (
    LABELS,
    UNITS,
    Attribute,
    Category,
    Item,
    ItemOption,
    Manufacturer,
    SupplierItem,
)
from .public import learn_supplier_item
from .schemas import ItemCreate, ItemPatch

C = core_api.ImportColumn

_UNIT_NAMES = {
    "C62": ("Stk", "Stk.", "St", "St.", "Stck", "pcs", "piece", "Einheit"),
    "SET": ("Sets", "Satz"),
    "PR": ("Paare",),
    "HUR": ("Std", "Std.", "h", "Stunden", "hour"),
    "DAY": ("Tage", "d"),
    "MTR": ("m", "lfm", "lfd. m", "laufender Meter"),
    "MTK": ("m²", "m2", "qm"),
    "KGM": ("kg", "Kilo"),
    "LTR": ("l", "ltr"),
    "LS": ("pauschal", "psch", "Pausch."),
}
PRICE, SUPPLIER, VARIANTS = "Preise", "Lieferant", "Varianten"

COLUMNS = [
    C("number", "Nummer", aliases=("Artikelnummer", "Artikel-Nr.", "Artikelnr.", "ArtNr",
      "Art.-Nr.", "SKU", "Item Number"), hint="leer: nächste freie Nummer"),
    C("name", "Bezeichnung", aliases=("Name", "Artikel", "Artikelname", "Artikelbezeichnung",
      "Titel", "Produkt", "Leistung", "Kurztext"), hint="Pflicht bei neuen Artikeln"),
    C("description", "Beschreibung", "longtext", ("Langtext", "Artikelbeschreibung", "Text",
      "Description")),
    C("kind", "Art", "choice", ("Artikelart", "Typ", "Artikeltyp"), {
        "product": ("Artikel", "Ware", "Produkt", "Product", "Lagerartikel", "Material"),
        "service": ("Leistung", "Dienstleistung", "Service", "Arbeitszeit"),
      }, "Ware oder Leistung, leer: Ware"),
    C("unit", "Einheit", "choice", ("Mengeneinheit", "ME", "Unit"),
      {code: (label, *_UNIT_NAMES[code]) for code, label in UNITS.items()}, "leer: Stück"),
    C("category", "Gruppe", aliases=("Warengruppe", "Artikelgruppe", "Kategorie",
      "Dienstleistungsgruppe", "Category"), hint="neue Gruppen werden angelegt"),
    C("manufacturer", "Hersteller", aliases=("Marke", "Brand", "Manufacturer"),
      hint="neue Hersteller werden angelegt"),
    C("ean", "EAN", aliases=("GTIN", "Barcode", "EAN-Code", "EAN/GTIN")),
    C("notes", "Notizen", "longtext", ("Notiz", "Bemerkung", "Bemerkungen", "Interne Notiz")),
    C("price", "Verkaufspreis", "decimal", ("Preis", "VK", "VK-Preis", "Einzelpreis",
      "Verkaufspreis brutto", "Verkaufspreis netto", "VK brutto", "VK netto", "Bruttopreis",
      "Nettopreis", "Preis brutto", "Preis netto", "Price"), hint="netto oder brutto: siehe unten",
      group=PRICE),
    C("tax_rate", "Steuersatz", "decimal", ("MwSt", "MwSt.", "MwSt-Satz", "USt", "USt-Satz",
      "Umsatzsteuer", "Mehrwertsteuer", "Tax"), hint="0, 7 oder 19 %, leer: 19 %", group=PRICE),
    C("purchase_price_net", "Einkaufspreis netto", "decimal", ("Einkaufspreis", "EK", "EK netto",
      "EK-Preis", "Einstandspreis"), group=PRICE),
    C("supplier", "Lieferant", aliases=("Lieferantenname", "Hauptlieferant", "Supplier"),
      hint="Name oder Nummer eines vorhandenen Lieferanten", group=SUPPLIER),
    C("supplier_number", "Artikelnummer des Lieferanten", aliases=("Lieferantenartikelnummer",
      "Lieferanten-Artikelnummer", "Lieferanten-Art.-Nr.", "Bestellnummer", "Hersteller-Nr."),
      group=SUPPLIER),
    C("parent", "Grundartikel", aliases=("Grundartikelnummer", "Nummer des Grundartikels",
      "Hauptartikel", "Hauptartikelnummer", "Vaterartikel", "Stammartikel", "Parent SKU", "Parent"),
      hint="Nummer des Grundartikels, nur bei Varianten", group=VARIANTS),
]  # fmt: skip

OPTIONS = (
    core_api.ImportOption(
        "price",
        "Verkaufspreise in der Datei sind",
        {"gross": "brutto (mit Umsatzsteuer)", "net": "netto (ohne Umsatzsteuer)"},
        "gross",
        "AuVo speichert Bruttopreise, netto wird mit dem Steuersatz umgerechnet. "
        "Kleinunternehmer wählen brutto.",
    ),
)

_PLAIN = ("name", "description", "kind", "unit", "ean", "notes", "purchase_price_net")
# Angaben, die Varianten vom Grundartikel übernehmen
_INHERITED = ("name", "description", "kind", "unit", "tax_rate", "category", "manufacturer")
_COMPARED = (*_PLAIN, "tax_rate", "price_gross", "category_id", "manufacturer_id", "custom")


def normal(text: str) -> str:
    return " ".join(text.split()).casefold()


async def item_columns(session: AsyncSession) -> list[core_api.ImportColumn]:
    names = await session.scalars(
        select(Attribute.name)
        .where(Attribute.archived_at.is_(None))
        .order_by(Attribute.position, Attribute.name)
    )
    taken = {normal(n) for c in COLUMNS for n in (c.label, *c.aliases)}
    known = {normal(n): n for n in reversed(list(names)) if normal(n) not in taken}
    attribute = C(
        "attribute",
        "Merkmal (Name aus der Überschrift)",
        aliases=tuple(reversed(known.values())) or ("Größe", "Farbe"),
        hint="je Merkmal eine Spalte, z. B. Größe und Farbe; Neues wird angelegt",
        group=VARIANTS,
        repeat=True,
    )
    return [*COLUMNS, attribute, *await core_api.import_custom_columns(session, api.ENTITY)]


async def _named(session: AsyncSession, model, name: str, **where: str) -> uuid.UUID:
    """Gruppe oder Hersteller nach Namen (ohne Groß-/Kleinschreibung), sonst neu."""
    if len(name) > 100:
        raise core_api.ImportRejected([f"„{name[:40]}…“ ist zu lang (höchstens 100 Zeichen)"])
    stmt = select(model).where(func.lower(model.name) == name.lower())
    for key, value in where.items():
        stmt = stmt.where(getattr(model, key) == value)
    found = (await session.scalars(stmt.order_by(model.name == name).limit(10))).all()
    if found:
        return found[-1].id  # genaue Schreibweise zuerst
    entry = model(name=name, **where)
    session.add(entry)
    await session.flush()
    return entry.id


def _tax_rate(value: Decimal) -> int:
    if 0 < value < 1:  # 0,19
        value *= 100
    if value not in (0, 7, 19):
        shown = f"{value.normalize():f}".replace(".", ",")
        raise core_api.ImportRejected([f"Steuersatz: {shown} % ist nicht möglich (0, 7 oder 19)"])
    return int(value)


async def _supplier(session: AsyncSession, text: str, messages: list[str]) -> uuid.UUID | None:
    party = await core_api.party_by_number(session, text)
    if party is not None and party.is_supplier:
        return party.id
    hits = await core_api.find_parties(session, name=text, role="supplier")
    if len(hits) == 1:
        return hits[0].party.id
    why = "gibt es mehrfach" if hits else "gibt es noch nicht"
    messages.append(f"Lieferant „{text}“ {why}, nicht zugeordnet")
    return None


async def _data(
    session: AsyncSession, v: Mapping[str, Any], item: Item | None, options: Mapping[str, str]
) -> dict[str, Any]:
    """Angaben der Zeile in der Form der API-Schemas."""
    data = {k: v[k] for k in _PLAIN if k in v}
    if "tax_rate" in v:
        data["tax_rate"] = _tax_rate(v["tax_rate"])
    if "price" in v:
        price = v["price"]
        if options["price"] == "net":
            rate = data.get("tax_rate", item.tax_rate if item else 19)
            price = price * (100 + Decimal(rate)) / 100
        data["price_gross"] = pricing.q4(price)
    if "purchase_price_net" in data:
        data["purchase_price_net"] = pricing.q4(data["purchase_price_net"])
    kind = data.get("kind") or (item.kind if item else "product")
    if "category" in v:
        data["category_id"] = await _named(session, Category, v["category"], kind=kind)
    if "manufacturer" in v:
        data["manufacturer_id"] = await _named(session, Manufacturer, v["manufacturer"])
    if custom := core_api.import_custom_values(v):
        data["custom"] = custom
    return data


def _snapshot(item: Item) -> dict[str, Any]:
    snap = {k: getattr(item, k) for k in _COMPARED}
    snap["custom"] = dict(item.custom or {})
    snap["tax_rate"] = Decimal(item.tax_rate)
    return snap


def _validated(schema, data: dict[str, Any]):
    try:
        return schema.model_validate(data)
    except ValidationError as exc:
        messages = core_api.german_errors(exc)
        for key, label in LABELS.items():
            messages = [
                f"{label}:{m.removeprefix(f'{key}:')}" if m.startswith(f"{key}:") else m
                for m in messages
            ]
        raise core_api.ImportRejected(messages) from exc


@dataclass(frozen=True)
class _Value:
    """Ausprägung, ohne Bezug zur Sitzung (bleibt nach einem abgelehnten Datensatz gültig)."""

    id: uuid.UUID
    label: str
    code: str
    order: tuple[int, str]  # Merkmal: Reihenfolge, Name


async def _attribute_value(session: AsyncSession, kind: str, name: str, label: str) -> _Value:
    """Merkmal und Ausprägung ohne Rücksicht auf Groß- und Kleinschreibung finden, sonst neu."""
    if len(name) > 100 or len(label) > 100:
        raise core_api.ImportRejected([f"Merkmal „{name[:40]}“: höchstens 100 Zeichen"])
    found = (
        await session.scalars(
            select(Attribute)
            .where(func.lower(Attribute.name) == name.lower(), Attribute.kind == kind)
            .order_by(Attribute.name == name)
            .options(selectinload(Attribute.values))
        )
    ).all()
    if found:
        name = found[-1].name
        labels = [v.label for v in found[-1].values]
        if label not in labels:
            label = next((x for x in labels if x.casefold() == label.casefold()), label)
    value = await importer._value(session, importer.VariantValue(name, label), kind)
    attribute = await session.get(Attribute, value.attribute_id)
    return _Value(value.id, value.label, value.code, (attribute.position, attribute.name))


class _Import:
    """Ein Lauf: erst Grundartikel, dann Varianten."""

    def __init__(self, run: core_api.ImportRun) -> None:
        self.run, self.session = run, run.session
        self.added: list[str] = []  # übernommene Nummern von Grundartikeln
        self.base_lines: dict[str, int] = {}  # Nummer eines Grundartikels in der Datei → Zeile
        self.values: dict[tuple[str, str, str], _Value] = {}
        self.combinations: dict[tuple[uuid.UUID, str], int] = {}
        # Merkmale, die bei den Varianten eines Grundartikels in dieser Datei vorkommen
        self.used: dict[str, dict[str, None]] = defaultdict(dict)

    async def start(self) -> None:
        bases, variants = [], []
        lines: dict[str, int] = {}
        for row in self.run.rows:
            number, parent = row.values.get("number"), row.values.get("parent")
            if number and number in lines:
                row.errors.append(f"Nummer kommt schon in Zeile {lines[number]} vor")
            elif number:
                lines[number] = row.line
            # manche Programme tragen beim Grundartikel seine eigene Nummer ein
            if parent and parent != number:
                variants.append(row)
                self.used[parent].update(dict.fromkeys(row.values.get("attribute", ())))
            else:
                bases.append(row)
                if number:
                    self.base_lines.setdefault(number, row.line)
        for row in bases:
            if row.values.get("number"):
                await self.save_item(row)
        await self.missing_bases(variants)
        await self.continue_numbers(variants)
        for row in bases:
            if not row.values.get("number"):
                await self.save_item(row)
        for row in variants:
            await self.save_variant(row)
        if any(k in r.values for r in variants for k in _INHERITED):
            self.run.notes.append(
                "Varianten übernehmen Bezeichnung, Beschreibung, Art, Einheit, Steuersatz, Gruppe "
                "und Hersteller vom Grundartikel"
            )

    async def continue_numbers(self, variants: list[core_api.ImportRow]) -> None:
        """Bevor der Nummernkreis Nummern vergibt, sonst träfe er übernommene."""
        existing = set(await self.session.scalars(select(Item.number)))
        numbers = {r.values.get("number", "") for r in variants} - existing
        plain = sorted(n for n in numbers if re.fullmatch(r"\d{1,12}", n))
        imported = [*self.added, *plain]
        if note := await core_api.continue_numbers(
            self.session, api.NUMBER_RANGE, imported, [*existing, *plain]
        ):
            self.run.notes.append(note)

    # ---------- Grundartikel und einfache Artikel ----------

    async def save_item(self, row: core_api.ImportRow) -> None:
        v = row.values
        number = v.get("number")

        async def work() -> core_api.ImportOutcome:
            item = None
            if number:
                item = await self.session.scalar(select(Item).where(Item.number == number))
            if item is not None and not self.run.update:
                return core_api.ImportOutcome(
                    "skipped", messages=[f"Nummer gibt es schon: {item.name}"]
                )
            if item is not None and item.parent_id is not None:
                return await self.change_variant(item, v)
            messages: list[str] = []
            if v.get("attribute"):
                messages.append("Merkmale ohne Grundartikel ausgelassen")
            data = await _data(self.session, v, item, self.run.options)
            if item is None:
                if not data.get("name"):
                    raise core_api.ImportRejected(["Bezeichnung fehlt"])
                item = await api.new_item(
                    self.session, _validated(ItemCreate, {**data, "number": number})
                )
                await self.session.flush()
                await self.supplier(item, v, messages)
                return core_api.ImportOutcome("created", messages=messages, ref=item.number)
            return await self.patch(item, v, data, messages)

        outcome = await self.run.save(row, work, ref=number or "", name=v.get("name", ""))
        if outcome.status == "created" and number:
            self.added.append(number)

    async def patch(
        self, item: Item, v: Mapping[str, Any], data: dict[str, Any], messages: list[str]
    ) -> core_api.ImportOutcome:
        item = await api._load(self.session, item.id)
        before = _snapshot(item)
        await api.apply_patch(self.session, item, _validated(ItemPatch, data))
        await self.session.flush()
        after = _snapshot(item)
        changes = [LABELS.get(k, k) for k in _COMPARED if before[k] != after[k]]
        if await self.supplier(item, v, messages):
            changes.append("Lieferant")
        return core_api.ImportOutcome(
            "changed" if changes else "unchanged", changes, messages, item.number
        )

    async def supplier(self, item: Item, v: Mapping[str, Any], messages: list[str]) -> bool:
        if "supplier" in v:
            if party_id := await _supplier(self.session, v["supplier"], messages):
                return await _learn(self.session, item.id, party_id, v.get("supplier_number"))
        elif "supplier_number" in v:
            messages.append("Artikelnummer des Lieferanten ohne Lieferant ausgelassen")
        return False

    # ---------- Varianten ----------

    async def missing_bases(self, variants: list[core_api.ImportRow]) -> None:
        """Grundartikel anlegen, die weder in der Datei noch in AuVo stehen, mit den
        gemeinsamen Angaben und dem Preis der ersten Variante."""
        wanted: dict[str, core_api.ImportRow] = {}
        for row in variants:
            if not row.errors and row.values.get("name") and row.values.get("attribute"):
                wanted.setdefault(row.values["parent"], row)
        for number, row in wanted.items():
            if number in self.base_lines or await self.session.scalar(
                select(Item.id).where(Item.number == number)
            ):
                continue
            shared = {k: row.values[k] for k in (*_INHERITED, "price") if k in row.values}

            async def work(number=number, shared=shared) -> core_api.ImportOutcome:
                data = await _data(self.session, shared, None, self.run.options)
                item = await api.new_item(
                    self.session, _validated(ItemCreate, {**data, "number": number})
                )
                await self.session.flush()
                return core_api.ImportOutcome(
                    "created",
                    messages=["Grundartikel fehlt in der Datei, aus dieser Zeile angelegt"],
                    ref=item.number,
                )

            outcome = await self.run.save(row, work, ref=number, name=row.values["name"])
            if outcome.status == "created":
                self.added.append(number)
            else:
                self.base_lines[number] = row.line

    async def base_of(self, number: str) -> Item:
        base = await self.session.scalar(select(Item).where(Item.number == number))
        if base is None:
            if line := self.base_lines.get(number):
                raise core_api.ImportRejected(
                    [f"Grundartikel {number} wurde abgelehnt (Zeile {line})"]
                )
            raise core_api.ImportRejected(
                [f"Grundartikel {number} gibt es nicht (zum Anlegen fehlt die Bezeichnung)"]
            )
        if base.parent_id is not None:
            raise core_api.ImportRejected([f"{number} ist selbst eine Variante"])
        return await api._load(self.session, base.id)

    async def save_variant(self, row: core_api.ImportRow) -> None:
        v = row.values
        number, parent, given = v.get("number"), v["parent"], v.get("attribute", {})
        fresh: dict[tuple[str, str, str], _Value] = {}
        combination: list[tuple[uuid.UUID, str]] = []

        async def work() -> core_api.ImportOutcome:
            item = None
            if number:
                item = await self.session.scalar(select(Item).where(Item.number == number))
            if item is not None and not self.run.update:
                return core_api.ImportOutcome(
                    "skipped", messages=[f"Nummer gibt es schon: {item.name}"]
                )
            base = await self.base_of(parent)
            if item is not None and item.parent_id != base.id:
                raise core_api.ImportRejected(
                    [f"Nummer {number} gehört in AuVo nicht zum Grundartikel {parent}"]
                )
            if not given and item is None:
                raise core_api.ImportRejected(["Kein Merkmal ausgefüllt, z. B. Größe oder Farbe"])
            messages = [f"{name} ist leer" for name in self.used[parent] if name not in given]
            if not given:
                return await self.change_variant(item, v, base, [])
            values = []
            for name, label in given.items():
                key = (base.kind, name, label)
                if key not in self.values:
                    fresh[key] = await _attribute_value(self.session, *key)
                values.append(self.values.get(key) or fresh[key])
            values.sort(key=lambda x: x.order)
            variant_key = ",".join(sorted(str(x.id) for x in values))
            combination.append((base.id, variant_key))
            if line := self.combinations.get(combination[0]):
                raise core_api.ImportRejected([f"Diese Variante kommt schon in Zeile {line} vor"])
            same = await self.session.scalar(
                select(Item).where(Item.parent_id == base.id, Item.variant_key == variant_key)
            )
            if item is not None:
                if item.variant_key != variant_key:
                    raise core_api.ImportRejected(
                        [f"Nummer {number} hat in AuVo andere Merkmale: {item.variant_label}"]
                    )
                return await self.change_variant(item, v, base, messages)
            if same is not None:
                text = f"Variante gibt es schon mit der Nummer {same.number}"
                if number:
                    raise core_api.ImportRejected([text])
                if not self.run.update:
                    return core_api.ImportOutcome("skipped", messages=[text], ref=same.number)
                return await self.change_variant(same, v, base, messages)
            return await self.new_variant(base, values, variant_key, v, messages)

        label = " / ".join(given.values())
        name = " – ".join(x for x in (v.get("name") or parent, label) if x)
        outcome = await self.run.save(row, work, ref=number or "", name=name)
        if outcome.status != "rejected":
            self.values.update(fresh)
            if combination:
                self.combinations.setdefault(combination[0], row.line)

    async def variant_data(self, v: Mapping[str, Any], base: Item) -> dict[str, Any]:
        """Eigene Angaben einer Variante; was sie erbt, bleibt außen vor."""
        if "tax_rate" in v and _tax_rate(v["tax_rate"]) != base.tax_rate:
            raise core_api.ImportRejected(
                [f"Steuersatz weicht vom Grundartikel ab ({int(base.tax_rate)} %)"]
            )
        own = {k: x for k, x in v.items() if k not in _INHERITED}
        return await _data(self.session, own, base, self.run.options)

    async def change_variant(
        self,
        item: Item,
        v: Mapping[str, Any],
        base: Item | None = None,
        messages: list[str] | None = None,
    ) -> core_api.ImportOutcome:
        base = base or await api._load(self.session, item.parent_id)
        data = await self.variant_data(v, base)
        if data.get("price_gross") == item.price_gross:
            del data["price_gross"]  # sonst gälte der gleiche Preis als von Hand gesetzt
        return await self.patch(item, v, data, messages or [])

    async def new_variant(
        self,
        base: Item,
        values: list[_Value],
        key: str,
        v: Mapping[str, Any],
        messages: list[str],
    ) -> core_api.ImportOutcome:
        number = v.get("number") or "-".join([base.number, *(x.code for x in values)])
        data = _validated(
            ItemPatch, {**await self.variant_data(v, base), "number": number}
        ).model_dump(exclude_unset=True)
        if not v.get("number"):
            await importer._number_free(self.session, number, None)
        custom = await core_api.check_custom_fields(
            self.session, api.ENTITY, data.pop("custom", {}), {}, creating=False
        )
        known = {o.value_id for o in base.options}
        for x in values:
            if x.id not in known:
                base.options.append(ItemOption(value_id=x.id, surcharge_kind="amount", surcharge=0))
        await self.session.flush()
        ids = [x.id for x in values]
        follows = pricing.with_surcharges(base.price_gross, api._surcharges(base.options, ids))
        price = data.pop("price_gross", follows)
        item = Item(
            **{k: getattr(base, k) for k in api.INHERITED},
            **data,
            custom=custom,
            parent_id=base.id,
            variant_value_ids=ids,
            variant_key=key,
            variant_label=" / ".join(x.label for x in values),
            price_gross=price,
            price_manual=price != follows,
        )
        self.session.add(item)
        await self.session.flush()
        await self.supplier(item, v, messages)
        return core_api.ImportOutcome("created", messages=messages, ref=number)


async def run_items(run: core_api.ImportRun) -> None:
    await _Import(run).start()


async def _learn(
    session: AsyncSession, item_id: uuid.UUID, party_id: uuid.UUID, number: str | None
) -> bool:
    """Lieferant am Artikel eintragen; True, wenn sich etwas geändert hat."""
    old = await session.scalar(
        select(SupplierItem.supplier_number).where(
            SupplierItem.item_id == item_id, SupplierItem.party_id == party_id
        )
    )
    known = await session.scalar(
        select(SupplierItem.id).where(
            SupplierItem.item_id == item_id, SupplierItem.party_id == party_id
        )
    )
    if known is not None and (number is None or number == old):
        return False
    if number is not None:
        clash = await session.scalar(
            select(Item.number)
            .join(SupplierItem, SupplierItem.item_id == Item.id)
            .where(
                SupplierItem.party_id == party_id,
                SupplierItem.item_id != item_id,
                func.upper(SupplierItem.supplier_number) == number.upper(),
            )
        )
        if clash is not None:  # nicht still von einem anderen Artikel wegnehmen
            raise core_api.ImportRejected(
                [f"Artikelnummer des Lieferanten {number} gehört schon zu Artikel {clash}"]
            )
    await learn_supplier_item(session, item_id=item_id, party_id=party_id, supplier_number=number)
    return True
