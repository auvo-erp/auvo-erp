"""Bestellungen: Positionen, Bestellen im Webshop und per Mail, Stand, Raster, Rechte."""

import csv
import io
from datetime import date, timedelta

from conftest import get, item, ok, order, place, shirt, sql, supplier


def mail_account(api) -> None:
    ok(
        api.post(
            "/api/mail/accounts",
            json={
                "purpose": "general",
                "host": "127.0.0.1",
                "port": 2525,
                "security": "starttls",
                "username": "erp",
                "password": "geheim-genug-123",
                "from_address": "erp@example.com",
                "from_name": "Muster",
            },
        ),
        201,
    )


def test_webshop_mit_liste(api):
    s = supplier(api)
    a = item(api)
    o = order(
        api,
        s,
        [
            {"item_id": a["id"], "quantity": 1200, "supplier_number": "V-100", "price_net": "2.50"},
            {"name": "Versandrolle", "quantity": "1.5", "unit": "MTR"},
        ],
    )
    assert o["status"] == "draft" and o["number"] is None and o["total_net"] == "3000.00"
    assert o["usual_channel"] == "webshop"
    r = api.get(f"/api/bestellungen/orders/{o['id']}/csv")
    rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig")), delimiter=";"))
    # ohne Tausenderpunkt, sonst liest der Webshop 1,2 Stück
    assert rows[1:] == [
        ["V-100", "1200", "Vinylfolie weiß", "2,5"],
        ["", "1,5", "Versandrolle", ""],
    ]
    placed = place(api, o, supplier_reference="SO-77", expected_date="2030-01-02")
    assert placed["status"] == "ordered" and placed["number"].startswith("BE")
    assert placed["channel"] == "webshop" and placed["supplier_reference"] == "SO-77"
    assert placed["order_date"] and not placed["overdue"]
    again = api.post(f"/api/bestellungen/orders/{o['id']}/place", json={})
    assert again.status_code == 409


def test_artikelnummer_wird_gelernt(api):
    s = supplier(api)
    a, b = item(api, "Folie A"), item(api, "Folie B")
    o = order(api, s, [{"item_id": a["id"], "quantity": 1, "supplier_number": "F-1"}])
    assert (
        order(api, s, [{"item_id": a["id"], "quantity": 1}])["lines"][0]["supplier_number"] is None
    )  # ein Entwurf lehrt noch nichts
    place(api, o)
    line = order(api, s, [{"item_id": a["id"], "quantity": 1}])["lines"][0]
    assert line["supplier_number"] == "F-1" and not line["number_inherited"]
    # die Nummer gehört schon zu A: B nimmt sie nicht weg
    place(api, order(api, s, [{"item_id": b["id"], "quantity": 1, "supplier_number": "f-1"}]))
    lines = order(api, s, [{"item_id": x["id"], "quantity": 1} for x in (a, b)])["lines"]
    assert [x["supplier_number"] for x in lines] == ["F-1", None]


def test_eine_nummer_fuer_alle_groessen(api):
    s = supplier(api)
    _base, v = shirt(api)
    lines = [
        {"item_id": v[k]["id"], "quantity": 2, "supplier_number": "JN-1"}
        for k in ("Rot S", "Rot XL")
    ]
    place(api, order(api, s, lines))
    fresh = order(api, s, [{"item_id": v["Rot S"]["id"], "quantity": 1}])
    assert fresh["lines"][0]["supplier_number"] is None


def test_raster_farbe_groesse(api):
    s = supplier(api)
    base, _v = shirt(api)
    hits = ok(api.get("/api/bestellungen/items", params={"q": "Polo", "party_id": s}))
    assert hits[0]["id"] == base["id"] and hits[0]["variants"] == 4 and len(hits) == 5
    grid = ok(api.get(f"/api/bestellungen/items/{base['id']}/variants", params={"party_id": s}))
    assert [a.split()[0] for a in grid["axes"]] == ["Farbe", "Größe"]
    assert grid["values"] == [["Weiß", "Rot"], ["S", "XL"]]  # Reihenfolge des Merkmals
    assert len(grid["items"]) == 4 and grid["items"][0]["available"] == "0"
    r = api.post(
        "/api/bestellungen/orders",
        json={"party_id": s, "lines": [{"item_id": base["id"], "quantity": 1}]},
    )
    assert r.status_code == 422 and "Variante" in r.text


def test_nicht_bestellbar_fehlt_in_der_suche(api):
    a = item(api, "Eigenprodukt")
    ok(api.patch(f"/api/artikel/items/{a['id']}", json={"can_order": False}))
    assert ok(api.get("/api/bestellungen/items", params={"q": "Eigenprodukt"})) == []


def test_per_mail(api, db_url):
    s = supplier(api, email="bestellung@textil.example.com")
    a = item(api)
    o = order(api, s, [{"item_id": a["id"], "quantity": 3, "price_net": "2"}], message="Bitte <b>")
    url = f"/api/bestellungen/orders/{o['id']}"
    body = {"to": ["b@textil.example.com"], "subject": "Bestellung {nummer}", "body": "Hallo"}
    r = api.post(f"{url}/send", json=body)
    assert r.status_code == 422 and "Mailkonto" in r.json()["detail"]
    assert get(api, o)["number"] is None  # keine Lücke in den Nummern
    mail_account(api)
    sent = ok(api.post(f"{url}/send", json=body))
    assert sent["status"] == "ordered" and sent["channel"] == "mail" and sent["has_pdf"]
    ok(api.post(f"{url}/send", json=body))  # erneut senden: dasselbe PDF
    # Wieder öffnen: neue Fassung mit derselben Nummer
    ok(api.post(f"{url}/revise"))
    ok(api.patch(url, json={"lines": [{"name": "Klebeband", "quantity": 1}]}))
    second = ok(api.post(f"{url}/send", json=body))
    assert second["number"] == sent["number"] and second["revision"] == 2
    rows = sql(
        db_url,
        "SELECT o.subject, f.filename FROM mail_outbox o JOIN mail_attachments a ON "
        "a.mail_id = o.id JOIN files f ON f.id = a.file_id ORDER BY o.created_at",
    )
    n = sent["number"]
    assert rows == [
        (f"Bestellung {n}", f"Bestellung_{n}.pdf"),
        (f"Bestellung {n}", f"Bestellung_{n}.pdf"),
        (f"Bestellung {n}", f"Bestellung_{n}_2.pdf"),
    ]
    # Beim nächsten Mal ist Mail der übliche Weg
    assert order(api, s, [])["usual_channel"] == "mail"


def test_pdf_mit_und_ohne_preise(api):
    s = supplier(api)
    o = order(api, s, [{"name": "Folie", "quantity": 1, "price_net": "2"}])
    url = f"/api/bestellungen/orders/{o['id']}"
    assert o["show_prices"] is True
    assert api.get(f"{url}/pdf").content.startswith(b"%PDF")
    ok(api.patch(url, json={"show_prices": False}))
    assert api.get(f"{url}/pdf").content.startswith(b"%PDF")


def test_vorgabe_preise_aus(api):
    ok(api.put("/api/modules/bestellungen/settings", json={"values": {"show_prices": False}}))
    assert order(api, supplier(api), [])["show_prices"] is False


def test_nach_dem_bestellen_gesperrt(api):
    o = place(api, order(api, supplier(api), [{"name": "Folie", "quantity": 1}]))
    url = f"/api/bestellungen/orders/{o['id']}"
    assert api.patch(url, json={"lines": []}).status_code == 409
    assert api.patch(url, json={"message": "x"}).status_code == 409
    assert ok(api.patch(url, json={"expected_date": "2030-01-01"}))["expected_date"] == "2030-01-01"
    assert api.delete(url).status_code == 409


def test_stornieren_und_loeschen(api):
    s = supplier(api)
    draft = order(api, s, [{"name": "Folie", "quantity": 1}])
    url = f"/api/bestellungen/orders/{draft['id']}"
    assert api.post(f"{url}/cancel", json={}).status_code == 409  # Entwurf: löschen
    assert api.delete(url).status_code == 204
    o = place(api, order(api, s, [{"name": "Folie", "quantity": 1}]))
    url = f"/api/bestellungen/orders/{o['id']}"
    assert ok(api.post(f"{url}/cancel", json={"reason": "zu teuer"}))["status"] == "cancelled"
    assert api.post(f"{url}/close", json={}).status_code == 409


def test_freie_position_von_hand_geliefert(api):
    lines = [{"name": "Folie", "quantity": 4}, {"name": "Band", "quantity": 1}]
    o = place(api, order(api, supplier(api), lines))
    url = f"/api/bestellungen/orders/{o['id']}"
    a, b = (f"{url}/lines/{x['id']}/received" for x in o["lines"])
    assert ok(api.put(a, json={"quantity": 2}))["status"] == "partial"
    assert ok(api.put(a, json={"quantity": 4}))["status"] == "partial"
    assert ok(api.put(b, json={"quantity": 1}))["status"] == "received"
    assert ok(api.put(b, json={"quantity": 0}))["status"] == "partial"
    closed = ok(api.post(f"{url}/close", json={"reason": "nicht lieferbar"}))
    assert closed["status"] == "received" and closed["reason"] == "nicht lieferbar"
    assert ok(api.post(f"{url}/reopen"))["status"] == "partial"


def test_nur_lieferanten(api):
    p = ok(api.post("/api/parties", json={"kind": "company", "company_name": "Kunde"}), 201)
    r = api.post("/api/bestellungen/orders", json={"party_id": p["id"]})
    assert r.status_code == 422 and "kein Lieferant" in r.text


def test_ohne_positionen_nicht_bestellbar(api):
    o = order(api, supplier(api), [])
    assert api.post(f"/api/bestellungen/orders/{o['id']}/place", json={}).status_code == 422


def test_liste_dashboard_und_suche(api):
    s = supplier(api)
    yesterday = str(date.today() - timedelta(days=2))
    late = place(
        api,
        order(api, s, [{"name": "Folie rot", "quantity": 1, "price_net": 5}]),
        expected_date=yesterday,
        supplier_reference="SO-4711",
    )
    place(api, order(api, s, [{"name": "Band", "quantity": 1}]))
    order(api, s, [])
    assert late["overdue"]

    def found(**params):
        return ok(api.get("/api/bestellungen/orders", params=params))["total"]

    assert found() == 3 and found(status="open") == 2 and found(status="overdue") == 1
    assert found(status="draft") == 1 and found(q="4711") == 1 and found(q="folie rot") == 1
    d = ok(api.get("/api/bestellungen/dashboard"))
    assert (d["draft_count"], d["open_count"], d["overdue_count"]) == (1, 2, 1)
    assert d["items"][0]["id"] == late["id"] and d["open_net"] == "5.00"
    hits = ok(api.post("/api/search", json={"q": "SO-4711"}))
    assert late["number"] in str(hits)


def test_ohne_anmeldung(anon):
    assert anon.get("/api/bestellungen/orders").status_code == 401


def test_csv_ohne_formeln(api):
    line = {"name": '=HYPERLINK("http://x")', "quantity": 1, "supplier_number": "@SUM(1)"}
    o = order(api, supplier(api), [line])
    r = api.get(f"/api/bestellungen/orders/{o['id']}/csv")
    rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig")), delimiter=";"))
    assert rows[1][0] == "'@SUM(1)" and rows[1][2] == '\'=HYPERLINK("http://x")'
