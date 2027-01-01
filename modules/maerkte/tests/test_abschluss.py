"""Abschluss: Kassenabgleich, Gebühren, Lager, Anzahlungen, EÜR."""

import io

import pypdf
import pytest
from test_maerkte import M, connect, detail, item, market, ok, product, purchase

DAY = "2026-10-02"


@pytest.fixture
def m(api, fake) -> dict:
    connect(api, fake)
    return market(api, booth_fee="50.00")


def company(api, small: bool):
    body = {
        "company_name": "Muster",
        "street": "Musterweg 1",
        "postal_code": "12345",
        "city": "Musterstadt",
        "small_business": small,
        "tax_number": "12/345/67890",
    }
    ok(api.put("/api/company", json=body))
    if small:
        settings = ok(api.get("/api/modules/buchhaltung/settings"))["values"]
        settings["small_business_years"] = "2026"
        ok(api.put("/api/modules/buchhaltung/settings", json={"values": settings}))


def fetch(api, m) -> dict:
    return ok(api.post(f"{M}/markets/{m['id']}/fetch"))


def closing(api, m) -> dict:
    return ok(api.get(f"{M}/markets/{m['id']}/closing"))


def fee(sale: dict, cent: int) -> dict:
    return {
        "timestamp": "2026-10-03T08:00:00.000+0000",
        "amount": cent,
        "originatorTransactionType": "PAYMENT_FEE",
        "originatingTransactionUuid": sale["payments"][0]["uuid"],
    }


def eur(api) -> dict:
    return ok(api.get("/api/buchhaltung/eur/report", params={"year": 2026}))


def line_value(report: dict, number: int) -> str:
    return next(x["abz"] for x in report["lines"] if x["number"] == number)


def stock_of(api, item_id: str) -> str:
    return ok(api.get(f"/api/lager/items/{item_id}"))["stock"]


def test_kassenabgleich(api, fake, m):
    fake.purchases = [
        purchase(1, f"{DAY}T10:00:00", [product(2000)]),
        purchase(2, f"{DAY}T11:00:00", [product(1500)], kind="IZETTLE_CARD"),
        purchase(3, f"{DAY}T12:00:00", [product(-500)]),
    ]
    fetch(api, m)
    url = f"{M}/markets/{m['id']}/closings"
    body = {"opening": "100", "paid_in": "10", "paid_out": "50", "counted": "74.50", "note": "Eis"}
    ok(api.put(f"{url}/{DAY}", json=body), 204)
    days = closing(api, m)["days"]
    assert [d["day"] for d in days] == [DAY, "2026-10-03", "2026-10-04"]
    # 100 + 20 - 5 + 10 - 50 = 75
    assert days[0]["cash_sales"] == "15.00"
    assert (days[0]["saved"]["expected"], days[0]["saved"]["difference"]) == ("75.00", "-0.50")
    # später geholter Verkauf: der gespeicherte Abgleich bleibt, die Seite zeigt beide Werte
    fake.purchases.append(purchase(4, f"{DAY}T13:00:00", [product(300)]))
    fetch(api, m)
    day = closing(api, m)["days"][0]
    assert (day["cash_sales"], day["saved"]["cash_sales"]) == ("18.00", "15.00")
    r = api.get(f"{url}/{DAY}/print")
    assert r.status_code == 200, r.text
    text = "\n".join(p.extract_text() for p in pypdf.PdfReader(io.BytesIO(r.content)).pages)
    assert [w for w in ("Kassenbericht 02.10.2026", "75,00", "74,50", "-0,50", "Eis")
            if w not in text] == []  # fmt: skip
    assert api.get(f"{url}/2026-10-03/print").status_code == 404
    assert api.put(f"{url}/2026-09-01", json=body).status_code == 409
    assert api.put(f"{url}/{DAY}", json=body | {"counted": "-1"}).status_code == 422
    r = api.delete(f"{M}/markets/{m['id']}")
    assert r.status_code == 409 and "aufzubewahren" in r.json()["detail"]


def test_gebuehren(api, fake, m):
    card = purchase(1, f"{DAY}T10:00:00", [product(10000)], kind="IZETTLE_CARD")
    back = purchase(2, f"{DAY}T11:00:00", [product(-5000)], kind="IZETTLE_CARD")
    fake.purchases = [card, back, purchase(3, f"{DAY}T12:00:00", [product(1000)])]
    fake.fees = [
        fee(card, -139) | {"amount": 10000, "originatorTransactionType": "PAYMENT"},
        fee(card, -139),
    ]
    assert fetch(api, m) == {"added": 3, "warning": None}
    assert closing(api, m)["result"]["fees_missing"] == 1
    fake.fees.append(fee(back, 70))
    fetch(api, m)
    result = closing(api, m)["result"]
    assert (result["fees"], result["fees_missing"]) == ("0.69", 0)
    # 50 + 10 Umsatz (19 %), 0,69 Gebühr, 50 Stand; ohne Firma mit Kleinunternehmer netto
    assert result["revenue"] in ("60.00", "50.42")
    # ohne das Recht kommen die Verkäufe trotzdem
    fake.denied = {"finance.izettle.com"}
    assert "READ:FINANCE" in fetch(api, m)["warning"]


def test_lager_abbuchen(api, fake, m):
    cup = item(api, "T-1", "10.00", purchase_price_net="4.00")
    ok(api.post("/api/lager/corrections", json={"item_id": cup, "quantity": 20}), 201)
    company(api, True)
    fake.purchases = [
        purchase(1, f"{DAY}T10:00:00", [product(1000, "3", sku="T-1")]),
        purchase(2, "2026-10-03T10:00:00", [product(1000, "2", sku="T-1"), product(500)]),
    ]
    fetch(api, m)
    url = f"{M}/markets/{m['id']}/stock"
    assert closing(api, m)["stock"] == {"active": True, "pending": 2, "booked": 0}
    ok(api.post(url), 204)
    assert closing(api, m)["stock"] == {"active": True, "pending": 0, "booked": 2}
    assert float(stock_of(api, cup)) == 15
    assert api.post(url).status_code == 409  # nichts doppelt
    # Erstattung danach: nur sie wird noch gebucht
    fake.purchases.append(purchase(3, "2026-10-04T10:00:00", [product(1000, "-1", sku="T-1")]))
    fetch(api, m)
    ok(api.post(url), 204)
    assert float(stock_of(api, cup)) == 16
    line = next(x for s in detail(api, m)["sales"] for x in s["lines"] if x["item_id"] == cup)
    body = {"assignment": "none", "item_id": None}
    assert api.put(f"{M}/lines/{line['id']}/assignment", json=body).status_code == 409
    assert api.delete(f"{M}/markets/{m['id']}").status_code == 409
    # 4 Stück zu 4,00 netto = 4,76 brutto; Umsatz 40 + 5
    result = closing(api, m)["result"]
    assert (result["revenue"], result["goods"]) == ("45.00", "19.04")
    assert (result["profit"], result["without_item"]) == ("-24.04", 1)
    ok(api.delete(url), 204)
    assert float(stock_of(api, cup)) == 20
    ok(api.put(f"{M}/lines/{line['id']}/assignment", json=body))
    ok(api.delete(f"{M}/markets/{m['id']}"), 204)


@pytest.mark.parametrize("small", [True, False])
def test_euer(api, fake, m, small):
    company(api, small)
    card = purchase(1, f"{DAY}T10:00:00", [product(11900, vatPercentage=19.0)], kind="IZETTLE_CARD")
    fake.purchases = [card, purchase(2, f"{DAY}T11:00:00", [product(2380, vatPercentage=19.0)])]
    fake.fees = [fee(card, -165)]
    fetch(api, m)
    report = eur(api)
    checks = {c["id"]: c for c in report["checks"]}
    assert checks["C1"]["ok"] and checks["C2"]["ok"] and checks["C15"]["ok"], checks
    if small:
        assert line_value(report, 12) == "142.80"
        assert report["profit"] == "141.15"
    else:
        assert float(line_value(report, 15)) == 120
        assert float(line_value(report, 17)) == 22.8
        assert report["profit"] == "141.15"


def test_euer_ohne_steuersatz_und_ohne_abruf(api, fake, m):
    company(api, False)
    checks = {c["id"]: c for c in eur(api)["checks"]}
    assert "nicht geholt" in checks["C15"]["items"][0]
    fake.purchases = [purchase(1, f"{DAY}T10:00:00", [product(11900)])]
    fetch(api, m)
    checks = {c["id"]: c for c in eur(api)["checks"]}
    assert "Steuersatz fehlt" in checks["C2"]["items"][0]


def test_anzahlung(api, fake, m):
    company(api, True)
    # „Nur PDF“: der Prüfdienst für E-Rechnungen läuft nicht überall, z. B. nicht in der CI
    pdf = {"values": {"einvoice_default": "pdf"}}
    ok(api.put("/api/modules/rechnungen/settings", json=pdf))
    address = {"kind": "billing", "street": "Weg 1", "postal_code": "20457", "city": "Hamburg"}
    customer = {"kind": "company", "company_name": "Verein", "addresses": [address]}
    p = ok(api.post("/api/parties", json=customer), 201)
    lines = [{"kind": "free", "name": "Trikots", "quantity": 1, "unit_price_gross": 200}]
    order = ok(api.post("/api/auftraege/orders", json={"party_id": p["id"], "lines": lines}), 201)
    ok(api.post(f"/api/auftraege/orders/{order['id']}/confirm"))
    from_order = f"/api/rechnungen/invoices/from-order/{order['id']}"
    inv = ok(api.post(from_order, json={"kind": "advance", "advance_percent": 25}), 201)
    inv = ok(api.post(f"/api/rechnungen/invoices/{inv['id']}/finalize"))
    fake.purchases = [
        purchase(1, f"{DAY}T10:00:00", [product(5000, name="Anzahlung", comment="B7")]),
        purchase(2, f"{DAY}T11:00:00", [product(6000, name="Anzahlung")]),
        purchase(3, f"{DAY}T12:00:00", [product(1000)]),
    ]
    fetch(api, m)
    assert line_value(eur(api), 12) == "120.00"
    [hit] = ok(api.get(f"{M}/invoices", params={"q": "verein"}))
    assert (hit["id"], hit["open_amount"], hit["kind"]) == (inv["id"], "50.00", "advance")
    assert ok(api.get(f"{M}/invoices", params={"q": "gibtsnicht"})) == []
    by = {s["number"]: s["lines"][0] for s in detail(api, m)["sales"]}
    body = {"assignment": "deposit", "item_id": None, "invoice_id": inv["id"]}

    def assign(number, code=200, **values):
        return ok(api.put(f"{M}/lines/{by[number]['id']}/assignment", json=body | values), code)

    assert "nur noch" in assign(2, 409)["detail"]
    assign(1, 422, same=True)
    assign(1)
    paid = ok(api.get(f"/api/rechnungen/invoices/{inv['id']}"))
    assert paid["status"] == "paid"
    assert (paid["payments"][0]["method"], paid["payments"][0]["paid_on"]) == ("cash", DAY)
    # zählt genau einmal: über die Rechnung statt über den Markt
    assert line_value(eur(api), 12) == "120.00"
    result = closing(api, m)["result"]
    assert (result["revenue"], result["deposits"]) == ("70.00", "50.00")
    assert api.delete(f"{M}/markets/{m['id']}").status_code == 409
    # Zahlung in der Rechnung entfernt: der Betrag zählt wieder am Markt
    payment = paid["payments"][0]["id"]
    ok(api.delete(f"/api/rechnungen/invoices/{inv['id']}/payments/{payment}"))
    assert line_value(eur(api), 12) == "120.00"
    assert closing(api, m)["result"]["revenue"] == "120.00"
    line = {s["number"]: s["lines"][0] for s in detail(api, m)["sales"]}[1]
    assert (line["assignment"], line["invoice_number"]) == ("deposit", None)
    # neu zuordnen und wieder lösen
    assign(1)
    ok(api.put(f"{M}/lines/{by[1]['id']}/assignment", json={"assignment": "open"}))
    assert ok(api.get(f"/api/rechnungen/invoices/{inv['id']}"))["status"] == "open"
    ok(api.delete(f"{M}/markets/{m['id']}"), 204)
