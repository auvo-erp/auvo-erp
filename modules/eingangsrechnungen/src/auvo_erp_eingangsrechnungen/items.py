"""Artikelzuordnung der Positionen (seit 0.4).

Nur wenn das Modul Artikel installiert und im Mandanten aktiv ist; sonst bleibt alles wie zuvor.
Offene Positionen eines Entwurfs werden der Reihe nach zugeordnet über die Artikelnummer des
Lieferanten, die EAN und die gelernte Bezeichnung je Lieferant (auch „kein Artikel“). Beim
Buchen lernt das System: Bezeichnung → Artikel bzw. kein Artikel (`ei_item_rules`),
Artikelnummer und Netto-Einzelpreis beim Lieferanten und den Einkaufspreis am Artikel (über
`auvo_erp_artikel.public`). Gutschriften, negative Positionen und andere Einheiten als die des
Artikels ändern keinen Preis.
"""

import re
import uuid
from decimal import Decimal
from types import ModuleType

from auvo_erp import core_api
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import PurchaseInvoice, PurchaseItemRule, PurchaseLine

try:
    from auvo_erp_artikel import public as _artikel
except ImportError:  # Modul Artikel nicht installiert
    _artikel = None

_DATE = re.compile(r"\b\d{1,2}\.\d{1,2}\.(?:\d{2,4})?|\b\d{4}-\d{2}-\d{2}\b")
_NON_WORD = re.compile(r"[\W_]+")
_PRICE = Decimal("0.0001")


async def artikel(session: AsyncSession) -> ModuleType | None:
    """Schnittstelle des Moduls Artikel, wenn es installiert und aktiv ist."""
    if _artikel is None or not await core_api.module_active(session, "artikel"):
        return None
    return _artikel


def name_key(name: str) -> str:
    """Bezeichnung zum Wiedererkennen: klein, ohne Datum und Satzzeichen; andere Zahlen bleiben
    (Schraube M6 ist nicht Schraube M8)."""
    text = _DATE.sub(" ", name.lower())
    return " ".join(_NON_WORD.sub(" ", text).split())[:300]


async def assign(session: AsyncSession, inv: PurchaseInvoice) -> None:
    """Offene Positionen eines Entwurfs zuordnen (zugeordnete und „kein Artikel“ bleiben)."""
    art = await artikel(session)
    if art is None or inv.status != "draft":
        return
    open_lines = [ln for ln in inv.lines if ln.item_id is None and not ln.no_item]
    if not open_lines:
        return
    rules: dict[str, uuid.UUID | None] = {}
    if inv.party_id is not None:
        keys = {name_key(ln.name) for ln in open_lines} - {""}
        rows = await session.execute(
            select(PurchaseItemRule.key, PurchaseItemRule.item_id).where(
                PurchaseItemRule.party_id == inv.party_id, PurchaseItemRule.key.in_(keys)
            )
        )
        rules = {key: item_id for key, item_id in rows}
    for ln in open_lines:
        await _assign_line(session, art, inv.party_id, ln, rules)


async def _assign_line(
    session: AsyncSession,
    art: ModuleType,
    party_id: uuid.UUID | None,
    ln: PurchaseLine,
    rules: dict[str, uuid.UUID | None],
) -> None:
    if party_id is not None and ln.supplier_item_number:
        if hit := await art.match_supplier_item(session, party_id, ln.supplier_item_number):
            ln.item_id, ln.item_source = hit.id, "number"
            return
    if ln.gtin and (hit := await art.match_ean(session, ln.gtin)):
        ln.item_id, ln.item_source = hit.id, "ean"
        return
    key = name_key(ln.name)
    if key not in rules:
        return
    if (item_id := rules[key]) is None:
        ln.no_item, ln.item_source = True, "learned"
        return
    info = await art.get_item(session, item_id)
    if info is not None and not info.archived:
        ln.item_id, ln.item_source = item_id, "learned"


def unit_price_net(inv: PurchaseInvoice, ln: PurchaseLine, unit: str) -> Decimal | None:
    """Netto-Einzelpreis je Einheit des Artikels, wenn er als Einkaufspreis taugt."""
    if inv.kind != "invoice" or ln.quantity <= 0 or ln.unit_price <= 0:
        return None
    if ln.unit not in (None, unit):
        return None  # nur Stück: keine Umrechnung von Packungseinheiten
    price = ln.unit_price
    if inv.prices_gross:
        price = price * 100 / (100 + ln.tax_rate)
    return price.quantize(_PRICE)


async def learn(session: AsyncSession, inv: PurchaseInvoice) -> None:
    """Beim Buchen: Zuordnungen je Lieferant merken, Lieferantenartikel und Einkaufspreis."""
    art = await artikel(session)
    if art is None or inv.party_id is None:
        return
    seen: dict[str, PurchaseItemRule] = {}
    for ln in inv.lines:
        if ln.item_id is None and not ln.no_item:
            continue
        if key := name_key(ln.name):
            rule = seen.get(key) or await session.scalar(
                select(PurchaseItemRule).where(
                    PurchaseItemRule.party_id == inv.party_id, PurchaseItemRule.key == key
                )
            )
            if rule is None:
                rule = PurchaseItemRule(party_id=inv.party_id, key=key)
                session.add(rule)
            rule.item_id = ln.item_id
            seen[key] = rule
        if ln.item_id is None:
            continue
        info = await art.get_item(session, ln.item_id)
        if info is None:
            continue
        price = unit_price_net(inv, ln, info.unit)
        await art.learn_supplier_item(
            session,
            item_id=ln.item_id,
            party_id=inv.party_id,
            supplier_number=ln.supplier_item_number,
            price_net=price,
            price_date=inv.invoice_date if price is not None else None,
        )
    await session.flush()


async def labels(session: AsyncSession, item_ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    """Anzeige „Nummer Bezeichnung“ der zugeordneten Artikel."""
    art = await artikel(session) if item_ids else None
    if art is None:
        return {}
    out = {}
    for item_id in item_ids:
        if info := await art.get_item(session, item_id):
            out[item_id] = f"{info.number} {info.display_name}"
    return out
