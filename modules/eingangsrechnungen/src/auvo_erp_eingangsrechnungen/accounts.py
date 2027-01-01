"""Kontierung der Positionen (seit 0.5), nur mit dem Modul Buchhaltung.

Ist das Modul Buchhaltung installiert und im Mandanten aktiv, bekommt jede Position ein Konto
(Kontonummer ohne Fremdschlüssel). Vorbelegt wird der Reihe nach aus dem Einkaufskonto des
Artikels, der gelernten Bezeichnung je Lieferant, dem zuletzt genutzten Konto des Lieferanten
und dem Standardkonto Einkauf aus den Einstellungen des Moduls Buchhaltung. Vorbelegte Konten
werden bei jedem Speichern des Entwurfs neu bestimmt, von Hand gesetzte (`manual`) bleiben.

Beim Buchen ist ein Konto je Position Pflicht. Danach bleibt es änderbar (das Konto gehört zur
Buchung, nicht zum Beleg): der Trigger aus e004 lässt an Positionen gebuchter Belege nur
`account` und `account_source` zu, jede Änderung steht im Audit-Log am Beleg.
"""

from collections import Counter
from types import ModuleType

from auvo_erp import core_api
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from . import items
from .models import PurchaseAccountRule, PurchaseInvoice

try:
    from auvo_erp_buchhaltung import public as _konten
except ImportError:  # Modul Buchhaltung nicht installiert
    _konten = None

# Schlüssel der Regel „zuletzt genutztes Konto des Lieferanten“
SUPPLIER_KEY = ""


async def konten(session: AsyncSession) -> ModuleType | None:
    """Schnittstelle des Moduls Buchhaltung, wenn es installiert und aktiv ist."""
    if _konten is None or not await core_api.module_active(session, "buchhaltung"):
        return None
    return _konten


async def _rules(session: AsyncSession, inv: PurchaseInvoice, keys: set[str]) -> dict[str, str]:
    if inv.party_id is None:
        return {}
    rows = await session.execute(
        select(PurchaseAccountRule.key, PurchaseAccountRule.account).where(
            PurchaseAccountRule.party_id == inv.party_id,
            PurchaseAccountRule.key.in_(keys | {SUPPLIER_KEY}),
        )
    )
    return {key: account for key, account in rows}


async def assign(session: AsyncSession, inv: PurchaseInvoice) -> None:
    """Konten der Positionen eines Entwurfs vorbelegen (von Hand gesetzte bleiben)."""
    kt = await konten(session)
    if kt is None or inv.status != "draft":
        return
    open_lines = [ln for ln in inv.lines if ln.account_source != "manual" or not ln.account]
    if not open_lines:
        return
    rules = await _rules(session, inv, {items.name_key(ln.name) for ln in open_lines})
    default = await kt.default_account(session, "purchase")
    art = await items.artikel(session)
    for ln in open_lines:
        account, source = None, None
        if ln.item_id is not None and art is not None:
            info = await art.get_item(session, ln.item_id)
            if info is not None and getattr(info, "purchase_account", None):
                account, source = info.purchase_account, "item"
        if account is None and (hit := rules.get(items.name_key(ln.name))):
            account, source = hit, "learned"
        if account is None and (hit := rules.get(SUPPLIER_KEY)):
            account, source = hit, "supplier"
        if account is None:
            account, source = default, "default"
        ln.account, ln.account_source = account, source


async def missing(session: AsyncSession, inv: PurchaseInvoice) -> list[int]:
    """Positionen ohne Konto (leer ohne das Modul Buchhaltung)."""
    if await konten(session) is None:
        return []
    return [ln.position for ln in inv.lines if not ln.account]


async def check(session: AsyncSession, numbers: dict[int, str | None]) -> list[tuple[int, str]]:
    """Fehler je Index: Konto gibt es nicht oder Modul Buchhaltung ist nicht aktiv."""
    sent = {i: n for i, n in numbers.items() if n}
    if not sent:
        return []
    kt = await konten(session)
    errors = []
    for i, number in sent.items():
        if kt is None:
            errors.append((i, "Modul Buchhaltung ist nicht aktiv"))
        elif error := await kt.validate_account(session, number):
            errors.append((i, error))
    return errors


async def learn(session: AsyncSession, inv: PurchaseInvoice) -> None:
    """Konto je Bezeichnung und das häufigste Konto des Belegs je Lieferant merken."""
    if inv.party_id is None or await konten(session) is None:
        return
    wanted: dict[str, str] = {}
    weight: Counter[str] = Counter()
    for ln in inv.lines:
        if not ln.account:
            continue
        weight[ln.account] += abs(ln.amount)
        # Konten aus dem Artikel kommen beim nächsten Mal wieder vom Artikel
        if ln.account_source != "item" and (key := items.name_key(ln.name)):
            wanted[key] = ln.account
    if weight:
        wanted[SUPPLIER_KEY] = weight.most_common(1)[0][0]
    if not wanted:
        return
    existing = {
        r.key: r
        for r in await session.scalars(
            select(PurchaseAccountRule).where(
                PurchaseAccountRule.party_id == inv.party_id,
                PurchaseAccountRule.key.in_(wanted.keys()),
            )
        )
    }
    for key, account in wanted.items():
        rule = existing.get(key)
        if rule is None:
            session.add(PurchaseAccountRule(party_id=inv.party_id, key=key, account=account))
        else:
            rule.account = account
    await session.flush()


async def labels(session: AsyncSession, numbers: set[str]) -> dict[str, str]:
    """Bezeichnung der Konten (auch ausgeblendete)."""
    kt = await konten(session) if numbers else None
    if kt is None:
        return {}
    out = {}
    for number in numbers:
        if info := await kt.get_account(session, number):
            out[number] = info.label
    return out
