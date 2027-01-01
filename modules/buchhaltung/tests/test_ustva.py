"""Umsatzsteuer-Voranmeldung (seit 0.94): Fristen, Vordruck, Ist und Soll, Vorsteuer, Bank,
Kleinunternehmer, Rechnungen aus dem Ausland, Einträge, Abgabe, Berichtigung und Rechte."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from auvo_erp.auth.mfa import mfa_required
from auvo_erp.testing import CSRF, add_user, assign_role, login, make_app
from conftest import COMPANY
from fastapi.testclient import TestClient
from test_eur import CUSTOMER, ER, SETTINGS, SUPPLIER, line, party

from auvo_erp_buchhaltung import BuchhaltungModul
from auvo_erp_buchhaltung.ustva import service
from auvo_erp_buchhaltung.ustva.forms import FORM_2027, form_for
from auvo_erp_buchhaltung.ustva.periods import Period, easter, periods, workday

URL = "/api/buchhaltung/ustva"
# Voriges Jahr: alle Zeiträume sind zu Ende
YEAR = date.today().year - 1
COMPANY_FIELDS = set(COMPANY)
QUARTER = {"method": "ist", "interval": "quarter"}


def ok(r, status=200):
    assert r.status_code == status, r.text
    return r.json()


def setup(api, year: int = YEAR, **config):
    return ok(api.put(f"{URL}/years/{year}", json=QUARTER | config))


def sale(api, service_day: date, paid: list[tuple[date, str]] = (), gross="119.00", rate=19):
    p = party(api, CUSTOMER)
    data = {
        "party_id": p["id"],
        "service_date": str(service_day),
        "lines": [
            {"kind": "free", "name": "Leistung", "unit_price_gross": gross, "tax_rate": rate}
        ],
    }
    inv = ok(api.post("/api/rechnungen/invoices", json=data), 201)
    inv = ok(api.post(f"/api/rechnungen/invoices/{inv['id']}/finalize"))
    for day, amount in paid:
        r = api.post(
            f"/api/rechnungen/invoices/{inv['id']}/payments",
            json={"paid_on": str(day), "amount": amount},
        )
        assert r.status_code in (200, 201), r.text
    return inv


def purchase(api, day: date, lines: list[dict], supplier: dict | None = None):
    p = party(api, SUPPLIER | (supplier or {}))
    data = {"party_id": p["id"], "invoice_date": str(day), "supplier_number": "RE-1"}
    inv = ok(api.post(ER, json=data | {"lines": lines}), 201)
    pdf = f"%PDF-1.4 {inv['id']}".encode()
    ok(api.post(f"{ER}/{inv['id']}/files", files={"file": ("r.pdf", pdf, "application/pdf")}), 201)
    return ok(api.post(f"{ER}/{inv['id']}/book"))


def detail(api, number: int, year: int = YEAR) -> dict:
    return ok(api.get(f"{URL}/periods/{year}/{number}"))


def values(d: dict) -> dict[str, str]:
    """Kennzahlen mit Wert."""
    out = {}
    for ln in d["lines"]:
        if ln["base_kz"] and Decimal(ln["base"]):
            out[ln["base_kz"]] = ln["base"]
        if ln["tax_kz"] and Decimal(ln["tax"]):
            out[ln["tax_kz"]] = ln["tax"]
    return out


def states(api, year: int = YEAR) -> list[str]:
    return [p["state"] for p in ok(api.get(f"{URL}/years/{year}"))["periods"]]


# ---------- Fristen und Vordruck ----------


def test_zeitraeume_und_fristen():
    assert [p.label for p in periods(2027, "quarter")][0] == "I. Quartal 2027"
    assert Period(2027, 42).start == date(2027, 4, 1) and Period(2027, 42).end == date(2027, 6, 30)
    assert Period(2028, 2).end == date(2028, 2, 29)
    # 10. Januar 2027 ist ein Sonntag
    assert Period(2026, 44).due(False) == date(2027, 1, 11)
    assert Period(2026, 44).due(True) == date(2027, 2, 10)
    assert Period(2027, 12).due(False) == date(2028, 1, 10)
    assert Period(2027, 11).due(True) == date(2028, 1, 10)
    assert (easter(2027), easter(2026)) == (date(2027, 3, 28), date(2026, 4, 5))
    # Karfreitag 10. April 2020, danach Ostern
    assert workday(date(2020, 4, 10)) == date(2020, 4, 14)
    assert workday(date(2027, 12, 25)) == date(2027, 12, 27)


def test_vordruck_2027():
    numbers = [ln.number for ln in FORM_2027.lines]
    assert numbers == list(range(13, 53))
    kz = [k for ln in FORM_2027.lines for k in (ln.base, ln.tax) if k]
    assert len(kz) == len(set(kz))
    # amtliche Texte: Zeile 37 = Zeilen 13 bis 18 und 25 bis 32 (Zeile 17 hat keine Steuer)
    totals = {ln.number: ln.total for ln in FORM_2027.lines if ln.total}
    assert sorted(totals[37]) == [n for n in range(13, 33) if n != 17 and not 19 <= n <= 24]
    assert totals[45] == {37: 1} | {n: -1 for n in range(38, 45)}
    assert totals[48] == {45: 1, 46: 1, 47: 1} and totals[50] == {48: 1, 49: -1}
    assert form_for(2026) is FORM_2027


# ---------- Rechnen ----------


def test_ohne_festlegung(api, company):
    o = ok(api.get(f"{URL}/years/{YEAR}"))
    assert o["config"] is None and o["periods"] == []
    assert api.get(f"{URL}/periods/{YEAR}/41").status_code == 409
    assert ok(api.get(f"{URL}/due"))["configured"] is False


def test_ist_und_soll(api, company):
    jan, mar, jun = date(YEAR, 1, 15), date(YEAR, 3, 20), date(YEAR, 6, 15)
    sale(api, mar, [(jan, "19.00"), (jun, "100.00")])
    setup(api)
    assert values(detail(api, 41)) == {"81": "15", "83": "2.85"}
    assert values(detail(api, 42)) == {"81": "84", "83": "15.96"}
    setup(api, method="soll", interval="month")
    assert values(detail(api, 1)) == {"81": "15", "83": "2.85"}
    assert values(detail(api, 3)) == {"81": "84", "83": "15.96"}
    assert values(detail(api, 6)) == {}


def test_storno_mit_ersatzrechnung(api, company):
    """Neue Rechnung für dieselbe Leistung: Der alte Zeitraum bleibt richtig."""
    setup(api, method="soll")
    day = date(YEAR, 5, 5)
    inv = sale(api, day)
    assert values(detail(api, 42))["81"] == "100"
    ok(api.post(f"/api/rechnungen/invoices/{inv['id']}/cancel"), 201)
    # ohne Ersatz mindert das Storno erst heute
    assert values(detail(api, 42))["81"] == "100"
    data = {
        "party_id": inv["party_id"],
        "service_date": str(day),
        "lines": [{"kind": "free", "name": "Leistung", "unit_price_gross": "238.00"}],
    }
    new = ok(api.post("/api/rechnungen/invoices", json=data), 201)
    ok(api.post(f"/api/rechnungen/invoices/{new['id']}/finalize"))
    assert values(detail(api, 42))["81"] == "200"


def test_vorsteuer_und_belege(api, company):
    setup(api)
    day = date(YEAR, 8, 20)
    purchase(
        api,
        day,
        [
            line("Ware", "100.00", "3400"),
            line("Buch", "50.00", "4940", rate=7),
            line("Geschenk", "80.00", "4635"),  # nicht abziehbar, § 15 Abs. 1a UStG
        ],
    )
    sale(api, day, [(day, "238.00")], gross="238.00")
    d = detail(api, 43)
    assert values(d) == {"81": "200", "66": "22.50", "83": "15.50"}
    items = ok(api.get(f"{URL}/periods/{YEAR}/43/items", params={"line": 38}))
    assert sorted(i["vat"] for i in items) == ["19.00", "3.50"]
    assert items[0]["link"].startswith("/eingangsrechnungen/")
    items = ok(api.get(f"{URL}/periods/{YEAR}/43/items", params={"line": 13}))
    assert [(i["net"], i["vat"]) for i in items] == [("200.00", "38.00")]
    assert detail(api, 42)["period"]["payment"] == "0.00"


def test_ohne_steuer_ist_unklar(api, company):
    setup(api)
    day = date(YEAR, 2, 3)
    sale(api, day, [(day, "50.00")], gross="50.00", rate=0)
    d = detail(api, 41)
    assert values(d) == {} and d["period"]["preliminary"]
    check = next(c for c in d["checks"] if c["id"] == "unklar")
    assert "0 % Umsatzsteuer: Grund fehlt" in check["items"][0]


def untaxed(api, case: str, day: date, country: str = "DE", **values) -> dict:
    """Rechnung ohne Umsatzsteuer: Waren netto 100, Leistung netto 50."""
    address = CUSTOMER["addresses"][0] | {"country": country}
    vat_id = "ATU12345678" if country == "AT" else None
    p = party(api, CUSTOMER | {"vat_id": vat_id, "addresses": [address]})
    lines = [
        {"kind": "free", "name": "Ware", "unit_price_gross": "119.00"},
        {"kind": "free", "name": "Montage", "unit_price_gross": "59.50", "is_service": True},
    ]
    data = {"party_id": p["id"], "service_date": str(day), "tax_case": case, "lines": lines}
    inv = ok(api.post("/api/rechnungen/invoices", json=data | values), 201)
    inv = ok(api.post(f"/api/rechnungen/invoices/{inv['id']}/finalize"))
    assert inv["total_gross"] == "150.00"
    return inv


def test_ohne_umsatzsteuer(api, company):
    """Steuerfall je Rechnung (seit 0.96) bestimmt die Kennzahl; EU zählt ohne Zahlung."""
    current = ok(api.get("/api/company"))
    fields = {k: v for k, v in current.items() if k in COMPANY_FIELDS}
    ok(api.put("/api/company", json=fields | {"vat_id": "DE123456789"}))
    setup(api)
    day = date(YEAR, 2, 10)
    untaxed(api, "eu", day, "AT")
    # Leistung im 1. Quartal, Ware mit der (heutigen) Rechnung, spätestens Ende des Folgemonats
    assert values(detail(api, 41)) == {"41": "100", "21": "50"}
    paid = date(YEAR, 5, 5)
    for case, country in (("export", "CH"), ("reverse", "DE"), ("exempt", "DE")):
        inv = untaxed(api, case, day, country, tax_reason="Steuerfrei nach § 4 UStG")
        r = api.post(
            f"/api/rechnungen/invoices/{inv['id']}/payments",
            json={"paid_on": str(paid), "amount": "150.00"},
        )
        assert r.status_code in (200, 201), r.text
    assert values(detail(api, 42)) == {"43": "100", "45": "50", "60": "150", "48": "150"}


def test_bank(api, company, fake_bank):
    setup(api)
    fake_bank.day = date(YEAR, 11, 2)
    fake_bank.bookings = [
        ("-119.00", "4970", "19"),
        ("-50.00", "4970", None),  # Gebühren ohne Steuer
        ("1190.00", "8400", "19"),
        ("-500.00", "1780", None),  # Vorauszahlung an das Finanzamt
        ("300.00", "1890", None),  # Einlage
    ]
    fake_bank.unsettled = 2
    d = detail(api, 44)
    assert values(d) == {"81": "1000", "66": "19.00", "83": "171.00"}
    assert [c["id"] for c in d["checks"] if c["level"] == "error"] == ["bank"]


def test_eintraege_von_hand(api, company):
    setup(api)
    body = {"year": YEAR, "period": 41, "line": 30, "base": "100", "tax": "19", "note": "Werbung"}
    e = ok(api.post(f"{URL}/entries", json=body), 201)
    ok(api.post(f"{URL}/entries", json=body | {"line": 41, "base": None}), 201)
    ok(api.post(f"{URL}/entries", json=body | {"line": 13, "tax": None, "base": "10.90"}), 201)
    assert values(detail(api, 41)) == {
        "81": "10", "46": "100", "47": "19.00", "67": "19.00", "83": "1.90",
    }  # fmt: skip
    for wrong in ({"line": 37}, {"line": 49}, {"line": 30, "tax": None}, {"line": 41}, {"line": 9}):
        assert api.post(f"{URL}/entries", json=body | wrong).status_code == 422, wrong
    assert api.post(f"{URL}/entries", json=body | {"period": 3}).status_code == 404
    assert api.delete(f"{URL}/entries/{e['id']}").status_code == 204
    assert "46" not in values(detail(api, 41))


def test_abschlag_und_schlussrechnung(api, company):
    """Der Abschlag zählt mit der Zahlung, die Schlussrechnung nur mit dem Rest."""
    setup(api, method="soll")
    p = party(api, CUSTOMER)

    def create(kind: str, day: date, gross: str, **extra) -> dict:
        body = {"party_id": p["id"], "kind": kind, "service_date": str(day)} | extra
        lines = [{"kind": "free", "name": "Folierung", "unit_price_gross": gross}]
        inv = ok(api.post("/api/rechnungen/invoices", json=body | {"lines": lines}), 201)
        return ok(api.post(f"/api/rechnungen/invoices/{inv['id']}/finalize"))

    advance = create("advance", date(YEAR, 1, 5), "119.00")
    pay = {"paid_on": str(date(YEAR, 2, 5)), "amount": "119.00"}
    r = api.post(f"/api/rechnungen/invoices/{advance['id']}/payments", json=pay)
    assert r.status_code in (200, 201), r.text
    assert values(detail(api, 41))["81"] == "100"
    final = create("final", date(YEAR, 5, 5), "357.00", advance_ids=[advance["id"]])
    assert final["amount_due"] == "238.00"
    assert values(detail(api, 41))["81"] == "100"
    assert values(detail(api, 42))["81"] == "200"


def test_ist_stimmt_mit_der_euer_ueberein(api, company):
    """Bei Ist-Versteuerung sind Umsatz und Umsatzsteuer eines Jahres in beiden gleich."""
    setup(api)
    for month, gross in ((2, "119.00"), (5, "238.00"), (12, "33.33")):
        day = date(YEAR, month, 3)
        sale(api, day, [(day, gross)], gross=gross)
    r = ok(api.get("/api/buchhaltung/eur/report", params={"year": YEAR}))
    eur = {Decimal(ln["abz"]) for ln in r["lines"]}
    items = [
        i
        for n in (41, 42, 43, 44)
        for i in ok(api.get(f"{URL}/periods/{YEAR}/{n}/items", params={"line": 13}))
    ]
    assert len(items) == 3
    assert sum(Decimal(i["net"]) for i in items) in eur
    assert sum(Decimal(i["vat"]) for i in items) in eur


# ---------- Ausland und Kleinunternehmer ----------


@pytest.fixture
def small(api, company):
    ok(api.put(SETTINGS, json={"values": {"small_business_years": str(YEAR)}}))


def test_kleinunternehmer(api, small):
    day = date(YEAR, 4, 4)
    purchase(api, day, [line("Ware", "100.00", "3400")])
    assert states(api) == ["none"] * 4  # ohne Einrichtung
    assert values(detail(api, 42)) == {}
    # Rechnung aus der EU ohne Steuer: Der Zeitraum muss gemeldet werden
    foreign = {"company_name": "Versand B.V.", "vat_id": "NL123456789B01"}
    purchase(api, day, [line("Software", "50.00", "4970", rate=0)], foreign)
    d = detail(api, 42)
    assert states(api) == ["none", "overdue", "none", "none"]
    due = ok(api.get(f"{URL}/due"))
    assert f"II. Quartal {YEAR}" in due["year_of"]
    check = next(c for c in d["checks"] if c["id"] == "ausland")
    assert "Auch Kleinunternehmer schulden" in check["items"][0]
    assert "Versand B.V." in check["items"][1]
    body = {"year": YEAR, "period": 42, "line": 30, "base": "50", "tax": "9.50", "note": "Versand"}
    ok(api.post(f"{URL}/entries", json=body), 201)
    d = detail(api, 42)
    assert values(d) == {"46": "50", "47": "9.50", "83": "9.50"}
    assert not d["period"]["preliminary"]


def test_ausland_mit_vorsteuerabzug(api, company):
    setup(api)
    purchase(
        api,
        date(YEAR, 4, 4),
        [line("Werbung", "50.00", "4600", rate=0)],
        {"company_name": "Ads Ltd.", "vat_id": "IE1234567A"},
    )
    check = next(c for c in detail(api, 42)["checks"] if c["id"] == "ausland")
    assert "am Beleg" in check["items"][0].replace("Am Beleg", "am Beleg")


NL = {"company_name": "Versand B.V.", "vat_id": "NL123456789B01"}
US = {"company_name": "Tools Inc."}


@pytest.mark.parametrize(
    ("case", "rate", "expected"),
    [
        ("eu_goods", 19, {"89": "100", "61": "19.00"}),
        ("eu_goods", 7, {"93": "100", "61": "7.00"}),
        ("eu_service", 19, {"46": "100", "47": "19.00", "67": "19.00"}),
        ("third_service", 19, {"84": "100", "85": "19.00", "67": "19.00"}),
        ("domestic", 7, {"84": "100", "85": "7.00", "67": "7.00"}),
        ("import", None, {"62": "100.00", "83": "-100.00"}),
        ("none", None, {}),
    ],
)
def test_steuerschuld_aus_belegen(api, company, case, rate, expected):
    """Der Betrieb schuldet die Steuer: Zeile der Steuer und Vorsteuer, zusammen null."""
    setup(api)
    ln = line("Ware", "100.00", "3400", rate=0) | {"tax_case": case, "case_rate": rate}
    purchase(api, date(YEAR, 4, 4), [ln], NL)
    d = detail(api, 42)
    got = values(d)
    # Zeilen 25/26 zeigen die Steuer ohne eigene Kennzahl
    assert got == expected
    assert not [c for c in d["checks"] if c["id"] in ("ausland", "doppelt")]


def test_steuerschuld_aus_beleg_und_von_hand(api, company):
    setup(api)
    ln = line("Porto", "50.00", "4910", rate=0) | {"tax_case": "eu_service"}
    purchase(api, date(YEAR, 4, 4), [ln], NL)
    body = {"year": YEAR, "period": 42, "line": 30, "base": "50", "tax": "9.50", "note": "Versand"}
    ok(api.post(f"{URL}/entries", json=body), 201)
    check = next(c for c in detail(api, 42)["checks"] if c["id"] == "doppelt")
    assert check["items"][0].startswith("Zeile 30:")


def test_auslaendische_steuer_ist_keine_vorsteuer(api, company):
    setup(api)
    purchase(api, date(YEAR, 4, 4), [line("Hotel", "100.00", "4660", rate=21)], NL)
    d = detail(api, 42)
    assert values(d) == {}
    check = next(c for c in d["checks"] if c["id"] == "fremde_steuer")
    assert "Versand B.V." in check["items"][0]


def test_steuerschuld_kleinunternehmer(api, small):
    """Steuer ohne Vorsteuer; der Zeitraum muss gemeldet werden."""
    day = date(YEAR, 4, 4)
    ln = line("Porto", "50.00", "4910", rate=0) | {"tax_case": "eu_service"}
    purchase(api, day, [ln], NL)
    ln = line("Einfuhrumsatzsteuer", "20.00", "3400", rate=0) | {"tax_case": "import"}
    purchase(api, day, [ln], US)
    d = detail(api, 42)
    assert values(d) == {"46": "50", "47": "9.50", "83": "9.50"}
    assert states(api) == ["none", "overdue", "none", "none"]


# ---------- Festlegungen und Abgabe ----------


def test_festlegungen_gelten_weiter(api, company):
    setup(api, interval="month", extension=True, special_prepayment="110")
    c = ok(api.get(f"{URL}/years/{YEAR + 1}"))["config"]
    assert c["inherited"] and c["extension"] and c["special_prepayment"] is None
    assert values(detail(api, 12)) == {"39": "110.00", "83": "-110.00"}
    assert values(detail(api, 11)) == {}
    r = api.put(f"{URL}/years/{YEAR}", json=QUARTER | {"special_prepayment": "5"})
    assert r.status_code == 422
    setup(api, interval="none")
    assert ok(api.get(f"{URL}/years/{YEAR}"))["periods"] == []


@pytest.fixture
def fast_pdf(monkeypatch):
    async def render(*args, **kwargs):
        return b"%PDF-1.4 Test"

    monkeypatch.setattr(service, "render_pdf", render)


def test_abgabe_und_berichtigung(api, company, fast_pdf):
    setup(api)
    day = date(YEAR, 2, 3)
    sale(api, day, [(day, "119.00")])
    assert states(api)[0] == "overdue"
    body = {"year": YEAR, "period": 41, "filed_on": str(date(YEAR, 4, 9)), "note": "Ticket 1"}
    early = api.post(f"{URL}/filings", json=body | {"filed_on": str(date(YEAR, 3, 31))})
    assert early.status_code == 422
    later = str(date.today() + timedelta(days=1))
    assert api.post(f"{URL}/filings", json=body | {"filed_on": later}).status_code == 422
    f = ok(api.post(f"{URL}/filings", json=body), 201)
    assert (f["payment"], f["corrected"], f["preliminary"]) == ("19.00", False, False)
    assert states(api)[0] == "filed"
    assert api.post(f"{URL}/filings", json=body).status_code == 409
    pdf = api.get(f"{URL}/filings/{f['id']}/pdf")
    assert pdf.content.startswith(b"%PDF") and f"UStVA-{YEAR}-41.pdf" in str(pdf.headers)
    # Versteuerung und Zeitraum stehen jetzt fest, die Dauerfrist nicht
    r = api.put(f"{URL}/years/{YEAR}", json=QUARTER | {"method": "soll"})
    assert r.status_code == 409
    setup(api, extension=True)

    sale(api, day, [(day, "1190.00")], gross="1190.00")
    d = detail(api, 41)
    assert d["period"]["state"] == "changed"
    assert d["deviations"] == [
        "Kennzahl 81: abgegeben 100,00 €, heute 1.100,00 €",
        "Kennzahl 83: abgegeben 19,00 €, heute 209,00 €",
    ]
    again = ok(api.post(f"{URL}/filings", json=body), 201)
    assert again["corrected"] is True
    d = detail(api, 41)
    assert d["period"]["state"] == "filed" and len(d["filings"]) == 2


def test_vorlaeufig_nur_mit_bestaetigung(api, company, fast_pdf, fake_bank):
    setup(api)
    fake_bank.unsettled = 1
    body = {"year": YEAR, "period": 41, "filed_on": str(date(YEAR, 4, 9))}
    assert api.post(f"{URL}/filings", json=body).status_code == 409
    f = ok(api.post(f"{URL}/filings", json=body | {"confirm_preliminary": True}), 201)
    assert f["preliminary"] is True


def test_pdf(api, company):
    setup(api)
    day = date(YEAR, 2, 3)
    sale(api, day, [(day, "119.00")])
    body = {"year": YEAR, "period": 41, "filed_on": str(date(YEAR, 4, 9))}
    f = ok(api.post(f"{URL}/filings", json=body), 201)
    assert len(api.get(f"{URL}/filings/{f['id']}/pdf").content) > 5000


def test_sondervorauszahlung_vorschlag(api, company, fast_pdf):
    setup(api, interval="month", extension=True)
    before = YEAR - 1
    setup(api, before, interval="month")
    day = date(before, 7, 7)
    sale(api, day, [(day, "1190.00")], gross="1190.00")
    url = f"{URL}/years/{YEAR}"
    assert ok(api.get(url))["suggested_prepayment"] is None
    for n in range(1, 13):
        body = {"year": before, "period": n, "filed_on": str(date(before + 1, 2, 1))}
        ok(api.post(f"{URL}/filings", json=body), 201)
    assert ok(api.get(url))["suggested_prepayment"] == "17"  # 190 / 11


def test_dashboard_und_jahresabschluss(api, company, fast_pdf):
    setup(api)
    due = ok(api.get(f"{URL}/due"))
    late = [p["label"] for p in due["periods"] if due["year_of"][p["label"]] == YEAR]
    assert len(late) == 4
    assert due["periods"][-1]["state"] == "running"
    section = ok(api.get(f"/api/buchhaltung/jahr/{YEAR}"))["sections"][-1]
    item = next(i for i in section["items"] if i["id"] == "ustva")
    assert item["state"] == "open" and "I. Quartal" in item["details"][1]


def test_rechte(db_url, tenant_id, api):
    user = add_user(db_url, tenant_id, "stb@example.com", name="Steuerberatung")
    assign_role(db_url, tenant_id, user, "accounting")
    with TestClient(
        make_app(db_url, [("buchhaltung", lambda: BuchhaltungModul)]), headers=CSRF
    ) as c:
        login(c, "stb@example.com")
        assert c.get(f"{URL}/years/{YEAR}").status_code == 200
        assert c.put(f"{URL}/years/{YEAR}", json=QUARTER).status_code == 403
    assert mfa_required(frozenset({"buchhaltung.ustva.manage"}))
