"""EÜR 0.2: Widget „Gewinn im laufenden Jahr“."""

from datetime import date

from test_eur import EUR, TODAY, YEAR, line, purchase, report, sale

URL = f"{EUR}/dashboard"


def test_gewinn_bis_heute_vorjahr_und_monate(api, company, fake_bank):
    sale(api)  # 100 € + 19 € Einnahme
    purchase(api, [line("T-Shirt", "10.00", "3400", qty=2)])  # 20 € + 3,80 € Ausgabe
    r = api.get(URL)
    assert r.status_code == 200, r.text
    d = r.json()
    # wie die EÜR-Seite mit demselben Zeitraum
    rep = report(api, date_from=f"{YEAR}-01-01", date_to=str(TODAY))
    assert (d["profit"], d["income"], d["expenses"]) == (rep["profit"], "119.00", "23.80")
    assert d["profit"] == "95.20"
    assert (d["date_from"], d["date_to"]) == (f"{YEAR}-01-01", str(TODAY))
    assert (d["preliminary"], d["open_checks"]) == (False, 0)
    # im Vorjahr keine Zahlungen
    assert d["previous_profit"] is None
    # ein Monat je Monat bis heute, Gewinn im laufenden
    assert len(d["months"]) == TODAY.month
    assert d["months"][-1] == {"month": str(TODAY.replace(day=1)), "profit": "95.20"}
    assert all(m["profit"] == "0.00" for m in d["months"][:-1])

    # Versicherung 119 € (100 € + 19 € Vorsteuer): Verlust im Monat; Buchung ohne Konto und
    # offene Buchungen machen die Auswertung vorläufig
    fake_bank.bookings = [("-119.00", "4360", "19"), ("-10.00", None, None)]
    fake_bank.unsettled = 1
    d = api.get(URL).json()
    assert d["preliminary"] and d["open_checks"] >= 1
    assert d["months"][-1]["profit"] == d["profit"] == "-23.80"

    # Stichtag im nächsten Jahr: dieses Jahr ist der Vorjahreszeitraum (die nachgebildete Bank
    # liefert ihre Buchungen für jeden Zeitraum, deshalb vorher leeren)
    fake_bank.bookings, fake_bank.unsettled = [], 0
    d = api.get(URL, params={"on": f"{YEAR + 1}-{TODAY:%m-%d}"}).json()
    assert (d["year"], d["profit"], d["previous_profit"]) == (YEAR + 1, "0.00", "95.20")


def test_vorjahr_am_29_februar(api, company):
    r = api.get(URL, params={"on": "2028-02-29"})
    assert r.status_code == 200, r.text
    assert [m["month"] for m in r.json()["months"]] == [str(date(2028, 1, 1)), "2028-02-01"]
