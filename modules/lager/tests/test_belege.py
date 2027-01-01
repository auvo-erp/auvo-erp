"""Lager 0.1: Wareneingang (Entwurf, Scan, Buchen, Storno) und Inventur."""

from datetime import date

from conftest import item, receive, stock, supplier, with_variants

PDF = b"%PDF-1.4\n% Testlieferschein\n%%EOF\n"


def test_wareneingang_entwurf_buchen_storno(api):
    party = supplier(api)
    shirt = item(api, name="Shirt")
    base, variants = with_variants(api)
    draft = receive(api, [(shirt["id"], "10")], party_id=party, book=False)
    assert draft["status"] == "draft" and draft["number"] is None
    assert draft["party_name"] == "Textil Großhandel Nord GmbH"
    url = f"/api/lager/receipts/{draft['id']}"

    # Positionen prüfen: keine Grundartikel mit Varianten, keine Leistungen, Menge > 0
    service = item(api, name="Montage", kind="service")
    body = {
        "party_id": party,
        "receipt_date": "2026-12-02",
        "delivery_note": "LS-4711",
        "lines": [
            {"item_id": base["id"], "quantity": "1"},
            {"item_id": service["id"], "quantity": "1"},
            {"item_id": shirt["id"], "quantity": "0"},
        ],
    }
    r = api.put(url, json=body)
    assert r.status_code == 422
    locs = {tuple(e["loc"]) for e in r.json()["detail"]}
    assert locs == {
        ("body", "lines", 0, "item_id"),
        ("body", "lines", 1, "item_id"),
        ("body", "lines", 2, "quantity"),
    }
    body["lines"] = [
        {"item_id": shirt["id"], "quantity": "10"},
        {"item_id": variants[1]["id"], "quantity": "2.5", "note": "Karton beschädigt"},
    ]
    r = api.put(url, json=body)
    assert r.status_code == 200, r.text
    assert [x["item_name"] for x in r.json()["lines"]] == ["Shirt", "Polo (XL)"]
    assert stock(api, shirt["id"]) == "0"  # Entwurf bucht nichts

    # Scan: nur PDF/PNG/JPEG
    bad = api.post(f"{url}/file", files={"file": ("x.txt", b"hallo", "text/plain")})
    assert bad.status_code == 422
    r = api.post(f"{url}/file", files={"file": ("lieferschein.pdf", PDF, "application/pdf")})
    assert r.status_code == 201, r.text
    assert r.json()["file_name"] == "lieferschein.pdf"
    r = api.get(f"{url}/file")
    assert r.content == PDF
    assert r.headers["content-type"] == "application/octet-stream"
    assert r.headers["x-content-type-options"] == "nosniff"

    r = api.post(f"{url}/book")
    assert r.status_code == 200, r.text
    booked = r.json()
    assert booked["status"] == "booked" and booked["number"].startswith(f"WE{date.today().year}")
    assert stock(api, shirt["id"]) == "10.000"
    assert stock(api, variants[1]["id"]) == "2.500"

    # gebucht: unveränderbar, Scan bleibt
    assert api.put(url, json=body).status_code == 409
    assert api.post(f"{url}/book").status_code == 409
    assert api.delete(url).status_code == 409
    assert api.delete(f"{url}/file").status_code == 409
    r = api.post(f"{url}/file", files={"file": ("neu.pdf", PDF, "application/pdf")})
    assert r.status_code == 409

    # Liste und Suche
    found = api.get("/api/lager/receipts", params={"q": "nord"}).json()
    assert [x["number"] for x in found["items"]] == [booked["number"]]
    assert found["items"][0]["has_file"] is True and found["items"][0]["line_count"] == 2
    assert api.get("/api/lager/receipts", params={"q": "LS-4711"}).json()["total"] == 1
    assert api.get("/api/lager/receipts", params={"status": "draft"}).json()["total"] == 0

    # Storno: Grund Pflicht, Gegenbuchung, Warnung bei negativem Bestand
    r = api.post(
        f"/api/lager/items/{shirt['id']}/corrections", json={"quantity": "-4", "reason": "Verkauf"}
    )
    assert r.status_code == 201
    assert api.post(f"{url}/cancel", json={"reason": ""}).status_code == 422
    r = api.post(f"{url}/cancel", json={"reason": "falscher Lieferant"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "cancelled"
    assert r.json()["warnings"] == ["10001 Shirt: Bestand jetzt -4 (negativ)"]
    assert stock(api, shirt["id"]) == "-4.000"
    assert stock(api, variants[1]["id"]) == "0.000"
    assert api.post(f"{url}/cancel", json={"reason": "noch mal"}).status_code == 409


def test_entwurf_loeschen_und_buchen_ohne_positionen(api):
    draft = receive(api, [], book=False)
    url = f"/api/lager/receipts/{draft['id']}"
    assert api.post(f"{url}/book").status_code == 422
    api.post(f"{url}/file", files={"file": ("a.pdf", PDF, "application/pdf")})
    assert api.delete(url).status_code == 204
    assert api.get(url).status_code == 404
    r = api.post(
        "/api/lager/receipts",
        json={"receipt_date": "2026-12-01", "party_id": "00000000-0000-0000-0000-000000000001"},
    )
    assert r.status_code == 422


def test_inventur(api):
    textil = api.post("/api/artikel/categories", json={"name": "Textil"}).json()
    shirt = item(api, name="Shirt", category_id=textil["id"])
    cap = item(api, name="Cap", category_id=textil["id"])
    folie = item(api, name="Folie")
    item(api, name="Nicht geführt", category_id=textil["id"])
    untracked = api.get("/api/lager/stock", params={"q": "Nicht"}).json()["items"][0]
    api.put(f"/api/lager/items/{untracked['item_id']}", json={"tracked": False})
    api.put(f"/api/lager/items/{cap['id']}", json={"bin": "A-02"})
    api.put(f"/api/lager/items/{shirt['id']}", json={"bin": "A-01"})
    receive(api, [(shirt["id"], "10"), (cap["id"], "5"), (folie["id"], "3")])

    r = api.post("/api/lager/inventories", json={"category_id": textil["id"], "note": "Jahresende"})
    assert r.status_code == 201, r.text
    inv = r.json()
    assert inv["category_name"] == "Textil"
    # nur geführte Artikel der Gruppe, nach Lagerplatz
    assert [(x["item_name"], x["bin"], x["expected"]) for x in inv["lines"]] == [
        ("Shirt", "A-01", "10.000"),
        ("Cap", "A-02", "5.000"),
    ]
    assert api.post("/api/lager/inventories", json={}).status_code == 409  # nur eine offen
    url = f"/api/lager/inventories/{inv['id']}"

    # Zählliste
    r = api.get(f"{url}/list.csv")
    assert r.status_code == 200
    lines = r.content.decode("utf-8-sig").splitlines()
    assert lines == [
        "Lagerplatz;Nummer;Bezeichnung;Soll;Gezählt",
        "A-01;10001;Shirt;;",
        "A-02;10002;Cap;;",
    ]
    assert "10;" in api.get(f"{url}/list.csv", params={"expected": True}).text
    pdf = api.get(f"{url}/list.pdf")
    assert pdf.status_code == 200, pdf.text
    assert pdf.content.startswith(b"%PDF")

    shirt_line, cap_line = inv["lines"]
    r = api.put(f"{url}/lines/{shirt_line['id']}", json={"counted": "-1"})
    assert r.status_code == 422
    assert api.put(f"{url}/lines/{shirt_line['id']}", json={"counted": "8"}).status_code == 200
    # Bewegung während der Inventur: zählt beim Abschluss mit
    receive(api, [(shirt["id"], "2")])

    r = api.post(f"{url}/close")
    assert r.status_code == 200, r.text
    closed = r.json()
    assert (closed["booked"], closed["not_counted"]) == (1, 1)
    assert stock(api, shirt["id"]) == "8.000"  # 12 laut Bewegungen, gezählt 8
    assert stock(api, cap["id"]) == "5.000"  # nicht gezählt: unverändert
    assert closed["inventory"]["lines"][0]["booked"] == "-4.000"
    moves = api.get(f"/api/lager/items/{shirt['id']}/movements").json()["items"]
    assert (moves[0]["kind"], moves[0]["reason"]) == ("inventory", "Inventur: gezählt 8")

    assert api.post(f"{url}/close").status_code == 409
    assert api.put(f"{url}/lines/{cap_line['id']}", json={"counted": "1"}).status_code == 409
    listed = api.get("/api/lager/inventories").json()
    assert [(x["status"], x["counted_count"], x["booked_count"]) for x in listed] == [
        ("closed", 1, 1)
    ]

    # neue Inventur über alle Artikel, verwerfen bucht nichts
    r = api.post("/api/lager/inventories", json={})
    assert r.status_code == 201
    assert len(r.json()["lines"]) == 3
    assert api.post(f"/api/lager/inventories/{r.json()['id']}/close").status_code == 422
    assert api.delete(f"/api/lager/inventories/{r.json()['id']}").status_code == 204


def test_nachbestellen_und_dashboard(api):
    party = supplier(api)
    shirt = item(api, name="Shirt", purchase_price_net="4")
    cap = item(api, name="Cap")
    r = api.post(
        f"/api/artikel/items/{shirt['id']}/suppliers",
        json={"party_id": party, "supplier_number": "TS-1"},
    )
    assert r.status_code == 201, r.text
    api.put(f"/api/lager/items/{shirt['id']}", json={"min_stock": "10"})
    api.put(f"/api/lager/items/{cap['id']}", json={"min_stock": "1"})
    receive(api, [(shirt["id"], "3"), (cap["id"], "5")], party_id=party)

    rows = api.get("/api/lager/reorder").json()
    assert [(x["name"], x["missing"]) for x in rows] == [("Shirt", "7.000")]
    assert rows[0]["suppliers"][0]["party_name"] == "Textil Großhandel Nord GmbH"
    assert rows[0]["suppliers"][0]["supplier_number"] == "TS-1"

    d = api.get("/api/lager/dashboard", params={"limit": 3}).json()
    assert d["summary"]["below_count"] == 1 and d["summary"]["value"] == "12.00"
    assert [x["name"] for x in d["below"]] == ["Shirt"]
    assert d["receipts"][0]["party_name"] == "Textil Großhandel Nord GmbH"


def test_globale_suche(api):
    shirt = item(api, name="Shirt")
    draft = receive(api, [(shirt["id"], "1")], party_id=supplier(api), book=False)
    groups = {g["key"]: g for g in api.post("/api/search", json={"q": "textil"}).json()["groups"]}
    (hit,) = groups["lager.receipt"]["hits"]
    assert hit["path"] == f"/lager/wareneingang/{draft['id']}" and hit["status"] == "Entwurf"
