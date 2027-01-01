"""Verteilung der Rechnungspositionen auf die Bestellung (ohne Datenbank)."""

import uuid
from decimal import Decimal as D
from types import SimpleNamespace as N

from auvo_erp_bestellungen.matching import extras_share, match


def line(name="Folie", quantity=10, price="2.00", item=None, number=None, unit="C62"):
    return N(
        id=uuid.uuid4(),
        order_id=None,
        item_id=item,
        name=name,
        supplier_number=number,
        quantity=D(quantity),
        unit=unit,
        price_net=price and D(price),
    )


def bill(*lines, kind="invoice", gross=False):
    rows = [
        N(
            position=i,
            name=x.get("name", "Folie"),
            supplier_item_number=x.get("number"),
            quantity=D(x.get("quantity", 1)),
            unit=x.get("unit"),
            tax_rate=D(19),
            amount=D(x["amount"]),
            item_id=x.get("item"),
            no_item=x.get("no_item", False),
        )
        for i, x in enumerate(lines, 1)
    ]
    return N(id=uuid.uuid4(), kind=kind, prices_gross=gross, lines=rows)


def test_menge_fuellt_der_reihe_nach_und_ueberhang_bleibt_hinten():
    item = uuid.uuid4()
    a, b = line(quantity=4, item=item), line(quantity=3, item=item)
    first = bill({"item": item, "quantity": 5, "amount": "10.00"})
    second = bill({"item": item, "quantity": 4, "amount": "8.00"})
    m = match([a, b], [first, second])
    assert (m.charged(a.id), m.charged(b.id)) == (4, 5)
    assert sum(e.net for e in m.entries) == 18
    credit = bill({"item": item, "quantity": 6, "amount": "12.00"}, kind="credit_note")
    m = match([a, b], [first, second, credit])
    assert (m.charged(a.id), m.charged(b.id)) == (3, 0)
    assert sum(e.net for e in m.entries) == 6


def test_gleiche_nummer_fuer_mehrere_groessen():
    s, xl = (
        line(f"Polo {n}", quantity=q, item=uuid.uuid4(), number="P-1")
        for n, q in (("S", 2), ("XL", 5))
    )
    # nur die Nummer: mehrdeutig, Menge und Preis entscheiden
    m = match(
        [s, xl], [bill({"name": "Poloshirt", "number": "p 1", "quantity": 5, "amount": "10"})]
    )
    assert m.charged(xl.id) == 5 and m.charged(s.id) == 0
    m = match(
        [s, xl], [bill({"name": "Poloshirt", "number": "P-1", "quantity": 7, "amount": "14"})]
    )
    assert [r.extra for r in m.rest] == [False]


def test_andere_artikel_treffen_nicht():
    a = line("Folie", item=uuid.uuid4(), number="X")
    m = match([a], [bill({"name": "Folie", "number": "X", "item": uuid.uuid4(), "amount": "20"})])
    assert not m.entries and not m.rest[0].extra


def test_nebenkosten_nach_warenwert():
    a, b = line("A", quantity=1, price="30"), line("B", quantity=1, price="10")
    inv = bill(
        {"name": "A", "amount": "30"},
        {"name": "B", "amount": "10"},
        {"name": "Versandkosten", "amount": "8"},
        {"name": "Kleinteil", "amount": "40"},
    )
    m = match([a, b], [inv])
    assert [(r.name, r.extra) for r in m.rest] == [("Versandkosten", True), ("Kleinteil", False)]
    # das nicht bestellte Teil trägt die Hälfte
    assert [s[0] for s in extras_share(m).values()] == [3, 1]


def test_versandkarton_ist_ware():
    names = {"Versandkarton": False, "Versand DHL": True, "Verpackungsmaterial": False}
    m = match([], [bill(*({"name": n, "amount": "5"} for n in names))])
    assert {r.name: r.extra for r in m.rest} == names


def test_brutto_und_andere_einheit():
    a = line(quantity=100)
    m = match([a], [bill({"amount": "119", "quantity": 1, "unit": "SET"}, gross=True)])
    [e] = m.entries
    assert e.unit_differs and (e.quantity, e.net, e.gross) == (100, 100, 119)


def test_nur_die_zugeordnete_bestellung_und_von_hand():
    a, b = line("Folie"), line("Folie")
    a.order_id, b.order_id = uuid.uuid4(), uuid.uuid4()
    inv = bill({"quantity": 2, "amount": "4"}, {"name": "Unbekannt", "amount": "7"})
    m = match([a, b], [inv], {}, {inv.id: {b.order_id}})
    assert (m.charged(a.id), m.charged(b.id)) == (0, 2)
    m = match([a, b], [inv], {(inv.id, 2): b.id})
    assert m.charged(b.id) == 1 and not m.rest
    m = match([a, b], [inv], {(inv.id, 2): None})
    assert m.rest[0].extra and m.rest[0].chosen
