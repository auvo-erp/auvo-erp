"""Buchhaltung 0.64: Anlagenverzeichnis, Abschreibung, Anlage AVEÜR und Ausfüllhilfe.
Alle Daten erfunden."""

from datetime import date
from decimal import Decimal as D

import pytest
from conftest import COMPANY
from test_eur import EUR, SETTINGS, TODAY, YEAR, check, line, purchase, report, values

from auvo_erp_buchhaltung.anlagen.calc import Asset, last_year, problems, schedule, year_value
from auvo_erp_buchhaltung.eur.forms import FORM_2026

URL = "/api/buchhaltung/anlagen"


def asset(cost="1200", on=date(2026, 1, 1), method="linear", life=3, **more) -> Asset:
    return Asset(more.pop("group", "andere"), on, D(cost), method, life, **more)


def afa(a: Asset, until: int = 2045) -> list[str]:
    return [str(v.afa) for v in schedule(a, min(until, last_year(a)))]


# ---------- Rechnung ----------


def test_linear_ab_dem_monat_der_anschaffung():
    assert afa(asset("1000")) == ["333.33", "333.33", "333.34"]
    # Dezember: ein Zwölftel, der Rest im letzten Jahr (11 Monate)
    a = asset("3600", date(2026, 12, 20), life=3)
    assert afa(a) == ["100.00", "1200.00", "1200.00", "1100.00"]
    assert last_year(a) == 2029
    [first, *_, end] = schedule(a, 2040)
    assert (first.start, first.added, first.end) == (D("0.00"), D("3600"), D("3500.00"))
    assert (end.year, end.afa, end.end) == (2040, D("0.00"), D("0.00"))


@pytest.mark.parametrize("cost", ["0.01", "999.99", "4321.09", "3456.70", "123456.78"])
@pytest.mark.parametrize("method", ["linear", "degressive"])
def test_summe_ergibt_immer_die_kosten(cost, method):
    for month in range(1, 13):
        for life in (1, 2, 3, 6, 7, 8, 13):
            a = asset(cost, date(2026, month, 15), method, life)
            rows = schedule(a, last_year(a))
            assert sum(v.afa for v in rows) == D(cost), (month, life)
            assert rows[-1].end == 0 and all(v.afa >= 0 for v in rows)
            for prev, now in zip(rows, rows[1:], strict=False):
                assert prev.end == now.start


def test_degressiv_mit_wechsel_zur_linearen():
    # 10 Jahre: 30 % vom Buchwert, bis die lineare AfA auf die Restdauer mehr ergibt
    a = asset("10000", life=10, method="degressive")
    assert afa(a) == [
        "3000.00", "2100.00", "1470.00", "1029.00", "720.30", "504.21", "352.95",
        "274.51", "274.51", "274.52",
    ]  # fmt: skip
    assert not problems(a)
    assert problems(asset(on=date(2025, 6, 30), method="degressive"))[0][0] == "method"
    assert not problems(asset(on=date(2025, 7, 1), method="degressive"))
    assert problems(asset(on=date(2028, 1, 1), method="degressive"))
    assert problems(asset(method="degressive", group="immateriell"))


def test_sonderabschreibung():
    a = asset("10000", life=10, special={2026: D("4000")})
    # fünf Jahre linear vom Kaufpreis, danach der Restwert auf fünf Jahre
    assert afa(a) == ["1000.00"] * 5 + ["200.00"] * 5
    assert not problems(a)
    for special in ({2026: D("4000.01")}, {2031: D("1")}, {2025: D("1")}):
        assert problems(asset("10000", life=10, special=special))[0][0] == "special", special
    old = asset("10000", date(2023, 5, 1), life=10, special={2023: D("2000.01")})
    assert "höchstens 2000,00 €" in problems(old)[0][1]  # vor 2024: 20 %
    short = asset("1000", life=1, special={2026: D("400")})
    assert problems(short) == [("special", "Mehr als der Buchwert, der noch übrig ist")]


def test_abgang_mit_restbuchwert():
    a = asset("3600", date(2025, 1, 1), life=3, disposed_on=date(2026, 3, 10))
    [_, v] = schedule(a, 2030)
    assert (v.start, v.afa, v.disposed, v.end) == (D("2400.00"), D("300.00"), D("2100.00"), D("0"))
    assert year_value(a, 2027) is None and year_value(a, 2024) is None


def test_uebernahme_mit_buchwert():
    # 2018 gekauft, Kosten früher schon ganz abgesetzt: 2026 bleibt nichts
    old = asset("4321.09", date(2018, 6, 1), life=9, opening_year=2026, opening_value=D("0"))
    assert not problems(old) and afa(old) == ["0.00", "0.00"]
    assert year_value(old, 2025) is None
    # ohne Übernahme rechnet AuVo ab dem Kauf; nach der Nutzungsdauer ist der Wert 0
    assert year_value(asset("4321.09", date(2018, 6, 1), life=6), 2026).start == 0
    # Buchwert verteilt sich auf die Restdauer (17 Monate ab 1.1.2026)
    a = asset("9600", date(2018, 6, 1), life=9, opening_year=2026, opening_value=D("1700"))
    assert afa(a) == ["1200.00", "500.00"]
    late = asset("9600", date(2015, 6, 1), life=8, opening_year=2026, opening_value=D("1"))
    assert "schon abgelaufen" in problems(late)[0][1]
    assert problems(asset(opening_year=2027))[0][0] == "opening_value"
    assert problems(asset(opening_year=2026, opening_value=D("1")))[0][0] == "opening_year"


def test_computer_im_ersten_jahr():
    a = asset("1500", date(2026, 12, 24), "full", None, group="buero")
    assert not problems(a) and afa(a) == ["1500.00"]
    assert year_value(a, 2027).end == 0
    assert problems(asset(on=date(2020, 5, 1), method="full"))


def test_zeilen_des_vordrucks_2026():
    f = FORM_2026
    assert f.asset_lines["immateriell"] == dict(
        cost=34, start=35, added=36, afa=37, disposed=38, end=39
    )
    assert (f.asset_lines["kfz"]["special"], f.asset_lines["kfz"]["end"]) == (43, 46)
    assert (f.asset_lines["buero"]["special"], f.asset_lines["buero"]["afa"]) == (51, 52)
    assert (f.asset_lines["andere"]["special"], f.asset_lines["andere"]["afa"]) == (58, 59)
    assert f.asset_totals == {"special": 62, "afa": 63}


# ---------- API und EÜR ----------


def body(**more) -> dict:
    return {
        "name": "Drucker",
        "group": "andere",
        "acquired_on": f"{YEAR}-01-10",
        "cost": "1200.00",
        "method": "linear",
        "life_years": 3,
    } | more


def create(api, **more) -> dict:
    r = api.post(URL, params={"year": YEAR}, json=body(**more))
    assert r.status_code == 201, r.text
    return r.json()


def register(api, year=YEAR) -> dict:
    r = api.get(URL, params={"year": year})
    assert r.status_code == 200, r.text
    return r.json()


def test_afa_steht_in_der_euer(api, company):
    a = create(api, supplier="Technik GmbH", serial_number="=1+1")
    assert (a["value"]["afa"], len(a["schedule"])) == ("400.00", 3)
    create(api, name="Lizenz", group="immateriell", cost="300.00")
    create(
        api,
        name="Alte Presse",
        acquired_on=f"{YEAR - 1}-01-01",
        disposed_on=f"{YEAR}-06-30",
        disposal="sold",
        special={str(YEAR - 1): "100.00"},
    )
    rep = report(api)
    v = values(rep)
    # 400 + 200 (halbes Jahr); Restwert 1200 − 400 − 100 − 200
    assert (v[33], v[34], v[39], v[98]) == ("100.00", "600.00", "500.00", "-1200.00")
    flows = api.get(f"{EUR}/flows", params={"year": YEAR, "line": 34}).json()
    assert {f["ref"] for f in flows} == {"Drucker", "Alte Presse"}
    assert flows[0]["source_label"] == "Anlagenverzeichnis"
    # Zwischenstand ohne Abschreibung, wie bei Jahreswerten
    assert 34 not in values(report(api, date_to=f"{YEAR}-06-30"))

    lines = {ln["number"]: ln["value"] for ln in register(api)["lines"]}
    assert [lines[n] for n in (55, 56, 57, 58, 59, 60, 61)] == [
        "1200.00", "700.00", "1200.00", "0.00", "600.00", "500.00", "800.00",
    ]  # fmt: skip
    assert (lines[37], lines[62], lines[63]) == ("100.00", "0.00", "600.00")
    # Buchwerte gehen ins nächste Jahr über
    after = {ln["number"]: ln["value"] for ln in register(api, YEAR + 1)["lines"]}
    assert after[56] == lines[61] and after[55] == "1200.00"

    text = api.get(f"{URL}/register.csv", params={"year": YEAR}).content.decode("utf-8-sig")
    assert "Drucker;Bewegliche Wirtschaftsgüter: Andere;" in text
    assert ";'=1+1;" in text
    assert api.get(f"{EUR}/report.pdf", params={"year": YEAR}).content.startswith(b"%PDF")


def test_aendern_loeschen_und_pruefen(api, company):
    a = create(api)
    path = f"{URL}/{a['id']}"
    r = api.put(path, params={"year": YEAR}, json=body(cost="2400.00", method="full"))
    assert r.status_code == 200 and r.json()["value"]["afa"] == "2400.00"
    assert r.json()["life_years"] is None
    for bad, name in (
        ({"life_years": None}, "life_years"),
        ({"cost": "0"}, "cost"),
        ({"group": "haus"}, "group"),
        ({"disposed_on": f"{YEAR - 1}-01-01"}, "disposed_on"),
        ({"special": {str(YEAR): "9999"}}, "special"),
    ):
        r = api.put(path, params={"year": YEAR}, json=body(**bad))
        assert r.status_code == 422, bad
        assert name in r.json()["detail"][0]["loc"], bad
    assert register(api)["assets"][0]["cost"] == "2400.00"
    assert api.delete(path).status_code == 204
    assert register(api)["assets"] == [] and register(api)["lines"] == []
    log = api.get("/api/audit?limit=20").text
    assert "Anlagegut" in log


def test_kauf_aus_eingangsrechnung(api, company):
    inv = purchase(api, [line("Schneidemaschine", "2000.00", "0210"), line("Folie", "10", "3400")])
    [c] = api.get(f"{URL}/candidates").json()
    assert (c["name"], c["cost"], c["group"], c["acquired_on"]) == (
        "Schneidemaschine", "2000.00", "andere", str(TODAY),
    )  # fmt: skip
    c7 = check(report(api), "C7")
    assert not c7["ok"] and c7["items"][0].startswith(inv["number"])
    assert "2.000,00 € fehlt im Anlagenverzeichnis" in c7["items"][0]

    create(api, name=c["name"], cost=c["cost"], acquired_on=c["acquired_on"], invoice_id=inv["id"])
    assert api.get(f"{URL}/candidates").json() == []
    rep = report(api)
    assert check(rep, "C7")["ok"] and check(rep, "C13")["ok"]
    # dieselbe AfA noch einmal von Hand: Hinweis
    api.post(f"{EUR}/manual", json={"year": YEAR, "code": "A_AFA_BEW", "amount": "1"})
    assert not check(report(api), "C13")["ok"]


def test_kleinunternehmer_brutto(api):
    api.put("/api/company", json=COMPANY | {"small_business": True})
    api.put(SETTINGS, json={"values": {"small_business_years": str(YEAR)}})
    purchase(api, [line("Presse", "1000.00", "0200")])
    assert api.get(f"{URL}/candidates").json()[0]["cost"] == "1190.00"


def test_ausfuellhilfe(api, company):
    api.put("/api/company", json=COMPANY | {"tax_number": "12 345 67890"})
    create(api)
    api.post(f"{EUR}/manual", json={"year": YEAR, "code": "A_HOMEOFFICE", "amount": "1234.50"})
    r = api.get(f"{EUR}/ausfuellhilfe", params={"year": YEAR})
    assert r.status_code == 200, r.text
    out = r.json()
    assert [(s["form"], s["title"]) for s in out["sections"]][:2] == [
        ("EÜR", "Allgemeine Angaben"),
        ("EÜR", "1. Betriebseinnahmen"),
    ]
    euer = {x["number"]: x for s in out["sections"] if s["form"] == "EÜR" for x in s["lines"]}
    av = {x["number"]: x for s in out["sections"] if s["form"] == "AVEÜR" for x in s["lines"]}
    assert euer[3]["value"] == "12 345 67890"
    assert euer[67]["value"] == "1234,50" and not euer[67]["computed"]
    assert euer[98]["value"] == "-1634,50" and euer[98]["computed"]
    assert euer[107]["value"] == "0,00" and "Entnahmen" in euer[107]["hint"]
    assert 29 not in euer  # leere Zeilen bleiben laut Anleitung leer
    assert (av[57]["value"], av[59]["value"], av[63]["computed"]) == ("1200,00", "400,00", True)
    assert 55 not in av
