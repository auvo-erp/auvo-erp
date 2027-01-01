"""Eingangsrechnung zur Bestellung: Zuordnen, Abgleich, Material am Auftrag."""

from datetime import date

from conftest import deliver, item, num, ok, order, place, sales_order, supplier

ER = "/api/eingangsrechnungen/invoices"
BE = "/api/bestellungen"


def bill(api, party_id: str | None, lines: list[dict], number: str = "RE-1", **values) -> dict:
    body = {"party_id": party_id, "lines": lines, "supplier_number": number}
    body |= {"invoice_date": str(date.today())} | values
    inv = ok(api.post(ER, json=body), 201)
    file = {"file": ("re.pdf", f"%PDF-1.4 {inv['id']}".encode(), "application/pdf")}
    return ok(api.post(f"{ER}/{inv['id']}/files", files=file), 201)


def book(api, inv: dict) -> dict:
    return ok(api.post(f"{ER}/{inv['id']}/book"))


def link(api, inv: dict, o: dict) -> dict:
    return ok(api.post(f"{BE}/invoices/{inv['id']}/orders", json={"order_id": o["id"]}))


def texts(row: dict) -> list[str]:
    return [h["text"] for h in row["hints"]]


def test_abgleich_mit_hinweisen(api):
    s, folie = supplier(api), item(api)
    lines = [
        {"item_id": folie["id"], "quantity": 10, "price_net": "4.00"},
        {"name": "Karton", "quantity": 5, "price_net": "1.00"},
    ]
    o = place(api, order(api, s, lines))
    inv = bill(
        api,
        s,
        [
            {"name": "Folie w", "item_id": folie["id"], "quantity": 12, "unit_price": "4.50"},
            {"name": "Karton", "quantity": 5, "unit_price": "1.02"},
            {"name": "Versandkosten", "unit_price": "6.90"},
            {"name": "Musterbuch", "unit_price": "15.00"},
        ],
    )
    view = link(api, inv, o)
    a, b = view["rows"]
    assert num(a, "ordered", "received", "charged", "price_net", "invoice_price_net") == (
        10, 0, 12, 4, 4.5,
    )  # fmt: skip
    assert texts(a) == [
        "Preis 4,50 € statt 4,00 €, zusammen 6,00 € mehr",
        "2 mehr berechnet als bestellt",
        "12 berechnet, aber noch nicht geliefert",
    ]
    # 2 % teurer, aber nur 10 Cent: kein Preishinweis
    assert [h["level"] for h in b["hints"]] == ["info"]
    assert [(r["name"], r["extra"]) for r in view["rest"]] == [
        ("Versandkosten", True),
        ("Musterbuch", False),
    ]
    assert view["warnings"] == 2
    # Grenzen sind einstellbar
    values = {"values": {"price_percent": "1", "price_amount": "0"}}
    ok(api.put("/api/modules/bestellungen/settings", json=values))
    view = ok(api.get(f"{BE}/invoices/{inv['id']}"))
    assert "Preis 1,02 € statt 1,00 €" in texts(view["rows"][1])[0]
    # Buchen geht trotzdem, mit Hinweis
    booked = book(api, inv)
    assert booked["status"] == "open"
    assert any("3 Positionen weichen" in w for w in booked["notices"])
    deliver(api, o, {folie["id"]: 10})
    row = ok(api.get(f"{BE}/orders/{o['id']}/invoices"))["rows"][0]
    assert "2 mehr berechnet als geliefert" in texts(row)
    # Storno löst die Zuordnung
    ok(api.post(f"{ER}/{inv['id']}/cancel", json={"reason": "falsch"}))
    assert ok(api.get(f"{BE}/orders/{o['id']}/invoices"))["invoices"] == []


def test_teilrechnungen_und_gutschrift(api):
    s, folie = supplier(api), item(api)
    pos = {"item_id": folie["id"], "quantity": 10, "price_net": "4.00"}
    o1, o2 = (place(api, order(api, s, [pos])) for _ in range(2))
    line = {"name": "Folie", "item_id": folie["id"], "unit_price": "4.00"}
    # eine Rechnung über beide Bestellungen, der Rest der zweiten später
    first = bill(api, s, [line | {"quantity": 15}])
    link(api, first, o1)
    view = link(api, first, o2)
    assert [num(r, "here", "charged") for r in view["rows"]] == [(10, 10), (5, 5)]
    second = bill(api, s, [line | {"quantity": 5}], "RE-2")
    view = link(api, second, o2)
    assert num(view["rows"][0], "here", "charged") == (5, 10)
    credit = bill(api, s, [line | {"quantity": 2}], "GS-1", kind="credit_note")
    link(api, credit, o2)
    data = ok(api.get(f"{BE}/orders/{o2['id']}/invoices"))
    assert len(data["invoices"]) == 3 and num(data["rows"][0], "charged") == (8,)
    view = ok(api.delete(f"{BE}/invoices/{credit['id']}/orders/{o2['id']}"))
    assert view["orders"] == [] and view["rows"] == []


def test_vorschlag_nach_nummer_und_artikel(api):
    s, folie, papier = supplier(api), item(api), item(api, "Papier")
    a = place(api, order(api, s, [{"item_id": folie["id"], "quantity": 1}]))
    b = place(api, order(api, s, [{"name": "Muster", "quantity": 1}]), supplier_reference="SO-4711")
    c = place(api, order(api, s, [{"item_id": papier["id"], "quantity": 1}]))
    order(api, s, [{"item_id": folie["id"], "quantity": 1}])  # Entwurf: nicht dabei
    inv = bill(api, s, [{"name": "F", "item_id": folie["id"], "quantity": 1, "unit_price": "3.00"}])
    xml = b"<?xml version='1.0'?><r><n>so-4711</n><m>SO-47112</m></r>"
    file = {"file": ("re.xml", xml, "application/xml")}
    ok(api.post(f"{ER}/{inv['id']}/files", files=file), 201)
    found = ok(api.get(f"{BE}/invoices/{inv['id']}/choices"))
    assert [(x["id"], x["reason"]) for x in found] == [
        (b["id"], "Nummer SO-4711 steht auf der Rechnung"),
        (a["id"], "Gleiche Artikel, noch ohne Rechnung"),
        (c["id"], None),
    ]
    assert any("ohne Rechnung" in w for w in book(api, inv)["notices"])


def test_zuordnen_geht_nur_beim_selben_lieferanten(api):
    s, other = supplier(api), supplier(api, "Folien Süd GmbH")
    draft = order(api, s, [{"name": "Folie", "quantity": 1}])
    o = place(api, order(api, s, [{"name": "Folie", "quantity": 1}]))
    line = [{"name": "Folie", "unit_price": "3.00"}]
    for party, target, text in (
        (other, o, "anderen Lieferanten"),
        (None, o, "Erst den Lieferanten"),
        (s, draft, "Nur bestellte Ware"),
    ):
        inv = bill(api, party, line, f"RE-{text}")
        r = api.post(f"{BE}/invoices/{inv['id']}/orders", json={"order_id": target["id"]})
        assert r.status_code == 409 and text in r.json()["detail"]


def test_position_von_hand(api):
    s = supplier(api)
    lines = [{"name": "Stick 9 cm", "quantity": 1}, {"name": "Druck", "quantity": 1}]
    o = place(api, order(api, s, lines))
    inv = bill(api, s, [{"name": "Veredelung", "unit_price": "25.00"}])
    view = link(api, inv, o)
    assert view["warnings"] == 1
    url = f"{BE}/invoices/{inv['id']}/lines/1"
    view = ok(api.put(url, json={"order_line_id": o["lines"][1]["id"]}))
    assert num(view["rows"][1], "here") == (1,) and view["rest"] == []
    assert view["chosen"] == [{"position": 1, "name": "Veredelung"}]
    view = ok(api.put(url, json={"order_line_id": None}))
    assert view["rest"][0]["extra"] and view["warnings"] == 0
    assert ok(api.delete(url))["warnings"] == 1
    fremd = place(api, order(api, s, [{"name": "X", "quantity": 1}]))
    r = api.put(url, json={"order_line_id": fremd["lines"][0]["id"]})
    assert r.status_code == 409


def test_material_am_auftrag(api):
    s = supplier(api)
    polo, folie, lose = item(api, "Polo"), item(api, purchase_price_net="2.00"), item(api, "Lose")
    so = sales_order(api, [(polo["id"], 10), (folie["id"], 3), (lose["id"], 1)])
    url = f"{BE}/sales-orders/{so['id']}/costs"
    o = place(
        api,
        order(
            api,
            s,
            [
                {"item_id": polo["id"], "quantity": 10, "price_net": "4.00",
                 "sales_order_id": so["id"]},
                {"name": "Andere Ware", "quantity": 1, "price_net": "60.00"},
            ],
        ),
    )  # fmt: skip
    c = ok(api.get(url))
    assert [(r["label"], r["source"], r["amount"]) for r in c["rows"]] == [
        ("Polo", "order", "40.00"),
        ("Vinylfolie weiß", "stock", "6.00"),
        ("Lose", "stock", None),
    ]
    assert not c["gross"] and num(c, "value") == (float(so["total_net"]),)
    assert num(c, "total", "rest") == (46, round(float(so["total_net"]) - 46, 2))
    # Teilrechnung mit Versand: 32 € Ware für den Auftrag, 60 € andere, 9,20 € Versand
    inv = bill(
        api,
        s,
        [
            {"name": "Polo", "item_id": polo["id"], "quantity": 8, "unit_price": "4.00"},
            {"name": "Andere Ware", "unit_price": "60.00"},
            {"name": "Versand", "unit_price": "9.20"},
        ],
    )
    link(api, inv, o)
    assert num(ok(api.get(url)), "extras") == (0,)  # Entwürfe zählen noch nicht
    book(api, inv)
    c = ok(api.get(url))
    assert [(r["source"], r["amount"]) for r in c["rows"][:2]] == [
        ("invoice", "32.00"),
        ("order", "8.00"),
    ]
    assert num(c, "extras", "total") == (3.2, 49.2) and c["estimated"]


def test_material_kleinunternehmer_brutto(api):
    company = {"company_name": "Muster Werbetechnik", "small_business": True}
    ok(api.put("/api/company", json=company))
    s, folie = supplier(api), item(api, purchase_price_net="10.00")
    so = sales_order(api, [(folie["id"], 2)])
    c = ok(api.get(f"{BE}/sales-orders/{so['id']}/costs"))
    assert c["gross"] and num(c, "value", "total") == (float(so["total_gross"]), 23.8)
    body = [{"name": "Druck", "quantity": 1, "price_net": "5.00", "sales_order_id": so["id"]}]
    place(api, order(api, s, body))
    assert num(ok(api.get(f"{BE}/sales-orders/{so['id']}/costs")), "total") == (29.75,)


def test_material_aus_der_produktion(api):
    folie = item(api, purchase_price_net="2.00", is_raw_material=True, can_process=True)
    schild = item(
        api, "Schild", purchase_price_net="50.00", is_finished_product=True, can_produce=True
    )
    stock = {"item_id": folie["id"], "quantity": "20", "reason_kind": "correction"}
    ok(api.post("/api/lager/corrections", json=stock), 201)
    lines = [{"kind": "material", "item_id": folie["id"], "quantity_per_unit": "2"}]
    recipe = ok(api.put("/api/produktion/recipes", json={"item_id": schild["id"], "lines": lines}))
    so = sales_order(api, [(schild["id"], 4)])
    body = {"recipe_id": recipe["id"], "quantity": "4", "external_order_id": so["id"]}
    ok(api.post("/api/produktion/orders", json=body), 201)
    c = ok(api.get(f"{BE}/sales-orders/{so['id']}/costs"))
    # 4 Schilder × 2 Folie × 2 €; das Schild selbst zählt nicht noch einmal
    assert [(r["label"], r["amount"]) for r in c["rows"]] == [("Vinylfolie weiß", "16.00")]
