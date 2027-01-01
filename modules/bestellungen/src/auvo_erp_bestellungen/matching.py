"""Rechnungspositionen auf Bestellpositionen verteilen (reine Rechnung, ohne Datenbank).

Zuordnung je Position, der erste Treffer gilt: von Hand gewählt, Artikel, Nummer des Lieferanten,
Bezeichnung, zuletzt Menge und Preis (nur wenn eindeutig). Mengen füllen die Bestellpositionen
der Reihe nach; was darüber hinaus berechnet ist, steht bei der letzten. Übrig bleiben
Nebenkosten (Versand, Zuschläge, Nachlässe) und nicht bestellte Ware. Gutschriften zählen negativ.
"""

import re
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal

ZERO = Decimal(0)
# Bezeichnungen, die keine Ware sind
EXTRA = re.compile(
    r"versand(?!karton|tasche|beutel|h[üu]lle|material)|porto|fracht|lieferkosten"
    r"|verpackung(?!smaterial)|mindermenge|zuschlag|nachlass|rabatt"
    r"|pauschale|express|maut|bearbeitungsgeb|servicegeb|transport|nachnahme",
    re.IGNORECASE,
)
_NON_WORD = re.compile(r"[\W_]+")


@dataclass(frozen=True)
class Entry:
    """Teil einer Rechnungsposition an einer Bestellposition."""

    invoice_id: uuid.UUID
    position: int
    line_id: uuid.UUID
    quantity: Decimal
    net: Decimal
    gross: Decimal
    unit_net: Decimal
    unit_differs: bool = False


@dataclass(frozen=True)
class Rest:
    """Position ohne Bestellposition: Nebenkosten (`extra`) oder nicht bestellt."""

    invoice_id: uuid.UUID
    position: int
    name: str
    quantity: Decimal
    net: Decimal
    gross: Decimal
    extra: bool
    chosen: bool = False  # von Hand als Nebenkosten markiert


@dataclass
class Match:
    entries: list[Entry] = field(default_factory=list)
    rest: list[Rest] = field(default_factory=list)

    def charged(self, line_id: uuid.UUID) -> Decimal:
        return sum((e.quantity for e in self.entries if e.line_id == line_id), ZERO)


def key(value: str | None) -> str:
    return " ".join(_NON_WORD.sub(" ", (value or "").lower()).split())


def _single_item(lines: list) -> list:
    """Nur nehmen, wenn alle Treffer derselbe Artikel sind (eine Nummer kann für alle Größen
    gelten)."""
    return lines if len({(x.item_id, key(x.name)) for x in lines}) == 1 else []


def _candidates(ln, lines: Sequence, quantity: Decimal, unit_net: Decimal) -> list:
    if ln.item_id is not None and (hit := [x for x in lines if x.item_id == ln.item_id]):
        return hit
    # Artikel passt nicht: Nummer und Name zählen nur bei freien Bestellpositionen
    pool = [x for x in lines if ln.item_id is None or x.item_id is None]
    if number := key(ln.supplier_item_number):
        same = [x for x in pool if key(x.supplier_number) == number]
        if hit := _single_item(same):
            return hit
        # gleiche Nummer für mehrere Varianten: nur noch unter diesen suchen
        pool = same or pool
    if hit := _single_item([x for x in pool if key(x.name) == key(ln.name)]):
        return hit
    if EXTRA.search(ln.name):
        return []
    exact = [
        x
        for x in pool
        if x.price_net is not None
        and x.quantity == quantity
        and abs(x.price_net - unit_net) < Decimal("0.005")
    ]
    return exact if len(exact) == 1 else []


def match(
    lines: Sequence,
    invoices: Iterable,
    chosen: dict[tuple[uuid.UUID, int], uuid.UUID | None] | None = None,
    allowed: dict[uuid.UUID, set[uuid.UUID]] | None = None,
) -> Match:
    """`lines`: Positionen aller beteiligten Bestellungen; `invoices`: Belege in der Reihenfolge,
    in der sie die Bestellung füllen; `allowed`: Bestellungen je Beleg (leer: alle)."""
    chosen = chosen or {}
    by_id = {x.id: x for x in lines}
    charged: dict[uuid.UUID, Decimal] = {x.id: ZERO for x in lines}
    result = Match()
    for inv in invoices:
        pool = [x for x in lines if allowed is None or x.order_id in allowed.get(inv.id, ())]
        credit = -1 if inv.kind == "credit_note" else 1
        for ln in inv.lines:
            factor = 1 + ln.tax_rate / 100
            amount = ln.amount * credit
            net = amount / factor if inv.prices_gross else amount
            gross = amount if inv.prices_gross else amount * factor
            quantity = abs(ln.quantity)
            unit_net = abs(net) / quantity if quantity else ZERO
            manual = (inv.id, ln.position) in chosen
            target = by_id.get(chosen.get((inv.id, ln.position)))
            if manual:
                hits = [target] if target else []
            else:
                hits = _candidates(ln, pool, quantity, unit_net) if quantity else []
            if not hits:
                extra = manual or ln.no_item or net < 0 or bool(EXTRA.search(ln.name))
                if net or not extra:
                    result.rest.append(
                        Rest(inv.id, ln.position, ln.name, quantity, net, gross, extra, manual)
                    )
                continue
            minus = net < 0
            differs = ln.unit is not None and ln.unit != hits[0].unit
            if differs:  # z. B. Karton statt Stück: Menge nicht vergleichbar
                quantity = max(sum((x.quantity - charged[x.id] for x in hits), ZERO), ZERO)
            for x, part in _split(hits, charged, quantity, minus):
                share = part / quantity if quantity else Decimal(1)
                part = -part if minus else part
                charged[x.id] += part
                result.entries.append(
                    Entry(
                        inv.id,
                        ln.position,
                        x.id,
                        part,
                        net * share,
                        gross * share,
                        unit_net,
                        differs,
                    )
                )
    return result


def _split(hits: list, charged: dict, quantity: Decimal, minus: bool) -> list[tuple]:
    """Menge auf die Positionen verteilen; der Überhang geht an die letzte."""
    parts = []
    rest = quantity
    for x in reversed(hits) if minus else hits:
        room = charged[x.id] if minus else x.quantity - charged[x.id]
        take = min(max(room, ZERO), rest)
        if take > 0:
            parts.append([x, take])
            rest -= take
    if rest > 0 or not parts:
        if parts and parts[-1][0] is hits[-1]:
            parts[-1][1] += rest
        else:
            parts.append([hits[-1], rest])
    return [tuple(p) for p in parts]


def extras_share(result: Match) -> dict[int, tuple[Decimal, Decimal]]:
    """Nebenkosten je Beleg nach Warenwert auf die Einträge verteilen: Index → (netto, brutto)."""
    goods: dict[uuid.UUID, Decimal] = {}
    extra: dict[uuid.UUID, list[Decimal]] = {}
    for e in result.entries:
        goods[e.invoice_id] = goods.get(e.invoice_id, ZERO) + e.net
    for r in result.rest:
        if r.extra:
            sums = extra.setdefault(r.invoice_id, [ZERO, ZERO])
            sums[0] += r.net
            sums[1] += r.gross
        else:  # nicht bestellte Ware trägt ihren Anteil am Versand
            goods[r.invoice_id] = goods.get(r.invoice_id, ZERO) + r.net
    shares = {}
    for i, e in enumerate(result.entries):
        net, gross = extra.get(e.invoice_id, (ZERO, ZERO))
        total = goods.get(e.invoice_id, ZERO)
        part = e.net / total if total else ZERO
        shares[i] = (net * part, gross * part)
    return shares
