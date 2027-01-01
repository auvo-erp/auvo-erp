"""Zeitpunkte für die Umsatzsteuer-Voranmeldung (seit 0.94), durchgerechnet ohne Datenbank.
Wege über die API und die Datenbank prüft das Modul Buchhaltung (`test_ustva.py`)."""

import uuid
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from auvo_erp_rechnungen.vat import _Events, _split

JAN, FEB, MAR, APR = (date(2027, m, 10) for m in (1, 2, 3, 4))


def line(gross: str, rate: int = 19, service: bool = False):
    return SimpleNamespace(
        kind="free",
        quantity=Decimal(1),
        unit_price_gross=Decimal(gross),
        discount_percent=Decimal(0),
        tax_rate=Decimal(rate),
        is_service=service,
    )


def doc(
    kind="invoice",
    service=FEB,
    lines=(),
    payments=(),
    deductions=(),
    small=False,
    day=None,
    case=None,
):
    lines = list(lines) or [line("119.00")]
    gross = sum(x.quantity * x.unit_price_gross for x in lines)
    vat = sum(
        (x.unit_price_gross * x.tax_rate / (100 + x.tax_rate)).quantize(Decimal("0.01"))
        for x in lines
    )
    return SimpleNamespace(
        id=uuid.uuid4(),
        kind=kind,
        number=kind,
        party_id=None,
        service_date=service,
        service_date_end=None,
        invoice_date=day or service,
        discount_percent=Decimal(0),
        lines=lines,
        small_business=small,
        tax_case=case,
        vat_id=None,
        legacy=False,
        total_gross=gross,
        total_vat=Decimal(0) if small or case else vat,
        payments=[SimpleNamespace(paid_on=d, amount=Decimal(a), method=m) for d, a, m in payments],
        deductions=[SimpleNamespace(advance_id=a.id) for a in deductions],
    )


def run(method: str, *docs, finals=None, advances=(), corrections=()):
    b = _Events(finals or {}, (lambda _: True) if method == "ist" else (lambda _: False))
    b.advances = {a.id: a for a in advances}
    for d in docs:
        b.advance(d) if d.kind == "advance" else b.invoice(d)
    for d, original, replaced in corrections:
        b.correction(d, original, replaced)
    return sorted((e.day.month, str(e.net), str(e.vat)) for e in b.out)


def test_ist_zaehlt_zahlungen_soll_die_leistung():
    inv = doc(payments=[(MAR, "119.00", "transfer")])
    assert run("ist", inv) == [(3, "100.00", "19.00")]
    assert run("soll", inv) == [(2, "100.00", "19.00")]
    assert run("ist", doc()) == []


def test_vorkasse_zaehlt_bei_soll_schon_am_zahltag():
    inv = doc(payments=[(JAN, "59.50", "paypal"), (MAR, "59.50", "transfer")])
    assert run("soll", inv) == [(1, "50.00", "9.50"), (2, "50.00", "9.50")]
    assert run("ist", inv) == [(1, "50.00", "9.50"), (3, "50.00", "9.50")]


def test_skonto_und_ausfall():
    inv = doc(payments=[(MAR, "116.62", "transfer"), (MAR, "2.38", "skonto")])
    assert run("soll", inv) == [(2, "100.00", "19.00"), (3, "-2.00", "-0.38")]
    assert run("ist", inv) == [(3, "98.00", "18.62")]
    b = _Events({}, lambda _: False)
    b.advances = {}
    b.invoice(doc(payments=[(APR, "119.00", "bad_debt")]))
    assert [(e.day.month, e.uncollectible) for e in b.out] == [(2, False), (4, True)]
    # Verrechnung mit einer Gutschrift bewegt nichts
    assert run("ist", doc(payments=[(MAR, "119.00", "offset")])) == []
    assert run("soll", doc(payments=[(MAR, "119.00", "offset")])) == [(2, "100.00", "19.00")]


def test_mehrere_steuersaetze():
    inv = doc(lines=[line("119.00"), line("107.00", 7)], payments=[(MAR, "113.00", "transfer")])
    assert run("ist", inv) == [(3, "50.00", "3.50"), (3, "50.00", "9.50")]
    parts = _split(
        Decimal("100.00"), {(Decimal(r), False): [Decimal(1), Decimal(0)] for r in (0, 7, 19)}
    )
    assert sum(g for g, _ in parts.values()) == Decimal("100.00")


def test_abschlag_und_schlussrechnung():
    advance = doc("advance", JAN, [line("59.50")], [(JAN, "59.50", "transfer")])
    late = doc("advance", JAN, [line("23.80")], [(APR, "23.80", "transfer")])
    final = doc("final", MAR, [line("119.00")], [(APR, "35.70", "transfer")], [advance, late])
    kw = {"finals": {advance.id: final, late.id: final}, "advances": [advance, late]}
    # Soll: der unbezahlte Abschlag ist mit der Leistung fällig und zählt später nicht noch einmal
    assert run("soll", advance, late, final, **kw) == [(1, "50.00", "9.50"), (3, "50.00", "9.50")]
    assert run("ist", advance, late, final, **kw) == [
        (1, "50.00", "9.50"),
        (4, "20.00", "3.80"),
        (4, "30.00", "5.70"),
    ]
    # Schlussrechnung storniert: Der Abschlag bleibt versteuert
    storno = doc("cancellation", MAR, [line("-119.00")], day=APR)
    assert run("soll", final, advances=[advance, late], corrections=[(storno, final, False)]) == [
        (3, "50.00", "9.50"),
        (4, "-50.00", "-9.50"),
    ]


def test_storno_und_korrektur():
    inv = doc()
    storno = doc("cancellation", lines=[line("-119.00")], day=APR)
    assert run("soll", inv, corrections=[(storno, inv, False)])[-1] == (4, "-100.00", "-19.00")
    # ersetzt: am Leistungstag, dort zählt auch die neue Rechnung
    assert run("soll", inv, corrections=[(storno, inv, True)])[0] == (2, "-100.00", "-19.00")
    # vor der Leistung storniert: hebt sich am Leistungstag auf
    early = doc("cancellation", lines=[line("-119.00")], day=JAN)
    assert run("soll", inv, corrections=[(early, inv, False)])[0] == (2, "-100.00", "-19.00")
    assert run("ist", inv, corrections=[(storno, inv, False)]) == []
    credit = doc("credit_note", lines=[line("-11.90")], payments=[(APR, "-11.90", "transfer")])
    credit.invoice_date = MAR
    assert run("soll", corrections=[(credit, inv, False)]) == [(3, "-10.00", "-1.90")]
    assert run("ist", corrections=[(credit, inv, False)]) == [(4, "-10.00", "-1.90")]


def test_kleinunternehmer_erst_mit_der_leistung():
    inv = doc(small=True, payments=[(JAN, "59.50", "transfer"), (MAR, "59.50", "transfer")])
    assert run("ist", inv) == [(2, "59.50", "0.00"), (3, "59.50", "0.00")]
    assert sum(Decimal(n) for _, n, _ in run("soll", inv)) == Decimal("119.00")
    assert {m for m, _, _ in run("soll", inv)} == {2}
    assert run("ist", doc("advance", small=True, payments=[(JAN, "9.00", "cash")])) == []


def test_eu_zaehlt_ohne_zahlung():
    """§ 18b UStG: Leistungen am Leistungstag, Waren mit der Rechnung, spätestens am Ende des
    Monats nach der Lieferung; Ist-Versteuerung und Zahlungen ändern daran nichts."""

    def eu(*docs, **kw):
        b = _Events({}, lambda _: True)
        for d in docs:
            b.eu(d, kw.get("original"), kw.get("replaced", False))
        return sorted((str(e.day), str(e.net), e.is_service, e.tax_case) for e in b.out)

    goods, service = line("100.00", 0), line("50.00", 0, service=True)
    paid = [(APR, "150.00", "transfer")]
    inv = doc(lines=[goods, service], day=MAR, case="eu", payments=paid)
    assert eu(inv) == [("2027-02-10", "50.00", True, "eu"), ("2027-03-10", "100.00", False, "eu")]
    late = doc(lines=[goods], service=JAN, day=APR, case="eu")
    assert eu(late) == [("2027-02-28", "100.00", False, "eu")]
    assert eu(doc("advance", lines=[service], case="eu")) == []
    # Storno: am Tag des Stornos, mit Ersatzrechnung am ursprünglichen Tag
    storno = doc("cancellation", lines=[line("-100.00", 0)], day=APR, case="eu")
    assert eu(storno, original=late) == [("2027-04-10", "-100.00", False, "eu")]
    assert eu(storno, original=late, replaced=True) == [("2027-02-28", "-100.00", False, "eu")]
