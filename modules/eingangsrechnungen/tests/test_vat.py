"""Vorsteuer für die Umsatzsteuer-Voranmeldung (seit 0.94), durchgerechnet ohne Datenbank."""

import uuid
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from auvo_erp_eingangsrechnungen.vat import _events

JAN, FEB, MAR, APR = (date(2027, m, 10) for m in (1, 2, 3, 4))


def bill(lines=(("3400", "100.00", 19),), payments=(), invoiced=FEB, service=None, kind="invoice"):
    taxes: dict[Decimal, Decimal] = {}
    for _, net, rate in lines:
        taxes[Decimal(rate)] = taxes.get(Decimal(rate), Decimal(0)) + Decimal(net)
    groups = [
        SimpleNamespace(tax_rate=r, net=n, vat=(n * r / 100).quantize(Decimal("0.01")))
        for r, n in taxes.items()
    ]
    return SimpleNamespace(
        id=uuid.uuid4(),
        number="ER1",
        kind=kind,
        party_id=None,
        supplier_name="Lieferant",
        invoice_date=invoiced,
        service_date=service,
        service_date_end=None,
        booked_at=None,
        prices_gross=False,
        lines=[
            SimpleNamespace(
                account=a, amount=Decimal(n), tax_rate=Decimal(r), tax_case=None, case_rate=None
            )
            for a, n, r in lines
        ],
        taxes=groups,
        total_gross=sum(g.net + g.vat for g in groups),
        payments=[SimpleNamespace(paid_on=d, amount=Decimal(a), method=m) for d, a, m in payments],
    )


def run(inv):
    return sorted((e.day.month, e.account, str(e.net), str(e.vat)) for e in _events(inv))


def test_rechnung_und_leistung_nicht_die_zahlung():
    assert run(bill(payments=[(APR, "119.00", "transfer")])) == [(2, "3400", "100.00", "19.00")]
    assert run(bill()) == [(2, "3400", "100.00", "19.00")]
    # Rechnung vor der Leistung, bezahlt danach: mit der Leistung
    paid_late = bill(service=MAR, payments=[(APR, "119.00", "transfer")])
    assert run(paid_late) == [(3, "3400", "100.00", "19.00")]


def test_vorauszahlung_und_skonto():
    inv = bill(service=MAR, payments=[(JAN, "59.50", "paypal"), (APR, "59.50", "transfer")])
    # im Januar bezahlt, die Rechnung kam im Februar
    assert run(inv) == [(2, "3400", "50.00", "9.50"), (3, "3400", "50.00", "9.50")]
    inv = bill(payments=[(MAR, "116.62", "transfer"), (MAR, "2.38", "skonto")])
    assert run(inv) == [(2, "3400", "100.00", "19.00"), (3, "3400", "-2.00", "-0.38")]


def test_gutschrift_und_verrechnung():
    credit = bill(kind="credit_note", payments=[(MAR, "119.00", "offset")])
    assert run(credit) == [(2, "3400", "-100.00", "-19.00")]


def test_konten_und_saetze_ohne_rundungsfehler():
    lines = [("3400", "0.05", 19), ("4970", "0.05", 19), ("4600", "0.05", 19), ("4900", "9", 7)]
    inv = bill(lines)
    found = _events(inv)
    for t in inv.taxes:
        assert sum(e.vat for e in found if e.tax_rate == t.tax_rate) == t.vat
        assert sum(e.net for e in found if e.tax_rate == t.tax_rate) == t.net


# ---------- Steuerschuld des Betriebs (seit 0.97) ----------


def owed(case, lines=(("4970", "100.00", 0),), **kwargs):
    inv = bill(lines, **kwargs)
    for ln in inv.lines:
        ln.tax_case, ln.case_rate = case, None if case in ("import", "none") else Decimal(19)
    return inv


def test_steuerschuld_entsteht_mit_leistung_oder_rechnung():
    late = dict(service=JAN, invoiced=APR)
    # Leistung aus der EU: mit der Leistung, auch wenn die Rechnung später kommt
    assert run(owed("eu_service", **late)) == [(1, "4970", "100.00", "0.00")]
    # sonst mit der Rechnung, spätestens Ende des Folgemonats
    for case in ("eu_goods", "third_service", "domestic"):
        assert run(owed(case, **late)) == [(2, "4970", "100.00", "0.00")]
        assert run(owed(case, service=FEB, invoiced=MAR)) == [(3, "4970", "100.00", "0.00")]
        assert run(owed(case, service=MAR, invoiced=FEB)) == [(3, "4970", "100.00", "0.00")]


def test_steuerschuld_vorauszahlung_und_skonto():
    early = dict(service=MAR, payments=[(JAN, "40.00", "transfer"), (APR, "60.00", "transfer")])
    halves = [(1, "4970", "40.00", "0.00"), (3, "4970", "60.00", "0.00")]
    assert run(owed("eu_service", **early)) == halves
    assert run(owed("domestic", **early)) == halves
    # Anzahlung auf Ware aus der EU: erst mit dem Erwerb
    assert run(owed("eu_goods", **early)) == [(3, "4970", "100.00", "0.00")]
    skonto = owed("eu_goods", payments=[(MAR, "2.00", "skonto"), (MAR, "98.00", "transfer")])
    assert run(skonto) == [(2, "4970", "100.00", "0.00"), (3, "4970", "-2.00", "-0.00")]


def test_einfuhrumsatzsteuer_zaehlt_ganz_als_steuer():
    inv = owed("none", [("3800", "30.00", 0), ("3800", "57.00", 0)])
    inv.lines[1].tax_case = "import"
    assert run(inv) == [(2, "3800", "0.00", "57.00"), (2, "3800", "30.00", "0.00")]
