"""Bank: Auszug einlesen, Buchungen einordnen, Vorschläge, Zuordnung zu Rechnungen.

Einordnung eines Eingangs (wie im Dolibarr-Modul AuVo Bankimport), geschäftlich wenn:
 1. eine erfasste Zahlung mit gleichem Betrag und Datum ± Toleranz noch keiner Buchung gehört,
 2. sonst: eine private Regel greift → privat,
 3. der Verwendungszweck eine offene Rechnung nennt,
 4. das Gegenkonto einem Kunden gehört (IBAN-Regel mit Kunde, lernt beim Zuordnen mit),
 5. eine geschäftliche Regel greift,
 6. die Gegenseite genau wie ein Kunde heißt (schwacher Hinweis, nichts vorausgewählt).

Ausgänge (seit 0.4) ebenso, mit den Belegen der Eingangsrechnungen statt der Rechnungen
(Rechnungsnummer des Lieferanten oder Zahlungsreferenz im Verwendungszweck, Gegenkonto des
Lieferanten im Stamm oder am Beleg, Name). Eingänge finden dort auch Lieferanten-Gutschriften.
In beiden Richtungen geschäftlich ist außerdem eine Buchung von oder an ein eigenes Konto
(Umbuchung) und seit 0.5 eine Buchung mit PayPal, wenn es ein PayPal-Konto gibt. Alles andere
ist privat: Davon bleibt nur die Prüfsumme. Auf rein geschäftlichen Konten (seit 0.5, z. B.
PayPal) ist nichts privat.
"""

import hashlib
import hmac
import json
import secrets
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from auvo_erp import core_api
from auvo_erp_rechnungen import public as rechnungen
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from . import c24, camt, links, paypal, paypal_api
from .matching import format_iban, mentions_skonto, name_key, normalize_iban, text_names_ref
from .models import CONTENT, BankAccount, BankLine, BankLinePayment, BankRule, BankTransfer
from .schemas import (
    ImportOut,
    InvoiceCandidate,
    PaymentCandidate,
    PrivateEntry,
    PurchaseCandidate,
    Suggestion,
    TransferCandidate,
)
from .settings import BankEinstellungen

SOURCE = "bank"
ENTITY = "bank.line"
CENT = Decimal("0.01")
# so lange nach dem Kassenbon darf die Kartenzahlung im Kontoauszug stehen
RECEIPT_DAYS = timedelta(days=10)
FEE_INFO = "PayPal-Gebühr"


class Invalid(Exception):
    """Inhaltlich nicht möglich (HTTP 422)."""


class Conflict(Exception):
    """Im aktuellen Zustand nicht möglich (HTTP 409)."""


def now() -> datetime:
    return datetime.now(UTC)


def new_salt() -> str:
    return secrets.token_hex(32)


def money(value: Decimal) -> str:
    return core_api.format_money(value) + " €"


# ---------- Kontext für die Einordnung ----------


@dataclass
class Context:
    tolerance: int
    rules: list[BankRule]
    invoices: list[rechnungen.InvoiceInfo]
    # IBAN → Kunde (aus geschäftlichen IBAN-Regeln mit Kunde; bis 0.1, siehe migrate_rules)
    party_ibans: dict[str, uuid.UUID]
    party_names: dict[uuid.UUID, str] = field(default_factory=dict)
    # IBAN → Kunden mit dieser Bankverbindung im Kundenstamm (seit 0.2, je Lauf zwischengespeichert)
    customer_ibans: dict[str, list[uuid.UUID]] = field(default_factory=dict)
    # seit 0.4: Schnittstelle der Eingangsrechnungen (None, wenn nicht aktiv) und deren offene
    # Belege, eigene Konten (IBAN → Konto)
    er: object | None = None
    purchases: list = field(default_factory=list)
    own_ibans: dict[str, uuid.UUID] = field(default_factory=dict)
    # seit 0.5: PayPal-Konten, E-Mail → Kunde (Regeln nach E-Mail mit Kunde)
    paypal_accounts: set[uuid.UUID] = field(default_factory=set)
    # seit 0.99: Karten ohne IBAN, ihr Ausgleich lässt sich nur am Betrag erkennen
    plain_cards: set[uuid.UUID] = field(default_factory=set)
    email_parties: dict[str, uuid.UUID] = field(default_factory=dict)
    fee_account: str = "4970"


async def load_context(session: AsyncSession, settings) -> Context:
    conf = await core_api.module_settings(session, settings, BankEinstellungen)
    rules = list(await session.scalars(select(BankRule).order_by(BankRule.created_at)))
    er = await links.purchases(session)
    own = (await session.execute(select(BankAccount.iban, BankAccount.id, BankAccount.kind))).all()
    return Context(
        tolerance=conf.date_tolerance_days,
        rules=rules,
        invoices=await rechnungen.open_invoices(session),
        party_ibans={
            normalize_iban(r.pattern): r.party_id
            for r in rules
            if r.kind == "iban" and r.classification == "business" and r.party_id
        },
        er=er,
        purchases=await er.open_invoices(session) if er is not None else [],
        own_ibans={normalize_iban(iban): account_id for iban, account_id, _ in own if iban},
        paypal_accounts={account_id for _, account_id, kind in own if kind == "paypal"},
        plain_cards={account_id for iban, account_id, kind in own if kind == "card" and not iban},
        email_parties={
            r.pattern.lower(): r.party_id
            for r in rules
            if r.kind == "email" and r.classification == "business" and r.party_id
        },
        fee_account=conf.paypal_fee_account,
    )


async def party_name(session: AsyncSession, ctx: Context, party_id: uuid.UUID) -> str:
    if party_id not in ctx.party_names:
        info = await core_api.get_party(session, party_id)
        ctx.party_names[party_id] = info.display_name if info else "–"
    return ctx.party_names[party_id]


async def customers_with_iban(session: AsyncSession, ctx: Context, iban: str) -> list[uuid.UUID]:
    """Nicht archivierte Kunden, bei denen diese IBAN als Bankverbindung hinterlegt ist."""
    iban = normalize_iban(iban)
    if not iban:
        return []
    if iban not in ctx.customer_ibans:
        ctx.customer_ibans[iban] = [p.id for p in await core_api.parties_by_iban(session, iban)]
    return ctx.customer_ibans[iban]


def matching_rule(
    rules: list[BankRule], iban: str, haystack: str, email: str = ""
) -> BankRule | None:
    """Erste passende Regel: IBAN-Regeln vergleichen das Gegenkonto, E-Mail-Regeln die
    PayPal-Adresse der Gegenseite, Textregeln suchen in Gegenseite, Verwendungszweck und
    Buchungstext (ohne Groß-/Kleinschreibung)."""
    iban = normalize_iban(iban)
    email = email.strip().lower()
    haystack = haystack.lower()
    for rule in rules:
        if rule.kind == "iban" and iban and normalize_iban(rule.pattern) == iban:
            return rule
        if rule.kind == "email" and email and rule.pattern.lower() == email:
            return rule
        if rule.kind == "text" and rule.pattern.lower() in haystack:
            return rule
    return None


def open_amount(inv: rechnungen.InvoiceInfo) -> Decimal:
    return inv.amount_due - inv.paid_amount


@dataclass
class Booking:
    """Angaben einer Buchung für die Einordnung (aus der Datei oder gespeichert)."""

    booking_date: date
    amount: Decimal
    counterparty_name: str
    counterparty_iban: str
    remittance: str
    info: str
    # eigenes Konto der Buchung (seit 0.4, für Umbuchungen)
    account_id: uuid.UUID | None = None
    line_id: uuid.UUID | None = None
    # PayPal: E-Mail der Gegenseite (seit 0.5)
    counterparty_email: str = ""


def _booking(line: BankLine) -> Booking:
    return Booking(
        booking_date=line.booking_date,
        amount=line.amount,
        counterparty_name=line.counterparty_name or "",
        counterparty_iban=line.counterparty_iban or "",
        remittance=line.remittance or "",
        info=line.info or "",
        account_id=line.account_id,
        line_id=line.id,
        counterparty_email=line.counterparty_email or "",
    )


async def _party_by_name(session: AsyncSession, name: str) -> uuid.UUID | None:
    """Kunde, der genau so heißt wie die Gegenseite (Reihenfolge, Groß-/Kleinschreibung und
    Satzzeichen egal); None, wenn keiner oder mehrere."""
    key = name_key(name)
    if not key:
        return None
    word = max(key.split(), key=len)
    hits = await core_api.search_parties(session, word, limit=100)
    matches = set()
    for p in hits:
        names = {p.display_name, p.company_name or "", f"{p.first_name or ''} {p.last_name or ''}"}
        if any(name_key(n) == key for n in names if n.strip()):
            matches.add(p.id)
    return matches.pop() if len(matches) == 1 else None


async def suggest(session: AsyncSession, ctx: Context, b: Booking) -> tuple[bool, Suggestion]:
    """Einordnung und Vorschlag für eine Buchung. Rückgabe: (geschäftlich, Vorschlag)."""
    s = Suggestion()
    rule = matching_rule(
        ctx.rules,
        b.counterparty_iban,
        f"{b.counterparty_name} {b.remittance} {b.info}",
        b.counterparty_email,
    )
    if b.amount < 0:
        business = await _suggest_out(session, ctx, b, s, rule)
    else:
        business = await _suggest_in(session, ctx, b, s, rule)
    if business is None:
        return False, s  # private Regel
    if rule is not None and rule.classification == "business" and rule.account:
        s.account, s.tax_rate = rule.account, rule.tax_rate
    if b.amount > 0:
        # Erstattung einer Lieferanten-Gutschrift
        await _purchase_candidates(session, ctx, b, s)
        business = business or any(c.why in ("ref", "partner") for c in s.purchases)
    if normalize_iban(b.counterparty_iban) in ctx.own_ibans:
        s.own_account = True
        s.reasons.append("own_account")
        business = True
    if (
        ctx.paypal_accounts
        and b.account_id not in ctx.paypal_accounts
        and _names_paypal(b.counterparty_name)
    ):
        # Geld zwischen Bankkonto und PayPal-Konto (Abbuchung, Lastschrift für eine Zahlung)
        s.reasons.append("paypal")
        business = True
    s.transfers = await transfer_candidates(session, ctx, b)
    return business, s


async def _suggest_out(
    session: AsyncSession, ctx: Context, b: Booking, s: Suggestion, rule: BankRule | None
) -> bool | None:
    """Ausgang: erfasste Zahlungen und Belege der Eingangsrechnungen. None bei privater Regel."""
    business = False
    if ctx.er is not None:
        for p in await ctx.er.find_payments(
            session,
            amount=-b.amount,
            date_from=b.booking_date - timedelta(days=ctx.tolerance),
            date_to=b.booking_date + timedelta(days=ctx.tolerance),
        ):
            s.payments.append(
                PaymentCandidate(
                    id=p.id,
                    module="eingangsrechnungen",
                    invoice_id=p.invoice_id,
                    invoice_number=p.invoice_number,
                    party_name=await party_name(session, ctx, p.party_id) if p.party_id else "–",
                    paid_on=p.paid_on,
                    amount=p.amount,
                    method=p.method,
                    note=p.note,
                )
            )
    if s.payments:
        business = True
        s.reasons.append("payment")
    if rule is not None:
        s.rule_id, s.rule_pattern = rule.id, rule.pattern
    if rule is not None and rule.classification == "private" and not business:
        s.reasons.append("rule_private")
        return None
    await _purchase_candidates(session, ctx, b, s)
    if s.purchases:
        business = True
    if rule is not None and rule.classification == "business":
        s.reasons.append("rule_business")
        business = True
    return business


async def _purchase_candidates(
    session: AsyncSession, ctx: Context, b: Booking, s: Suggestion
) -> None:
    """Offene Belege der Eingangsrechnungen: Rechnungen zu einem Ausgang, Gutschriften zu einem
    Eingang. Gefunden über Rechnungsnummer des Lieferanten oder Zahlungsreferenz im
    Verwendungszweck, das Gegenkonto (Stamm oder am Beleg), den Namen oder (Kleinbelege) Betrag
    und Datum."""
    if ctx.er is None:
        return
    kind = "invoice" if b.amount < 0 else "credit_note"
    amount = abs(b.amount)
    iban = normalize_iban(b.counterparty_iban)
    owners = set(await customers_with_iban(session, ctx, iban)) if iban else set()
    email_party = ctx.email_parties.get(b.counterparty_email.strip().lower())
    if email_party is not None:
        owners.add(email_party)
    key = name_key(b.counterparty_name)
    by_name: uuid.UUID | None = None
    found: dict[uuid.UUID, tuple[object, str]] = {}
    for inv in ctx.purchases:
        if inv.kind != kind or inv.open_amount <= 0:
            continue
        refs = [r for r in (inv.supplier_number, inv.payment_reference) if r]
        if any(text_names_ref(b.remittance, r) for r in refs):
            found[inv.id] = (inv, "ref")
        elif (iban and normalize_iban(inv.iban or "") == iban) or inv.party_id in owners:
            found[inv.id] = (inv, "partner")
    if not found and key:
        by_name = await _party_by_name(session, b.counterparty_name)
        for inv in ctx.purchases:
            if inv.kind != kind or inv.open_amount <= 0:
                continue
            if (by_name is not None and inv.party_id == by_name) or (
                inv.party_id is None and name_key(inv.supplier_name or "") == key
            ):
                found[inv.id] = (inv, "name")
    if not found and b.amount < 0:
        # Kassenbons: Der Händler heißt im Kontoauszug fast immer anders als auf dem Bon,
        # deshalb zählen genauer Betrag und Datum (seit 0.66)
        for inv in ctx.purchases:
            if (
                inv.paid_with in ("card", "paypal")
                and inv.kind == kind
                and inv.open_amount == amount
                and inv.invoice_date is not None
                and timedelta(0) <= b.booking_date - inv.invoice_date <= RECEIPT_DAYS
            ):
                found[inv.id] = (inv, "receipt")
    # Zahlung höher als die gefundenen Belege (z. B. mit Mahngebühr): übrige offene Belege
    # derselben Lieferanten dazu, nicht vorausgewählt (seit 0.43)
    if found and sum((inv.open_amount for inv, _ in found.values()), Decimal(0)) < amount:
        parties = {inv.party_id for inv, _ in found.values() if inv.party_id is not None}
        names = {
            name_key(inv.supplier_name or "")
            for inv, _ in found.values()
            if inv.party_id is None and inv.supplier_name
        }
        for inv in ctx.purchases:
            if inv.kind != kind or inv.open_amount <= 0 or inv.id in found:
                continue
            if inv.party_id in parties or (
                inv.party_id is None and name_key(inv.supplier_name or "") in names
            ):
                found[inv.id] = (inv, "supplier")
    whys = {why for _, why in found.values()}
    for why, reason in (("ref", "purchase_ref"), ("partner", "supplier_iban")):
        if why in whys:
            s.reasons.append(reason)
    if "receipt" in whys:
        s.reasons.append("receipt")
    if "name" in whys:
        s.reasons.append("supplier_name")

    def rank(item: tuple) -> tuple:
        inv, why = item
        return (
            why != "ref",
            why == "supplier",
            inv.open_amount != amount,
            inv.invoice_date or date.min,
        )

    for inv, why in sorted(found.values(), key=rank):
        supplier = (
            await party_name(session, ctx, inv.party_id)
            if inv.party_id
            else inv.supplier_name or "–"
        )
        s.purchases.append(purchase_candidate(inv, supplier, why))
    _preselect_purchases(s, b)


def purchase_candidate(inv, supplier: str, why: str) -> PurchaseCandidate:
    return PurchaseCandidate(
        id=inv.id,
        number=inv.number,
        kind=inv.kind,
        party_id=inv.party_id,
        supplier=supplier,
        supplier_number=inv.supplier_number,
        invoice_date=inv.invoice_date,
        due_date=inv.due_date,
        total_gross=inv.total_gross,
        open=inv.open_amount,
        why=why,
        skonto_amount=inv.skonto_amount,
        skonto_until=inv.skonto_until,
    )


def _purchase_skonto_fits(c: PurchaseCandidate, on: date, amount: Decimal) -> bool:
    if c.skonto_amount is None or c.skonto_until is None:
        return False
    return on <= c.skonto_until and abs(c.open - c.skonto_amount - amount) <= CENT


def _preselect_purchases(s: Suggestion, b: Booking) -> None:
    """Vorauswahl wie bei den Rechnungen: genannte Belege, wenn der Betrag passt (auch mit
    Skonto); sonst der eine Beleg des über sein Konto erkannten Lieferanten mit diesem Betrag."""
    on, amount = b.booking_date, abs(b.amount)
    refs = [c for c in s.purchases if c.why == "ref"]
    chosen: list[PurchaseCandidate] = []
    if refs:
        total = sum((c.open for c in refs), Decimal(0))
        if total == amount or (len(refs) == 1 and _purchase_skonto_fits(refs[0], on, amount)):
            chosen = refs
        elif len(refs) == 1 and refs[0].open > amount:
            chosen = refs
        else:
            # genannte Belege plus übrige desselben Lieferanten ergeben genau den Betrag
            # (z. B. Rechnung und Mahnung, seit 0.43)
            extra = [c for c in s.purchases if c.why == "supplier"]
            if extra and total + sum((c.open for c in extra), Decimal(0)) == amount:
                chosen = refs + extra
    else:
        partner = [c for c in s.purchases if c.why == "partner"]
        receipts = [c for c in s.purchases if c.why == "receipt"]
        exact = [c for c in partner if c.open == amount] or receipts
        with_skonto = [c for c in partner if _purchase_skonto_fits(c, on, amount)]
        if len(exact) == 1:
            chosen = exact
        elif not exact and len(with_skonto) == 1:
            chosen = with_skonto
    if s.payments and len(s.payments) == 1 and not chosen:
        return
    s.purchase_preselected = [c.id for c in chosen]
    if chosen:
        rest = sum((c.open for c in chosen), Decimal(0)) - amount
        s.purchase_skonto = rest > 0 and (
            _purchase_skonto_fits(chosen[-1], on, amount) or mentions_skonto(b.remittance)
        )


def _names_paypal(name: str | None) -> bool:
    return "paypal" in (name or "").lower()


async def transfer_candidates(
    session: AsyncSession, ctx: Context, b: Booking
) -> list[TransferCandidate]:
    """Gegenbuchungen auf anderen eigenen Konten: offen, gleicher Betrag mit umgekehrtem
    Vorzeichen, Datum ± Toleranz, und eine der beiden nennt das Konto der anderen. Seit 0.5
    auch zwischen PayPal und Bankkonto: Die PayPal-Buchung hat keine Gegenseite mit E-Mail,
    die Bankbuchung nennt PayPal. Seit 0.99 mit einer Karte ohne IBAN jede Gegenbuchung, die
    im Betrag passt; ausgewählt wird sie von Hand."""
    accounts = len(ctx.own_ibans) + len(ctx.paypal_accounts) + len(ctx.plain_cards)
    if b.account_id is None or accounts < 2:
        return []
    paypal_side = b.account_id in ctx.paypal_accounts
    if paypal_side and (b.counterparty_email or b.info == FEE_INFO):
        return []
    own_iban = next((i for i, a in ctx.own_ibans.items() if a == b.account_id), "")
    target = ctx.own_ibans.get(normalize_iban(b.counterparty_iban))
    stmt = (
        select(BankLine, BankAccount.name)
        .join(BankAccount)
        .where(
            BankLine.status == "open",
            BankLine.account_id != b.account_id,
            BankLine.amount == -b.amount,
            BankLine.booking_date >= b.booking_date - timedelta(days=ctx.tolerance),
            BankLine.booking_date <= b.booking_date + timedelta(days=ctx.tolerance),
        )
    )
    if b.line_id is not None:
        stmt = stmt.where(BankLine.id != b.line_id)
    out = []
    for line, name in (await session.execute(stmt.order_by(BankLine.booking_date))).all():
        if paypal_side:
            if line.account_id in ctx.paypal_accounts or not _names_paypal(line.counterparty_name):
                continue
        elif line.account_id in ctx.paypal_accounts:
            if (
                not _names_paypal(b.counterparty_name)
                or line.counterparty_email
                or line.info == FEE_INFO
            ):
                continue
        elif b.account_id in ctx.plain_cards or line.account_id in ctx.plain_cards:
            pass
        elif line.account_id != target and normalize_iban(line.counterparty_iban or "") != own_iban:
            continue
        out.append(
            TransferCandidate(
                id=line.id,
                account_id=line.account_id,
                account_name=name,
                booking_date=line.booking_date,
                amount=line.amount,
                counterparty_name=line.counterparty_name,
            )
        )
    return out


async def _suggest_in(
    session: AsyncSession, ctx: Context, b: Booking, s: Suggestion, rule: BankRule | None
) -> bool | None:
    """Eingang: erfasste Zahlungen und Rechnungen. None bei privater Regel."""
    business = False

    # 1. schon erfasste Zahlung mit gleichem Betrag und Datum
    for p in await rechnungen.find_payments(
        session, amount=b.amount, around=b.booking_date, days=ctx.tolerance
    ):
        s.payments.append(
            PaymentCandidate(
                id=p.id,
                invoice_id=p.invoice_id,
                invoice_number=p.invoice_number,
                party_name=await party_name(session, ctx, p.party_id),
                paid_on=p.paid_on,
                amount=p.amount,
                method=p.method,
                note=p.note,
            )
        )
    if s.payments:
        business = True
        s.reasons.append("payment")

    # 2. private Regel gewinnt gegen alles außer einer erfassten Zahlung
    if rule is not None:
        s.rule_id, s.rule_pattern = rule.id, rule.pattern
    if rule is not None and rule.classification == "private" and not business:
        s.reasons.append("rule_private")
        return None

    # 3. Rechnungsnummer im Verwendungszweck
    found: dict[uuid.UUID, tuple[rechnungen.InvoiceInfo, str]] = {}
    for inv in ctx.invoices:
        if open_amount(inv) <= 0:
            continue
        refs = [r for r in (inv.number, inv.customer_reference) if r]
        if any(text_names_ref(b.remittance, r) for r in refs):
            found[inv.id] = (inv, "ref")
    if found:
        s.reasons.append("invoice_ref")

    # 4. Gegenkonto gehört einem Kunden (Kundenstamm, sonst alte Regel); 5./6. Regel oder Name
    owners = await customers_with_iban(session, ctx, b.counterparty_iban)
    party = (
        owners[0] if len(owners) == 1 else ctx.party_ibans.get(normalize_iban(b.counterparty_iban))
    )
    if len(owners) > 1:
        # gemeinsames Konto mehrerer Kunden: deren Rechnungen anbieten, keinen vorbelegen
        party = None
        s.shared_iban = True
        s.reasons.append("iban_shared")
        for inv in ctx.invoices:
            if inv.party_id in owners and inv.id not in found and open_amount(inv) > 0:
                found[inv.id] = (inv, "partner")
    elif party is not None:
        s.reasons.append("iban")
    elif rule is not None and rule.party_id is not None:
        party = rule.party_id
        s.reasons.append("rule_party")
    parties_ref = {inv.party_id for inv, _ in found.values()}
    if party is None and len(parties_ref) == 1:
        party = next(iter(parties_ref))
    if party is None and not s.shared_iban:
        party = await _party_by_name(session, b.counterparty_name)
        if party is not None:
            s.by_name = True
            s.reasons.append("name")
    if party is not None:
        s.party_id = party
        s.party_name = await party_name(session, ctx, party)
        for inv in ctx.invoices:
            if inv.party_id == party and inv.id not in found and open_amount(inv) > 0:
                found[inv.id] = (inv, "name" if s.by_name else "partner")
    if rule is not None and rule.classification == "business":
        s.reasons.append("rule_business")
        business = True
    if found or party is not None:
        business = True

    # Reihenfolge: Nummer im Text zuerst, dann passender Betrag, dann älteste
    def rank(item: tuple[rechnungen.InvoiceInfo, str]) -> tuple:
        inv, why = item
        return (why != "ref", open_amount(inv) != b.amount, inv.invoice_date)

    for inv, why in sorted(found.values(), key=rank):
        s.invoices.append(
            InvoiceCandidate(
                id=inv.id,
                number=inv.number,
                kind=inv.kind,
                party_id=inv.party_id,
                party_name=await party_name(session, ctx, inv.party_id),
                invoice_date=inv.invoice_date,
                due_date=inv.due_date,
                amount_due=inv.amount_due,
                open=open_amount(inv),
                why=why,
                skonto_amount=inv.skonto_amount,
                skonto_until=inv.skonto_until,
            )
        )
    _preselect(s, b)
    return business


def _preselect(s: Suggestion, b: Booking) -> None:
    """Vorauswahl: genannte Rechnungen, wenn der Betrag passt (auch mit Skonto); sonst die eine
    Rechnung des über sein Konto erkannten Kunden mit genau diesem Betrag."""
    refs = [c for c in s.invoices if c.why == "ref"]
    chosen: list[InvoiceCandidate] = []
    if refs:
        total = sum((c.open for c in refs), Decimal(0))
        if total == b.amount or (len(refs) == 1 and _skonto_fits(refs[0], b)):
            chosen = refs
        elif len(refs) == 1 and refs[0].open > b.amount:
            chosen = refs  # Teilzahlung oder Abzug: vorausgewählt, Rest bleibt offen
    elif s.party_id is not None and not s.by_name:
        exact = [c for c in s.invoices if c.open == b.amount]
        with_skonto = [c for c in s.invoices if _skonto_fits(c, b)]
        if len(exact) == 1:
            chosen = exact
        elif not exact and len(with_skonto) == 1:
            chosen = with_skonto
    if s.payments and len(s.payments) == 1 and not chosen:
        return  # erfasste Zahlung hat Vorrang
    s.preselected = [c.id for c in chosen]
    if chosen:
        rest = sum((c.open for c in chosen), Decimal(0)) - b.amount
        s.skonto = rest > 0 and (_skonto_fits(chosen[-1], b) or mentions_skonto(b.remittance))


def _skonto_fits(c: InvoiceCandidate, b: Booking) -> bool:
    """Zahlung = offener Betrag abzüglich Skonto, gezahlt in der Frist (ein Cent Toleranz)."""
    if c.skonto_amount is None or c.skonto_until is None:
        return False
    return b.booking_date <= c.skonto_until and abs(c.open - c.skonto_amount - b.amount) <= CENT


# ---------- Einlesen ----------


def _sign(salt: str, account_id: uuid.UUID, entry: dict) -> str:
    payload = json.dumps([str(account_id), entry], sort_keys=True, default=str)
    return hmac.new(salt.encode(), payload.encode(), hashlib.sha256).hexdigest()


def _entry_dict(h: str, e: camt.Entry, email: str = "") -> dict:
    return {
        "entry_hash": h,
        "booking_date": e.booking_date.isoformat() if e.booking_date else None,
        "value_date": e.value_date.isoformat() if e.value_date else None,
        "amount": f"{e.amount:.2f}",
        "currency": e.currency,
        "counterparty_name": e.counterparty_name,
        "counterparty_iban": e.counterparty_iban,
        "counterparty_email": email,
        "remittance": e.remittance,
        "info": e.info,
        "end_to_end": e.end_to_end,
        "mandate_id": e.mandate_id,
    }


def _content(e: camt.Entry, email: str = "") -> dict:
    return {
        "booking_date": e.booking_date,
        "value_date": e.value_date,
        "amount": e.amount,
        "currency": e.currency[:3] or None,
        "counterparty_name": e.counterparty_name[:140] or None,
        "counterparty_iban": e.counterparty_iban[:34] or None,
        "counterparty_email": email[:254] or None,
        "remittance": e.remittance or None,
        "info": e.info[:500] or None,
        "end_to_end": e.end_to_end[:64] or None,
        "mandate_id": e.mandate_id[:64] or None,
    }


@dataclass
class _Item:
    """Buchung aus der Datei, gleich für CAMT, PayPal und C24."""

    hash: str
    entry: camt.Entry
    email: str = ""
    fee: bool = False


async def _account_for(
    session: AsyncSession, data: bytes, account_id: uuid.UUID | None
) -> tuple[BankAccount, list[_Item], tuple | None, int, int]:
    """Konto und Buchungen der Datei: CAMT über die IBAN, PayPal-CSV über das gewählte Konto
    (oder das einzige PayPal-Konto), seit 0.44 C24-CSV über die Kontonummer. Liefert (Konto,
    Buchungen, Schlussstand, vorgemerkt, übersprungen)."""
    if c24.looks_like(data):
        return await _card_account(session, data, account_id)
    if not paypal.looks_like(data):
        try:
            statement = camt.parse(data)
        except camt.CamtError as exc:
            raise Invalid(str(exc)) from exc
        account = await session.scalar(
            select(BankAccount).where(BankAccount.iban == statement.iban)
        )
        if account is None:
            raise Invalid(f"Kein Konto mit der IBAN {statement.iban} angelegt (Bank → Konten)")
        if account_id is not None and account.id != account_id:
            raise Invalid(f"Der Auszug gehört zum Konto „{account.name}“")
        hashes = camt.entry_hashes(account.hash_salt, account.iban or "", statement.entries)
        items = [_Item(h, e) for h, e in zip(hashes, statement.entries, strict=True)]
        return account, items, statement.closing_balance, 0, 0

    stmt = select(BankAccount).where(
        BankAccount.kind == "paypal", BankAccount.archived_at.is_(None)
    )
    if account_id is not None:
        stmt = stmt.where(BankAccount.id == account_id)
    accounts = list(await session.scalars(stmt))
    if not accounts:
        raise Invalid(
            "Kein PayPal-Konto angelegt (Bank → Konten)"
            if account_id is None
            else "Eine CSV-Datei lässt sich nur für ein PayPal-Konto einlesen"
        )
    if len(accounts) > 1:
        raise Invalid("Bitte das PayPal-Konto wählen, zu dem die Datei gehört")
    account = accounts[0]
    try:
        report = paypal.parse(data, account.email or "")
    except paypal.PaypalError as exc:
        raise Invalid(str(exc)) from exc
    items = [
        _Item(paypal.row_hash(account.hash_salt, r.ref), r.entry, r.counterparty_email, r.fee)
        for r in report.rows
    ]
    return account, items, report.closing_balance, report.pending, report.other


async def _card_account(
    session: AsyncSession, data: bytes, account_id: uuid.UUID | None
) -> tuple[BankAccount, list[_Item], tuple | None, int, int]:
    """C24-CSV (seit 0.44): Konto über die Kontonummer, die letzten zehn Stellen der IBAN."""
    try:
        report = c24.parse(data)
    except c24.C24Error as exc:
        raise Invalid(str(exc)) from exc
    number = report.account_number
    candidates = [
        a
        for a in await session.scalars(
            select(BankAccount).where(BankAccount.kind.in_(("card", "bank")))
        )
        if (a.iban or "")[-len(number) :] == number
    ]
    if not candidates:
        raise Invalid(
            f"Keine Karte mit der Kontonummer {number} angelegt (Bank → Konten, Art „Karte“ "
            "mit der IBAN der Karte)"
        )
    account = candidates[0]
    if account_id is not None and account.id != account_id:
        raise Invalid(f"Die Datei gehört zum Konto „{account.name}“")
    items = [_Item(c24.row_hash(account.hash_salt, r.ref), r.entry) for r in report.rows]
    return account, items, None, 0, report.other


async def _duplicates(session: AsyncSession, account: BankAccount, items: list[_Item]) -> set[str]:
    """Prüfsummen neuer Buchungen, die einer schon eingelesenen gleichen (seit 0.99): gleicher Tag
    und Betrag, Gegenkonto gleich oder auf einer Seite unbekannt. Dieselbe Zahlung sieht in der
    Umsatzliste, in CAMT und über FinTS verschieden aus. Jede vorhandene Buchung deckt nur eine
    neue; zwei echte gleiche Zahlungen gehen also nicht verloren."""
    booked = [i for i in items if i.entry.status == "BOOK" and i.entry.booking_date]
    if not booked:
        return set()
    hashes = {i.hash for i in booked}
    known = set(
        await session.scalars(
            select(BankLine.entry_hash).where(
                BankLine.account_id == account.id, BankLine.entry_hash.in_(hashes)
            )
        )
    )
    days = [i.entry.booking_date for i in booked]
    rows = await session.execute(
        select(
            BankLine.entry_hash,
            BankLine.booking_date,
            BankLine.amount,
            BankLine.counterparty_iban,
        ).where(
            BankLine.account_id == account.id,
            BankLine.booking_date.between(min(days), max(days)),
        )
    )
    others: dict[tuple, list[str]] = {}
    for h, on, amount, iban in rows:
        if h not in hashes:
            others.setdefault((on, amount), []).append(iban or "")
    out = set()
    fresh = [i for i in booked if i.hash not in known]
    # erst die mit gleichem Gegenkonto, dann die unklaren
    for exact in (True, False):
        for i in fresh:
            left = others.get((i.entry.booking_date, i.entry.amount), [])
            iban = i.entry.counterparty_iban
            match = next(
                (x for x in left if (x == iban if exact else not x or not iban)),
                None,
            )
            if i.hash not in out and match is not None:
                left.remove(match)
                out.add(i.hash)
    return out


async def import_statement(
    session: AsyncSession,
    settings,
    data: bytes,
    user_id: uuid.UUID | None,
    account_id: uuid.UUID | None = None,
) -> ImportOut:
    """Auszug lesen (CAMT oder seit 0.5 PayPal-CSV), neue geschäftliche Buchungen speichern
    (seit 0.4 auch Ausgänge), private nur als Prüfsumme; auf rein geschäftlichen Konten alle.
    PayPal-Gebühren werden gleich auf das Gebührenkonto gebucht. Invalid mit deutschem Text,
    wenn die Datei nicht passt."""
    account, items, closing, pending, skipped = await _account_for(session, data, account_id)
    return await import_items(
        session, settings, account, items, closing, pending, skipped, user_id, "Auszug"
    )


async def import_items(
    session: AsyncSession,
    settings,
    account: BankAccount,
    items: list[_Item],
    closing: tuple | None,
    pending: int,
    skipped: int,
    user_id: uuid.UUID | None,
    source: str,
) -> ImportOut:
    """Gelesene Buchungen übernehmen (Datei oder seit 0.45 PayPal-API); `source` für das
    Audit-Log, z. B. „Auszug“ oder „PayPal-Abruf“."""
    if account.archived_at is not None:
        raise Invalid(f"Konto „{account.name}“ ist archiviert")

    # Prüfsumme → Stand; private werden erneut geprüft (seit 0.43): Belege, die beim ersten
    # Einlesen fehlten (z. B. später gebuchte Eingangsrechnungen), machen sie geschäftlich
    known: dict[str, str] = dict(
        (
            await session.execute(
                select(BankLine.entry_hash, BankLine.status).where(
                    BankLine.account_id == account.id,
                    BankLine.entry_hash.in_([i.hash for i in items]),
                )
            )
        ).all()
    )
    ctx = await load_context(session, settings)
    # ohne Modul Buchhaltung oder bei unbekanntem Konto bekommen Gebühren nur eine Notiz
    fee_account = None if await links.check_account(session, ctx.fee_account) else ctx.fee_account
    counts = {
        "business": 0,
        "known": 0,
        "outgoing": 0,
        "pending": pending,
        "other": skipped,
        "fees": 0,
        "private_rule": 0,
    }
    private: list[PrivateEntry] = []
    # nur, wenn das Konto Umsatzlisten nutzt: sonst bleibt alles wie vor 0.99
    double = await _duplicates(session, account, items) if account.table_format else set()
    for item in items:
        e = item.entry
        if e.status != "BOOK":
            counts["pending"] += 1
            continue
        if e.amount == 0 or e.booking_date is None or (e.currency or "EUR") != "EUR":
            counts["other"] += 1
            continue
        status = known.get(item.hash)
        if status is not None and (status != "private" or item.fee):
            counts["known"] += 1
            continue
        if item.hash in double:
            entry = _entry_dict(item.hash, e, item.email)
            sig = _sign(account.hash_salt, account.id, entry)
            private.append(PrivateEntry(**entry, signature=sig, duplicate=True))
            continue
        known[item.hash] = "checked" if status == "private" else "new"
        if item.fee:
            line = BankLine(
                account_id=account.id,
                entry_hash=item.hash,
                created_by=user_id,
                **_content(e),
            )
            _done(line, "other", user_id, None if fee_account else FEE_INFO)
            line.account = fee_account
            session.add(line)
            counts["fees"] += 1
            continue
        booking = Booking(
            booking_date=e.booking_date,
            amount=e.amount,
            counterparty_name=e.counterparty_name,
            counterparty_iban=e.counterparty_iban,
            remittance=e.remittance,
            info=e.info,
            account_id=account.id,
            counterparty_email=item.email,
        )
        business, s = await suggest(session, ctx, booking)
        if status == "private":
            # schon als privat gespeichert: nur anbieten, wenn jetzt geschäftlich erkannt (nie
            # automatisch übernehmen, die Entscheidung bleibt beim Benutzer)
            if business:
                entry = _entry_dict(item.hash, e, item.email)
                sig = _sign(account.hash_salt, account.id, entry)
                private.append(PrivateEntry(**entry, signature=sig, recognized=True))
            elif "rule_private" in s.reasons:
                counts["private_rule"] += 1
            else:
                counts["known"] += 1
            continue
        if business or account.business_only:
            session.add(
                BankLine(
                    account_id=account.id,
                    entry_hash=item.hash,
                    status="open",
                    created_by=user_id,
                    **_content(e, item.email),
                )
            )
            counts["business"] += 1
            if e.amount < 0:
                counts["outgoing"] += 1
        else:
            session.add(BankLine(account_id=account.id, entry_hash=item.hash, status="private"))
            if "rule_private" in s.reasons:
                counts["private_rule"] += 1
            entry = _entry_dict(item.hash, e, item.email)
            private.append(
                PrivateEntry(**entry, signature=_sign(account.hash_salt, account.id, entry))
            )

    if closing is not None:
        value, on = closing
        if account.balance_date is None or on >= account.balance_date:
            account.balance, account.balance_date = value, on
    account.last_import_at = now()
    fees = f", {counts['fees']} Gebühren" if counts["fees"] else ""
    core_api.record_event(
        session,
        action="bank.imported",
        summary=f"{source} für „{account.name}“ eingelesen: {counts['business']} neu, "
        f"{sum(not p.recognized and not p.duplicate for p in private)} privat, "
        f"{sum(p.duplicate for p in private)} vielleicht doppelt, "
        f"{sum(p.recognized for p in private)} jetzt geschäftlich erkannt, "
        f"{counts['known']} schon bekannt{fees}",
        entity_type="bank.account",
        entity_id=account.id,
    )
    return ImportOut(
        account_id=account.id,
        account_name=account.name,
        entries=len(items) + pending + skipped,
        private=private,
        balance=account.balance,
        balance_date=account.balance_date,
        **counts,
    )


async def promote(
    session: AsyncSession,
    account_id: uuid.UUID,
    items: list[PrivateEntry],
    rule: bool,
    user_id: uuid.UUID | None,
) -> int:
    """Als privat ausgeblendete Buchungen doch übernehmen (geprüft über die Signatur)."""
    account = await session.get(BankAccount, account_id)
    if account is None:
        raise Invalid("Konto nicht gefunden")
    count = 0
    for item in items:
        entry = item.model_dump(mode="json", exclude={"signature", "recognized", "duplicate"})
        entry["amount"] = f"{item.amount:.2f}"
        if not hmac.compare_digest(_sign(account.hash_salt, account.id, entry), item.signature):
            raise Invalid("Buchung stammt nicht aus dem eingelesenen Auszug")
        line = await session.scalar(
            select(BankLine).where(
                BankLine.account_id == account.id,
                BankLine.entry_hash == item.entry_hash,
            )
        )
        if line is None:  # vielleicht doppelt, doch gewollt (seit 0.99)
            line = BankLine(account_id=account.id, entry_hash=item.entry_hash)
            session.add(line)
        elif line.status != "private":
            continue  # schon übernommen
        line.status = "open"
        line.created_by = user_id
        line.booking_date = item.booking_date
        line.value_date = item.value_date
        line.amount = item.amount
        line.currency = item.currency[:3] or None
        line.counterparty_name = item.counterparty_name[:140] or None
        line.counterparty_iban = item.counterparty_iban[:34] or None
        line.counterparty_email = item.counterparty_email[:254] or None
        line.remittance = item.remittance or None
        line.info = item.info[:500] or None
        line.end_to_end = item.end_to_end[:64] or None
        line.mandate_id = item.mandate_id[:64] or None
        count += 1
        if rule:
            await ensure_counterparty_rule(
                session, item.counterparty_iban, item.counterparty_email, "business", None, user_id
            )
    if count:
        core_api.record_event(
            session,
            action="bank.promoted",
            summary=f"{count} ausgeblendete Buchung(en) als geschäftlich übernommen",
            entity_type="bank.account",
            entity_id=account.id,
        )
    return count


async def ensure_counterparty_rule(
    session: AsyncSession,
    iban: str | None,
    email: str | None,
    classification: str,
    party_id: uuid.UUID | None,
    user_id: uuid.UUID | None,
    *,
    account: str | None = None,
    tax_rate: Decimal | None = None,
) -> BankRule | None:
    """Regel für die Gegenseite: nach IBAN, sonst seit 0.5 nach PayPal-E-Mail. None, wenn die
    Buchung keins von beiden nennt. Kunden gibt es nur an E-Mail-Regeln (IBAN der Kunden steht
    im Kundenstamm)."""
    if iban:
        return await ensure_rule(
            session,
            "iban",
            normalize_iban(iban),
            classification,
            None,
            user_id,
            account=account,
            tax_rate=tax_rate,
        )
    if email:
        return await ensure_rule(
            session,
            "email",
            email.strip().lower(),
            classification,
            party_id,
            user_id,
            account=account,
            tax_rate=tax_rate,
        )
    return None


async def ensure_rule(
    session: AsyncSession,
    kind: str,
    pattern: str,
    classification: str,
    party_id: uuid.UUID | None,
    user_id: uuid.UUID | None,
    *,
    account: str | None = None,
    tax_rate: Decimal | None = None,
) -> BankRule:
    """Regel nach IBAN oder E-Mail anlegen oder anpassen."""
    business = classification == "business"
    rule = await session.scalar(
        select(BankRule).where(BankRule.kind == kind, BankRule.pattern == pattern)
    )
    if rule is None:
        rule = BankRule(
            kind=kind,
            pattern=pattern,
            classification=classification,
            party_id=party_id,
            account=account if business else None,
            tax_rate=tax_rate if business and account else None,
            created_by=user_id,
        )
        session.add(rule)
    else:
        rule.classification = classification
        rule.party_id = party_id if business else None
        if account or not business:
            rule.account = account if business else None
            rule.tax_rate = tax_rate if business and account else None
    await session.flush()
    return rule


# ---------- Zuordnen ----------


def _note(line: BankLine) -> str:
    who = f": {line.counterparty_name}" if line.counterparty_name else ""
    return f"Kontoauszug {line.booking_date:%d.%m.%Y}{who}"[:200]


def _open_line(line: BankLine | None) -> BankLine:
    if line is None or line.status == "private":
        raise LookupError("Buchung nicht gefunden")
    if line.status != "open":
        raise Conflict("Buchung ist schon erledigt")
    return line


def _done(line: BankLine, result: str, user_id: uuid.UUID | None, note: str | None = None):
    line.status = "done"
    line.result = result
    line.note = note
    line.done_at = now()
    line.done_by = user_id


async def assign_invoices(
    session: AsyncSession,
    line: BankLine | None,
    allocations: list[tuple[uuid.UUID, Decimal, str | None]],
    learn: bool,
    user_id: uuid.UUID | None,
) -> None:
    """Buchung auf eine oder mehrere Rechnungen verteilen; je Rechnung eine Zahlung mit
    Herkunft, auf Wunsch den Rest ausbuchen (z. B. Skonto)."""
    line = _open_line(line)
    if line.amount < 0:
        raise Invalid("Ein Ausgang bezahlt Belege der Eingangsrechnungen")
    total = sum((a for _, a, _ in allocations), Decimal(0))
    if total != line.amount:
        raise Invalid(f"Verteilt sind {money(total)}, die Buchung hat {money(line.amount)}")
    if len({i for i, _, _ in allocations}) != len(allocations):
        raise Invalid("Jede Rechnung nur einmal auswählen")
    parties: set[uuid.UUID] = set()
    numbers: list[str] = []
    for invoice_id, amount, write_off_rest in allocations:
        try:
            created = await rechnungen.record_payment(
                session,
                invoice_id,
                paid_on=line.booking_date,
                amount=amount,
                source=SOURCE,
                source_ref=str(line.id),
                note=_note(line),
                write_off_rest=write_off_rest,
                created_by=user_id,
            )
        except rechnungen.PaymentError as exc:
            raise Invalid(str(exc)) from exc
        for p in created:
            session.add(BankLinePayment(line_id=line.id, payment_id=p.id, kind="created"))
            parties.add(p.party_id)
        if created and created[0].invoice_number:
            numbers.append(created[0].invoice_number)
    _done(line, "invoice", user_id)
    if learn and len(parties) == 1:
        await learn_partner(session, line, next(iter(parties)), user_id)
    core_api.record_event(
        session,
        action="bank.assigned",
        summary=f"Buchung vom {line.booking_date:%d.%m.%Y} über {money(line.amount)} "
        f"zugeordnet: {', '.join(numbers)}",
        entity_type=ENTITY,
        entity_id=line.id,
    )


async def assign_purchases(
    session: AsyncSession,
    line: BankLine | None,
    allocations: list[tuple[uuid.UUID, Decimal, bool]],
    learn: bool,
    user_id: uuid.UUID | None,
) -> None:
    """Buchung auf Belege der Eingangsrechnungen verteilen (seit 0.4): ein Ausgang bezahlt
    Rechnungen, ein Eingang erstattet Gutschriften. Je Beleg eine Zahlung mit Herkunft, auf
    Wunsch den Rest als Skonto."""
    line = _open_line(line)
    er = await links.purchases(session)
    if er is None:
        raise Invalid("Modul Eingangsrechnungen ist nicht aktiv")
    amount = abs(line.amount)
    total = sum((a for _, a, _ in allocations), Decimal(0))
    if total != amount:
        raise Invalid(f"Verteilt sind {money(total)}, die Buchung hat {money(amount)}")
    if len({i for i, _, _ in allocations}) != len(allocations):
        raise Invalid("Jeden Beleg nur einmal auswählen")
    kind = "invoice" if line.amount < 0 else "credit_note"
    parties: set[uuid.UUID | None] = set()
    numbers: list[str] = []
    for invoice_id, part, skonto_rest in allocations:
        inv = await er.get_invoice(session, invoice_id)
        if inv is None:
            raise Invalid("Beleg nicht gefunden")
        if inv.kind != kind:
            raise Invalid(
                "Ein Ausgang bezahlt Rechnungen, ein Eingang erstattet Gutschriften "
                f"(Beleg {inv.number or '–'})"
            )
        payments = [(part, "transfer")]
        if skonto_rest and inv.open_amount - part > 0:
            payments.append((inv.open_amount - part, "skonto"))
        for value, method in payments:
            try:
                p = await er.record_payment(
                    session,
                    invoice_id,
                    paid_on=line.booking_date,
                    amount=value,
                    method=method,
                    note=_note(line),
                    source=SOURCE,
                    source_ref=str(line.id),
                    user_id=user_id,
                )
            except er.PaymentError as exc:
                raise Invalid(str(exc)) from exc
            session.add(
                BankLinePayment(
                    line_id=line.id, payment_id=p.id, kind="created", module="eingangsrechnungen"
                )
            )
        parties.add(inv.party_id)
        numbers.append(inv.number or "–")
    _done(line, "invoice", user_id)
    party = next(iter(parties)) if len(parties) == 1 else None
    if learn and party is not None:
        await learn_partner(session, line, party, user_id)
    core_api.record_event(
        session,
        action="bank.assigned",
        summary=f"Buchung vom {line.booking_date:%d.%m.%Y} über {money(line.amount)} "
        f"Eingangsrechnungen zugeordnet: {', '.join(numbers)}",
        entity_type=ENTITY,
        entity_id=line.id,
    )


async def learn_partner(
    session: AsyncSession, line: BankLine, party_id: uuid.UUID, user_id: uuid.UUID | None
) -> None:
    """Gegenseite beim Partner merken: IBAN als Bankverbindung, PayPal-E-Mail als Regel mit
    Partner (seit 0.5)."""
    if line.counterparty_iban:
        await learn_customer_iban(session, line, party_id)
    elif line.counterparty_email:
        await ensure_rule(
            session, "email", line.counterparty_email.lower(), "business", party_id, user_id
        )


async def learn_customer_iban(session: AsyncSession, line: BankLine, party_id: uuid.UUID) -> bool:
    """Gegenkonto als Bankverbindung beim Kunden oder Lieferanten speichern (seit 0.2 statt
    einer IBAN-Regel).
    Ungültige IBAN: nichts speichern. Liefert, ob eine neue Bankverbindung entstand."""
    try:
        _, created = await core_api.add_party_bank_account(
            session,
            party_id,
            line.counterparty_iban or "",
            holder=(line.counterparty_name or None) and line.counterparty_name[:140],
            note=f"aus Kontoauszug vom {line.booking_date:%d.%m.%Y}"
            if line.booking_date
            else "aus Kontoauszug",
        )
    except ValueError:
        return False
    return created


async def migrate_rules(session: AsyncSession) -> tuple[int, list[tuple[str, str]]]:
    """Geschäftliche IBAN-Regeln mit Kunde als Bankverbindung beim Kunden anlegen und die Regel
    löschen. Liefert (übernommen, [(IBAN, Grund)] der nicht übernommenen; diese bleiben)."""
    rules = list(
        await session.scalars(
            select(BankRule).where(
                BankRule.kind == "iban",
                BankRule.classification == "business",
                BankRule.party_id.is_not(None),
            )
        )
    )
    moved, failed = 0, []
    for rule in rules:
        try:
            await core_api.add_party_bank_account(
                session, rule.party_id, rule.pattern, note=rule.note or "aus Regel im Modul Bank"
            )
        except ValueError as exc:
            failed.append((format_iban(rule.pattern), str(exc)))
            continue
        await session.delete(rule)
        moved += 1
    if moved:
        core_api.record_event(
            session,
            action="bank.rules_migrated",
            summary=f"{moved} IBAN-Regeln mit Kunde in den Kundenstamm übernommen",
            entity_type="bank.rule",
        )
    return moved, failed


async def payment_api(session: AsyncSession, module: str):
    """Schnittstelle des Moduls, dem die Zahlung gehört; None, wenn es nicht aktiv ist. Beide
    bieten `payments_by_ids`, `set_payment_source`, `delete_payment` und `PaymentError`."""
    if module == "rechnungen":
        return rechnungen
    return await links.purchases(session)


async def match_payments(
    session: AsyncSession,
    line: BankLine | None,
    payment_ids: list[uuid.UUID],
    user_id: uuid.UUID | None,
    module: str = "rechnungen",
) -> None:
    """Schon erfasste Zahlungen der Buchung zuordnen (keine neue Zahlung)."""
    line = _open_line(line)
    if len(set(payment_ids)) != len(payment_ids):
        raise Invalid("Jede Zahlung nur einmal auswählen")
    if module == "rechnungen" and line.amount < 0:
        raise Invalid("Ein Ausgang gehört zu Zahlungen der Eingangsrechnungen")
    api = await payment_api(session, module)
    if api is None:
        raise Invalid("Modul Eingangsrechnungen ist nicht aktiv")
    found = await api.payments_by_ids(session, payment_ids)
    if len(found) != len(payment_ids):
        raise Invalid("Zahlung nicht gefunden")
    total = sum((p.amount for p in found), Decimal(0))
    if total != abs(line.amount):
        raise Invalid(
            f"Die Zahlungen ergeben {money(total)}, die Buchung hat {money(abs(line.amount))}"
        )
    for p in found:
        try:
            await api.set_payment_source(session, p.id, SOURCE, str(line.id))
        except api.PaymentError as exc:
            raise Invalid(str(exc)) from exc
        session.add(
            BankLinePayment(line_id=line.id, payment_id=p.id, kind="matched", module=module)
        )
    _done(line, "matched", user_id)
    core_api.record_event(
        session,
        action="bank.matched",
        summary=f"Buchung vom {line.booking_date:%d.%m.%Y} über {money(line.amount)} "
        f"erfassten Zahlungen zugeordnet: " + ", ".join(p.invoice_number or "?" for p in found),
        entity_type=ENTITY,
        entity_id=line.id,
    )


async def mark_other(
    session: AsyncSession,
    line: BankLine | None,
    note: str | None,
    user_id: uuid.UUID | None,
    *,
    account: str | None = None,
    tax_rate: Decimal | None = None,
    rule: bool = False,
) -> None:
    """Geschäftlich ohne Beleg (z. B. Miete, Gebühren, Entnahme), seit 0.4 mit Konto und
    Steuersatz; auf Wunsch das Gegenkonto mit diesem Konto als Regel merken. Die Prüfung von
    Konto und Notiz macht die API (Fehler am Feld)."""
    line = _open_line(line)
    _done(line, "other", user_id, note)
    line.account = account
    line.tax_rate = tax_rate.quantize(CENT) if account and tax_rate is not None else None
    if rule and account:
        await ensure_counterparty_rule(
            session,
            line.counterparty_iban,
            line.counterparty_email,
            "business",
            None,
            user_id,
            account=account,
            tax_rate=line.tax_rate,
        )
    what = f"auf Konto {account}" if account else "ohne Beleg"
    if account and line.tax_rate:
        what += f" ({core_api.format_money(line.tax_rate)} % Steuer)"
    core_api.record_event(
        session,
        action="bank.other",
        summary=f"Buchung vom {line.booking_date:%d.%m.%Y} über {money(line.amount)} {what} "
        "erledigt" + (f": {note}" if note else ""),
        entity_type=ENTITY,
        entity_id=line.id,
    )


async def transfer(
    session: AsyncSession,
    line: BankLine | None,
    other: BankLine | None,
    user_id: uuid.UUID | None,
) -> None:
    """Umbuchung zwischen eigenen Konten (seit 0.4): beide Buchungen zusammen erledigen."""
    line = _open_line(line)
    if other is None or other.status == "private":
        raise Invalid("Gegenbuchung nicht gefunden")
    if other.status != "open":
        raise Conflict("Gegenbuchung ist schon erledigt")
    if other.account_id == line.account_id:
        raise Invalid("Die Gegenbuchung muss auf einem anderen eigenen Konto sein")
    if other.amount != -line.amount:
        raise Invalid("Die Gegenbuchung muss denselben Betrag mit umgekehrtem Vorzeichen haben")
    for a, b in ((line, other), (other, line)):
        _done(a, "transfer", user_id)
        a.transfer_line_id = b.id
    core_api.record_event(
        session,
        action="bank.transfer",
        summary=f"Umbuchung vom {line.booking_date:%d.%m.%Y} über {money(abs(line.amount))} "
        "zwischen eigenen Konten erledigt",
        entity_type=ENTITY,
        entity_id=line.id,
    )


async def make_private(
    session: AsyncSession, line: BankLine | None, rule: bool, user_id: uuid.UUID | None
) -> None:
    """Inhalt löschen, Prüfsumme bleibt; auf Wunsch das Gegenkonto als privat merken."""
    line = _open_line(line)
    if rule:
        await ensure_counterparty_rule(
            session, line.counterparty_iban, line.counterparty_email, "private", None, user_id
        )
    for column in CONTENT:
        setattr(line, column, None)
    line.status = "private"
    line.note = None
    core_api.record_event(
        session,
        action="bank.private",
        summary="Buchung als privat markiert (Inhalt gelöscht)",
        entity_type=ENTITY,
        entity_id=line.id,
    )


async def undo(session: AsyncSession, line: BankLine | None, user_id: uuid.UUID | None) -> None:
    """Erledigte Buchung wieder öffnen: angelegte Zahlungen entfernen, zugeordnete lösen."""
    if line is None or line.status == "private":
        raise LookupError("Buchung nicht gefunden")
    if line.status != "done":
        raise Conflict("Buchung ist nicht erledigt")
    found = list(
        await session.scalars(select(BankLinePayment).where(BankLinePayment.line_id == line.id))
    )
    for link in found:
        api = await payment_api(session, link.module)
        if api is None:
            raise Conflict("Modul Eingangsrechnungen ist nicht aktiv")
        if link.kind == "created":
            await api.delete_payment(session, link.payment_id)
        else:
            try:
                await api.set_payment_source(session, link.payment_id, None, None)
            except api.PaymentError:
                pass  # im anderen Modul schon entfernt
        await session.delete(link)
    summary = f"Zuordnung der Buchung vom {line.booking_date:%d.%m.%Y} über {money(line.amount)} "
    if line.result == "transfer" and line.transfer_line_id is not None:
        other = await session.get(BankLine, line.transfer_line_id)
        if other is not None and other.transfer_line_id == line.id:
            _reopen(other)
    _reopen(line)
    core_api.record_event(
        session,
        action="bank.undone",
        summary=summary + "rückgängig gemacht",
        entity_type=ENTITY,
        entity_id=line.id,
    )


def _reopen(line: BankLine) -> None:
    line.status, line.result, line.note, line.done_at, line.done_by = "open", None, None, None, None
    line.account = line.tax_rate = line.transfer_line_id = None


async def sync_removed(session: AsyncSession) -> int:
    """Zahlungen, die in den Rechnungen oder Eingangsrechnungen entfernt wurden, lösen; hat
    eine erledigte Buchung keine Zahlung mehr, ist sie wieder offen. Rückgabe: wieder geöffnete
    Buchungen. Zahlungen eines nicht aktiven Moduls bleiben unberührt."""
    found = list(await session.scalars(select(BankLinePayment)))
    if not found:
        return 0
    gone = []
    for module in {x.module for x in found}:
        api = await payment_api(session, module)
        if api is None:
            continue
        mine = [x for x in found if x.module == module]
        alive = {p.id for p in await api.payments_by_ids(session, [x.payment_id for x in mine])}
        gone += [x for x in mine if x.payment_id not in alive]
    if not gone:
        return 0
    await session.execute(
        delete(BankLinePayment).where(BankLinePayment.id.in_([x.id for x in gone]))
    )
    reopened = 0
    for line_id in {x.line_id for x in gone}:
        left = await session.scalar(
            select(func.count())
            .select_from(BankLinePayment)
            .where(BankLinePayment.line_id == line_id)
        )
        line = await session.get(BankLine, line_id)
        if line is not None and not left and line.status == "done":
            line.status, line.result, line.done_at, line.done_by = "open", None, None, None
            reopened += 1
    return reopened


# ---------- Aufräumen nach Frist (seit 0.3) ----------


async def purge(session: AsyncSession, settings) -> int:
    """Buchungen löschen, deren Aufbewahrungsfrist abgelaufen ist (Mandant ist gebunden).

    Stichtag nach Buchungstag, bei privaten (ohne Inhalt) nach dem Einlesen. Verknüpfungen zu
    Zahlungen gehen mit (CASCADE); die Zahlungen an den Rechnungen bleiben.
    """
    conf = await core_api.module_settings(session, settings, BankEinstellungen)
    cutoff = core_api.retention_cutoff(conf.retention_years)
    day = func.coalesce(BankLine.booking_date, func.date(BankLine.created_at))
    ids = (await session.scalars(delete(BankLine).where(day < cutoff).returning(BankLine.id))).all()
    sent = await session.scalars(
        delete(BankTransfer)
        .where(func.date(BankTransfer.created_at) < cutoff)
        .returning(BankTransfer.id)
    )
    return len(ids) + len(sent.all())


# ---------- PayPal über die API (seit 0.45) ----------

PAYPAL_OVERLAP = timedelta(days=3)  # neue Zahlungen erscheinen bis zu drei Stunden später
PAYPAL_FIRST = timedelta(days=31)  # erster Abruf ohne früheres Einlesen


async def paypal_api_account(session: AsyncSession, conf: BankEinstellungen) -> BankAccount:
    email = (conf.paypal_api_email or "").strip().lower()
    account = await session.scalar(
        select(BankAccount).where(BankAccount.kind == "paypal", BankAccount.email == email)
    )
    if account is None:
        raise Invalid(f"Kein PayPal-Konto mit der E-Mail {email} angelegt (Bank → Konten)")
    return account


async def fetch_paypal(
    session: AsyncSession, settings, user_id: uuid.UUID | None, automatic: bool = False
) -> ImportOut:
    """Umsätze des PayPal-Kontos aus den Einstellungen über die API holen und einlesen. Seit
    dem letzten Einlesen mit Überlappung, beim ersten Mal 31 Tage. Automatisch nur auf rein
    geschäftlichen Konten (private Buchungen sieht sonst niemand zum „doch übernehmen“)."""
    conf = await core_api.module_settings(session, settings, BankEinstellungen)
    if not conf.paypal_api_enabled:
        raise Invalid("Der Abruf über die PayPal-API ist nicht eingerichtet (Einstellungen)")
    if conf.paypal_client_secret is None or not conf.paypal_client_id:
        raise Invalid("Client-ID oder Secret der PayPal-App fehlt (Einstellungen)")
    account = await paypal_api_account(session, conf)
    if automatic and not account.business_only:
        raise Invalid(
            f"„{account.name}“ ist nicht rein geschäftlich: dort nur über „PayPal abrufen“"
        )
    end = now()
    start = (
        account.last_import_at - PAYPAL_OVERLAP if account.last_import_at else end - PAYPAL_FIRST
    )
    try:
        report = await paypal_api.fetch(
            conf.paypal_client_id,
            conf.paypal_client_secret.get_secret_value(),
            account.email or "",
            start,
            end,
        )
    except paypal_api.PaypalApiError as exc:
        raise Invalid(str(exc)) from exc
    items = [
        _Item(paypal.row_hash(account.hash_salt, r.ref), r.entry, r.counterparty_email, r.fee)
        for r in report.rows
    ]
    return await import_items(
        session,
        settings,
        account,
        items,
        report.closing_balance,
        report.pending,
        report.other,
        user_id,
        "PayPal-Abruf",
    )


async def paypal_job(session: AsyncSession, settings) -> int | None:
    """Hintergrundaufgabe „paypal“: neue geschäftliche Buchungen oder None, wenn nicht
    eingerichtet. Fehler (Anmeldung, Recht, Konto) erscheinen unter System → Module."""
    conf = await core_api.module_settings(session, settings, BankEinstellungen)
    if not conf.paypal_api_enabled:
        return None
    try:
        result = await fetch_paypal(session, settings, None, automatic=True)
    except Invalid as exc:
        raise RuntimeError(str(exc)) from exc
    return result.business
