"""EÜR 0.1: Zeilen aus Zahlungen der Rechnungen, Eingangsrechnungen und Bank, Kleinunternehmer,
Jahreswerte von Hand, Prüfungen, Drill-down, CSV, PDF und Abschluss. Alle Daten erfunden."""

from datetime import date
from decimal import Decimal

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from auvo_erp import core_api
from auvo_erp.testing import CSRF, add_user, assign_role, login, make_app
from conftest import COMPANY
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from auvo_erp_buchhaltung import BuchhaltungModul
from auvo_erp_buchhaltung.eur.compute import Flow, build_lines
from auvo_erp_buchhaltung.eur.forms import FORM_2026

TODAY = date.today()
YEAR = TODAY.year
EUR = "/api/buchhaltung/eur"
SETTINGS = "/api/modules/buchhaltung/settings"
TABLES = [
    "bh_accounts",
    "bh_assets",
    "bh_ec_filings",
    "bh_eur_closings",
    "bh_eur_manual_values",
    "bh_trips",
    "bh_vat_entries",
    "bh_vat_filings",
    "bh_vat_years",
    "bh_year_items",
]
CUSTOMER = {
    "kind": "company",
    "company_name": "Brandt Logistik GmbH",
    "is_customer": True,
    "addresses": [
        {"kind": "billing", "street": "Hafenstraße 3", "postal_code": "20457", "city": "Hamburg"}
    ],
}
SUPPLIER = {
    "kind": "company",
    "company_name": "Textil Großhandel Nord GmbH",
    "is_customer": False,
    "is_supplier": True,
}
ER = "/api/eingangsrechnungen/invoices"


def sql(db_url: str, query: str) -> list:
    engine = create_engine(db_url)
    try:
        with engine.begin() as conn:
            return conn.execute(text(query)).all()
    finally:
        engine.dispose()


def party(api, data: dict) -> dict:
    # „Nur PDF“: Rechnungen ohne E-Rechnung, die Tests brauchen keinen KoSIT-Prüfdienst
    r = api.post("/api/parties", json={"invoice_format": "pdf"} | data)
    assert r.status_code == 201, r.text
    return r.json()


def sale(api, gross: str = "119.00", paid: str | None = None) -> dict:
    """Festgeschriebene Rechnung, bezahlt (ganz oder `paid`)."""
    p = party(api, CUSTOMER)
    lines = [{"kind": "free", "name": "Folierung", "unit_price_gross": gross}]
    r = api.post("/api/rechnungen/invoices", json={"party_id": p["id"], "lines": lines})
    assert r.status_code == 201, r.text
    r = api.post(f"/api/rechnungen/invoices/{r.json()['id']}/finalize")
    assert r.status_code == 200, r.text
    inv = r.json()
    r = api.post(
        f"/api/rechnungen/invoices/{inv['id']}/payments",
        json={"paid_on": str(TODAY), "amount": paid or gross},
    )
    assert r.status_code in (200, 201), r.text
    return inv


def purchase(api, lines: list[dict], pay: bool = True) -> dict:
    """Gebuchte Eingangsrechnung, bezahlt."""
    p = party(api, SUPPLIER)
    data = {"lines": lines, "invoice_date": str(TODAY), "supplier_number": f"RE-{len(lines)}"}
    r = api.post(ER, json=data | {"party_id": p["id"]})
    assert r.status_code == 201, r.text
    inv = r.json()
    pdf = f"%PDF-1.4 {inv['id']}".encode()
    r = api.post(f"{ER}/{inv['id']}/files", files={"file": ("re.pdf", pdf, "application/pdf")})
    assert r.status_code == 201, r.text
    inv = api.post(f"{ER}/{inv['id']}/book").json()
    if pay:
        r = api.post(
            f"{ER}/{inv['id']}/payments",
            json={"paid_on": str(TODAY), "amount": inv["total_gross"], "method": "transfer"},
        )
        assert r.status_code in (200, 201), r.text
    return inv


def line(name: str, price: str, account: str, qty: int = 1, rate: int = 19) -> dict:
    return {
        "name": name,
        "quantity": qty,
        "unit_price": price,
        "tax_rate": rate,
        "account": account,
    }


def report(api, **params) -> dict:
    r = api.get(f"{EUR}/report", params={"year": YEAR} | params)
    assert r.status_code == 200, r.text
    return r.json()


def values(rep: dict) -> dict[int, str]:
    """Zeilen mit Betrag: {Zeile: Betrag}, zweispaltige als "abz/nabz"."""
    out = {}
    for ln in rep["lines"]:
        if Decimal(ln["abz"]) or Decimal(ln["nabz"]):
            out[ln["number"]] = ln["abz"] + (f"/{ln['nabz']}" if ln["twocol"] else "")
    return out


def check(rep: dict, check_id: str) -> dict:
    return next(c for c in rep["checks"] if c["id"] == check_id)


# ---------- Datenbank und Formular ----------


def test_migration_entspricht_dem_modell(db_url):
    engine = create_engine(db_url)
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), core_api.Base.metadata)
    engine.dispose()
    assert [d for d in diff if "bh_" in repr(d)] == [], diff


def test_alle_tabellen_mit_rls(db_url):
    rows = sql(
        db_url,
        "SELECT relname, relrowsecurity AND relforcerowsecurity FROM pg_class "
        "WHERE relname LIKE 'bh\\_%' AND relkind = 'r'",
    )
    assert sorted(rows) == [(t, True) for t in TABLES]


def test_formular_2026_zeilen_und_summen():
    f = FORM_2026
    assert all(c.line is None or c.line in f.lines for c in f.codes.values())
    assert len(f.lines[76].total) == 46 and f.lines[76].total[73] == -1
    assert 13 not in f.lines[23].total  # nachrichtlich
    flows = [
        Flow("E_UMS_STPFL", Decimal("1000.00"), "manual", None, ""),
        Flow("E_UST", Decimal("190.00"), "manual", None, ""),
        Flow("A_WAREN", Decimal("300.00"), "manual", None, ""),
        Flow("A_BEWIRT", Decimal("100.01"), "manual", None, ""),  # 70 % abziehbar
        Flow("A_GESCH_NABZ", Decimal("50.00"), "manual", None, ""),
        Flow("A_KFZ_WEGE", Decimal("20.00"), "manual", None, ""),  # abzüglich
        Flow("G_88", Decimal("10.00"), "manual", None, ""),  # Zeile 89 (IAB), abzüglich
        Flow("P_ENTNAHME", Decimal("500.00"), "manual", None, ""),
        Flow("N_AV_KAUF", Decimal("999.00"), "manual", None, ""),  # nicht im Vordruck
    ]
    lines = {ln.number: ln for ln in build_lines(f, flows)}
    assert (lines[64].abz, lines[64].nabz) == (Decimal("70.01"), Decimal("30.00"))
    assert (lines[63].abz, lines[63].nabz) == (Decimal("0.00"), Decimal("50.00"))
    assert lines[23].abz == Decimal("1190.00")
    assert lines[76].abz == Decimal("350.01")  # 300 + 70,01 − 20
    assert lines[91].abz == Decimal("829.99")  # 1190 − 350,01 − 10
    assert lines[98].abz == Decimal("829.99")
    assert lines[107].abz == Decimal("500.00")


# ---------- Auswertung ----------


def test_einnahmen_und_ausgaben_aus_zahlungen(api, company):
    inv = sale(api)  # 100 € + 19 €
    # 2 × 10 € Ware (3400), 5 € Fachbuch zu 7 % (4940): 20 + 3,80 + 5 + 0,35 = 29,15 €
    purchase(api, [line("T-Shirt", "10.00", "3400", qty=2), line("Buch", "5.00", "4940", rate=7)])
    purchase(api, [line("Offen", "50.00", "3400")], pay=False)  # nicht bezahlt: fehlt

    rep = report(api)
    assert values(rep) == {
        15: "100.00",
        17: "19.00",
        23: "119.00",
        29: "20.00",
        52: "5.00",
        58: "4.15",
        76: "29.15",
        77: "119.00",
        78: "29.15",
        91: "89.85",
        93: "89.85",
        96: "89.85",
        98: "89.85",
    }
    assert rep["profit"] == "89.85" and rep["full_year"] and not rep["small_business"]
    assert not rep["preliminary"]
    assert check(rep, "C12")["items"] == ["Modul Bank ist nicht aktiv: seine Zahlungen fehlen"]
    assert rep["closing"] is None

    # Drill-down bis zur Zahlung
    [flow] = api.get(f"{EUR}/flows", params={"year": YEAR, "line": 15}).json()
    assert (flow["ref"], flow["amount"], flow["source"]) == (inv["number"], "100.00", "rechnungen")
    assert (flow["link"], flow["account"], flow["text"]) == (
        f"/rechnungen/{inv['id']}",
        "8400",
        "Brandt Logistik GmbH",
    )
    vat = api.get(f"{EUR}/flows", params={"year": YEAR, "line": 58}).json()
    assert sorted(f["amount"] for f in vat) == ["0.35", "3.80"]
    assert {f["code_label"] for f in vat} == {"Gezahlte Vorsteuer"}

    # Teilzeitraum ohne diesen Tag: leer
    if TODAY.month > 1:
        rep = report(api, date_from=f"{YEAR}-01-01", date_to=f"{YEAR}-{TODAY.month - 1:02}-01")
        assert values(rep) == {}
    r = api.get(f"{EUR}/report", params={"year": YEAR, "date_from": f"{YEAR - 1}-12-01"})
    assert r.status_code == 422
    assert r.json()["detail"][0]["msg"] == f"Datum muss im Jahr {YEAR} liegen"


def test_teilzahlung_und_erstattung_anteilig(api, company):
    sale(api, "238.00", paid="119.00")  # halbe Zahlung: 100 + 19
    rep = report(api)
    assert (values(rep)[15], values(rep)[17]) == ("100.00", "19.00")


def test_kleinunternehmer(api):
    assert api.put("/api/company", json=COMPANY | {"small_business": True}).status_code == 200
    r = api.put(SETTINGS, json={"values": {"small_business_years": str(YEAR)}})
    assert r.status_code == 200, r.text
    sale(api, "100.00")  # ohne Umsatzsteuer
    purchase(api, [line("T-Shirt", "10.00", "3400")])  # 11,90 € brutto, keine Vorsteuer
    rep = report(api)
    assert rep["small_business"]
    assert values(rep) == {
        12: "100.00",
        23: "100.00",
        29: "11.90",
        76: "11.90",
        77: "100.00",
        78: "11.90",
        91: "88.10",
        93: "88.10",
        96: "88.10",
        98: "88.10",
    }
    assert check(rep, "C9")["ok"]

    # Einstellung passt nicht zur Rechnung: Hinweis, Einnahme zählt nach der Rechnung
    r = api.put(SETTINGS, json={"values": {"small_business_years": ""}})
    assert r.status_code == 200
    rep = report(api)
    assert values(rep)[12] == "100.00" and values(rep)[29] == "10.00"
    items = check(rep, "C9")["items"]
    assert items[0].startswith("1 Zahlung(en) zu Rechnungen, deren Kleinunternehmer-Kennzeichen")
    if YEAR == date.today().year:
        assert "Firmendaten: Kleinunternehmer" in items[1]

    r = api.put(SETTINGS, json={"values": {"small_business_years": "26"}})
    assert r.status_code == 422


def test_altbelege_als_kleinunternehmer(api):
    assert api.put("/api/company", json=COMPANY | {"small_business": True}).status_code == 200

    def years(value: str) -> dict:
        r = api.put(SETTINGS, json={"values": {"small_business_years": value}})
        assert r.status_code == 200, r.text
        return report(api)

    def legacy(day: str, rate: int) -> None:
        params = {"party_id": p["id"], "day": day, "rate": rate}
        r = api.post("/api/pruef/legacy", params=params)
        assert r.status_code == 200, r.text

    p = party(api, CUSTOMER)
    legacy(f"{YEAR}-01-01", 0)
    legacy(f"{YEAR - 1}-12-31", 0)  # im Vorjahr geschrieben, jetzt bezahlt

    rep = years(f"{YEAR - 1}, {YEAR}")
    assert values(rep)[12] == "200.00" and 15 not in values(rep) and check(rep, "C9")["ok"]
    # es zählt das Jahr der Rechnung
    rep = years(str(YEAR))
    assert (values(rep)[12], values(rep)[15]) == ("100.00", "100.00")
    assert not check(rep, "C9")["ok"]
    assert 12 not in values(years(""))

    # ausgewiesene Steuer bleibt geschuldet
    legacy(f"{YEAR}-01-01", 19)
    rep = years(f"{YEAR - 1}, {YEAR}")
    assert (values(rep)[12], values(rep)[15], values(rep)[17]) == ("200.00", "84.03", "15.97")


def test_bankbuchungen_und_pruefungen(api, company, fake_bank):
    fake_bank.bookings = [
        ("-119.00", "4360", "19"),  # Versicherung: 100 € + 19 € Vorsteuer
        ("-500.00", "1800", None),  # Privatentnahme
        ("250.00", "1890", None),  # Einlage
        ("-23.80", "4650", "19"),  # Bewirtung: 20 € netto, 70 % abziehbar
        ("-1200.00", "0420", "19"),  # Büroeinrichtung: nicht gewinnwirksam, C7
        ("-10.00", None, None),  # ohne Konto: nicht zugeordnet
    ]
    fake_bank.unsettled = 2
    rep = report(api)
    v = values(rep)
    assert (v[50], v[64], v[58], v[107], v[108]) == (
        "100.00",
        "14.00/6.00",
        "214.40",  # 19 + 3,80 + 191,60 (Vorsteuer auch beim Anlagenkauf)
        "500.00",
        "250.00",
    )
    assert rep["preliminary"]
    c2 = check(rep, "C2")
    assert not c2["ok"] and "Ausgaben 10,00 €" in c2["title"]
    assert c2["items"][0].endswith("Hausbank: 10,00 € – Position ohne Konto")
    assert check(rep, "C4")["items"] == [
        "2 Buchung(en) im Zeitraum noch offen oder ohne Konto erledigt (Bank)"
    ]
    assert check(rep, "C7")["items"] == [
        f"Bankbuchungen über 1.008,40 € auf Anlagekonten, aber kein Zugang ohne Rechnung im "
        f"Anlagenverzeichnis {YEAR}"
    ]
    assert check(rep, "C1")["ok"]
    out = api.get(f"{EUR}/flows", params={"year": YEAR, "code": "NZ_OUT"}).json()
    assert [(f["amount"], f["code_label"]) for f in out] == [
        ("10.00", "Nicht zugeordnete Ausgaben")
    ]


def test_gwg_ueber_der_grenze(api, company):
    inv = purchase(api, [line("Plotter", "950.00", "4855")])
    c6 = check(report(api), "C6")
    assert not c6["ok"]
    assert c6["items"] == [
        f"{inv['number']}: „Plotter“ 950,00 € netto je Stück über 800,00 € "
        "(GWG-Grenze, ggf. AfA statt Sofortabzug)"
    ]


# ---------- Jahreswerte, Abschluss, Ausgabe ----------


def test_jahreswerte_von_hand(api, company):
    codes = api.get(f"{EUR}/codes", params={"year": YEAR}).json()
    afa = next(c for c in codes if c["code"] == "A_AFA_BEW")
    assert (afa["line"], afa["manual_only"]) == (34, True)

    r = api.post(f"{EUR}/manual", json={"year": YEAR, "code": "N_AV_KAUF", "amount": "1"})
    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"] == ["body", "code"]
    r = api.post(
        f"{EUR}/manual",
        json={"year": YEAR, "code": "A_AFA_BEW", "amount": "333.33", "note": "Plotter 1/3"},
    )
    assert r.status_code == 201, r.text
    value = r.json()
    assert (value["line"], value["code_label"]) == (34, "AfA auf bewegliche Wirtschaftsgüter")
    assert values(report(api))[34] == "333.33"
    # Teilzeitraum: Jahreswerte zählen nicht
    rep = report(api, date_to=f"{YEAR}-06-30")
    assert 34 not in values(rep) and not check(rep, "C7")["ok"]

    r = api.patch(f"{EUR}/manual/{value['id']}", json={"amount": "400.00"})
    assert r.status_code == 200 and r.json()["amount"] == "400.00"
    assert [m["amount"] for m in api.get(f"{EUR}/manual", params={"year": YEAR}).json()] == [
        "400.00"
    ]
    assert api.delete(f"{EUR}/manual/{value['id']}").status_code == 204
    assert 34 not in values(report(api))


def test_csv_und_pdf(api, company):
    inv = sale(api)
    r = api.get(f"{EUR}/report.csv", params={"year": YEAR})
    assert r.status_code == 200 and r.headers["content-type"] == "application/octet-stream"
    text_ = r.content.decode("utf-8-sig")
    assert "15;Umsatzsteuerpflichtige Betriebseinnahmen;100,00;0,00;" in text_
    r = api.get(f"{EUR}/report.csv", params={"year": YEAR, "kind": "flows"})
    rows = r.content.decode("utf-8-sig").splitlines()
    assert rows[0].startswith("Datum;Zeile;Code;")
    assert ";15;E_UMS_STPFL;" in rows[1] and inv["number"] in rows[1]

    r = api.get(f"{EUR}/report.pdf", params={"year": YEAR})
    assert r.status_code == 200, r.text
    assert r.content.startswith(b"%PDF")
    assert r.headers["x-content-type-options"] == "nosniff"


def test_abschluss_und_abweichung(api, company, fake_bank):
    sale(api)
    fake_bank.bookings = [("-10.00", None, None)]  # nicht zugeordnet: vorläufig
    r = api.post(f"{EUR}/closings", json={"year": YEAR})
    assert r.status_code == 409 and "vorläufig" in r.json()["detail"]
    r = api.post(
        f"{EUR}/closings",
        json={"year": YEAR, "note": "an das Finanzamt", "confirm_preliminary": True},
    )
    assert r.status_code == 201, r.text
    closing = r.json()
    assert (closing["profit"], closing["preliminary"]) == ("119.00", True)
    pdf = api.get(f"{EUR}/closings/{closing['id']}/pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert "abgeschlossen" in pdf.headers["content-disposition"]

    rep = report(api)
    assert rep["closing"]["id"] == closing["id"] and rep["deviations"] == []
    # später eine weitere Zahlung im abgeschlossenen Jahr
    fake_bank.bookings = []
    rep = report(api)
    assert rep["deviations"] == []  # der nicht zugeordnete Betrag stand in keiner Zeile
    api.post(f"{EUR}/manual", json={"year": YEAR, "code": "A_AFA_BEW", "amount": "50"})
    rep = report(api)
    assert "Zeile 34: abgeschlossen 0,00 €, heute 50,00 €" in rep["deviations"]
    assert [c["id"] for c in api.get(f"{EUR}/closings", params={"year": YEAR}).json()] == [
        closing["id"]
    ]
    assert YEAR in api.get(f"{EUR}/years").json()["years"]


def test_rechte(db_url, tenant_id, api):
    user = add_user(db_url, tenant_id, "stb@example.com", name="Steuerberatung")
    assign_role(db_url, tenant_id, user, "accounting")
    candidates = [
        ("buchhaltung", lambda: BuchhaltungModul),
    ]
    with TestClient(make_app(db_url, candidates), headers=CSRF) as c:
        login(c, "stb@example.com")
        r = c.get(f"{EUR}/report", params={"year": YEAR})
        assert r.status_code == 200, r.text
        r = c.post(f"{EUR}/manual", json={"year": YEAR, "code": "A_AFA_BEW", "amount": "1"})
        assert r.status_code == 403
    from auvo_erp.auth.mfa import mfa_required

    assert mfa_required(frozenset({"buchhaltung.eur.manage"}))
    assert not mfa_required(frozenset({"buchhaltung.eur.read"}))


def test_erloeskonten_ohne_umsatzsteuer(api, company):
    """Rechnungen ohne Umsatzsteuer (seit 0.96): Konto je Steuerfall, keine Umsatzsteuer."""
    ok = api.put("/api/company", json=COMPANY | {"small_business": False, "vat_id": "DE123456789"})
    assert ok.status_code == 200, ok.text
    address = CUSTOMER["addresses"][0] | {"country": "AT"}
    p = party(api, CUSTOMER | {"vat_id": "ATU12345678", "addresses": [address]})
    lines = [
        {"kind": "free", "name": "Ware", "unit_price_gross": "119.00"},
        {"kind": "free", "name": "Montage", "unit_price_gross": "59.50", "is_service": True},
    ]
    data = {"party_id": p["id"], "tax_case": "eu", "lines": lines}
    r = api.post("/api/rechnungen/invoices", json=data)
    assert r.status_code == 201, r.text
    url = f"/api/rechnungen/invoices/{r.json()['id']}"
    r = api.post(f"{url}/finalize")
    assert r.status_code == 200, r.text
    r = api.post(f"{url}/payments", json={"paid_on": str(TODAY), "amount": "75.00"})
    assert r.status_code in (200, 201), r.text
    found = values(report(api))
    assert found[16] == "75.00" and 17 not in found, found
    flows = api.get(f"{EUR}/flows", params={"year": YEAR, "line": 16}).json()
    assert {(f["account"], f["amount"]) for f in flows} == {("8125", "50.00"), ("8336", "25.00")}
