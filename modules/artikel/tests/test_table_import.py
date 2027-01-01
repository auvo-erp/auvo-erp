"""Import von Artikeln aus CSV (0.92) über /api/imports/artikel.item."""

import json

URL = "/api/imports/artikel.item"


def send(api, content: str, **params):
    file = {"file": ("artikel.csv", content.encode(), "text/csv")}
    p = api.post(f"{URL}/preview", files=file)
    assert p.status_code == 200, p.text
    mapping = {c["index"]: c["target"] for c in p.json()["file_columns"] if c["target"]}
    data = {"mapping": mapping, "options": p.json()["options"], **params}
    r = api.post(f"{URL}/run", files=file, data={"data": json.dumps(data)})
    assert r.status_code == 200, r.text
    return r.json()


def items(api, **params) -> dict[str, dict]:
    listed = api.get("/api/artikel/items", params={"limit": 200, **params}).json()["items"]
    return {i["number"]: api.get(f"/api/artikel/items/{i['id']}").json() for i in listed}


FULL = """Artikelnummer;Bezeichnung;Langtext;Art;Einheit;MwSt;Preis;EK;EAN;Warengruppe;Hersteller
A-1;Schraube;"Zeile 1
Zeile 2";Ware;Stk.;19%;1,50;0,75;4006381333931;Kleinteile;Muster AG
A-2;Beratung;;Dienstleistung;Std;0,19;80;;;Dienste;
;Broschüre;;;;7;10,70;;;kleinteile;
"""


def test_anlegen(api):
    assert send(api, FULL)["counts"]["created"] == 3
    assert items(api) == {}
    r = send(api, FULL, apply=True)
    assert r["counts"]["created"] == 3, r
    found = items(api)
    assert set(found) == {"A-1", "A-2", "10001"}
    a = found["A-1"]
    assert (a["kind"], a["unit"], a["price_gross"]) == ("product", "C62", "1.5000")
    assert (a["purchase_price_net"], a["ean"]) == ("0.7500", "4006381333931")
    assert a["description"] == "Zeile 1\nZeile 2"
    b = found["A-2"]
    assert (b["kind"], b["unit"], b["can_order"]) == ("service", "HUR", False)
    assert float(found["10001"]["tax_rate"]) == 7
    # Gruppe ohne Rücksicht auf Groß- und Kleinschreibung nur einmal
    groups = api.get("/api/artikel/categories").json()
    assert sorted(g["name"] for g in groups) == ["Dienste", "Kleinteile"]
    assert a["category_id"] == found["10001"]["category_id"]
    makers = api.get("/api/artikel/manufacturers").json()
    assert a["manufacturer_id"] == makers[0]["id"]


def test_nettopreise(api):
    send(
        api,
        "Nummer;Name;Preis;MwSt\n1;A;100;\n2;B;100;7\n3;C;100;0\n",
        options={"price": "net"},
        apply=True,
    )
    assert [i["price_gross"] for i in items(api).values()] == ["119.0000", "107.0000", "100.0000"]


def test_fehler_je_zeile(api):
    r = send(
        api,
        "Nummer;Name;Preis;MwSt;EAN;Einheit\n"
        "1;Gut;1;;;\n"
        "2;;1;;;\n"
        "3;Satz;1;16;;\n"
        "4;Ean;1;;123;\n"
        "5;Einheit;1;;;Fass\n"
        "6;Minus;-1;;;\n"
        "1;Doppelt;1;;;\n",
        apply=True,
    )
    messages = [e["messages"] for e in r["entries"]]
    assert [e["status"] for e in r["entries"]] == ["created"] + ["rejected"] * 6
    assert messages[1] == ["Bezeichnung fehlt"]
    assert messages[2] == ["Steuersatz: 16 % ist nicht möglich (0, 7 oder 19)"]
    assert messages[3][0].startswith("EAN: EAN muss")
    assert "„Fass“ ist unbekannt" in messages[4][0]
    assert messages[5] == ["Preis brutto: außerhalb des erlaubten Bereichs"]
    assert messages[6] == ["Nummer kommt schon in Zeile 2 vor"]
    assert set(items(api)) == {"1"}


def test_aktualisieren(api):
    send(api, FULL, apply=True)
    before = items(api)["A-1"]
    content = "Nummer;Name;Preis;Notizen;Gruppe\nA-1;;2,00;;Neu\nA-2;;;;\n"
    r = send(api, content, apply=True)
    assert r["counts"]["skipped"] == 2 and items(api)["A-1"] == before
    # auch die Gruppe „Neu“ entstand beim Überspringen nicht
    assert len(api.get("/api/artikel/categories").json()) == 2
    r = send(api, content, apply=True, update=True)
    assert [e["status"] for e in r["entries"]] == ["changed", "unchanged"]
    assert r["entries"][0]["changes"] == ["Preis brutto", "Warengruppe"]
    after = items(api)["A-1"]
    for key in ("name", "description", "ean", "purchase_price_net", "manufacturer_id"):
        assert after[key] == before[key]
    assert after["price_gross"] == "2.0000"


def test_lieferant(api):
    r = api.post(
        "/api/parties",
        json={"kind": "company", "company_name": "Liefer GmbH", "is_supplier": True},
    )
    supplier = r.json()
    content = (
        "Nummer;Name;Lieferant;Bestellnummer\n"
        "1;A;liefer gmbh;L-1\n"
        f"2;B;{supplier['number']};\n"
        "3;C;Unbekannt;X\n"
        "4;D;;X\n"
        "5;E;Liefer GmbH;l-1\n"
    )
    r = send(api, content, apply=True)
    status = [(e["status"], e["messages"]) for e in r["entries"]]
    assert status[0] == status[1] == ("created", [])
    assert status[2] == ("created", ["Lieferant „Unbekannt“ gibt es noch nicht, nicht zugeordnet"])
    assert status[3][1] == ["Artikelnummer des Lieferanten ohne Lieferant ausgelassen"]
    assert status[4] == (
        "rejected",
        ["Artikelnummer des Lieferanten l-1 gehört schon zu Artikel 1"],
    )
    r = send(api, content, update=True)
    assert [e["status"] for e in r["entries"]] == ["unchanged"] * 4 + ["rejected"]


def test_preisliste_mit_varianten(api):
    a = api.post(
        "/api/artikel/attributes",
        json={"name": "Größe", "values": [{"label": "XL", "code": "XL"}]},
    ).json()
    item = api.post("/api/artikel/items", json={"name": "Grund", "number": "G", "price_gross": 5})
    base = item.json()["id"]
    option = {"value_id": a["values"][0]["id"]}
    r = api.put(f"/api/artikel/items/{base}/options", json=[option])
    assert r.status_code == 200, r.text
    r = api.post(f"/api/artikel/items/{base}/variants/generate", json={})
    assert r.status_code in (200, 201), r.text
    number = next(n for n in items(api, variants=True) if n != "G")
    r = send(api, f"Nummer;Preis\n{number};9\nG;7\n", apply=True, update=True)
    assert [e["status"] for e in r["entries"]] == ["changed", "changed"]
    # der eigene Preis der Variante bleibt, wenn sich der Grundartikel ändert
    assert items(api, variants=True)[number]["price_gross"] == "9.0000"


def test_muster(api):
    header = api.get(f"{URL}/template").content.decode("utf-8-sig").strip()
    file = {"file": ("m.csv", f"{header}\nx\n".encode(), "text/csv")}
    p = api.post(f"{URL}/preview", files=file).json()
    assert all(c["target"] for c in p["file_columns"])
    assert [c["header"] for c in p["file_columns"] if c["target"] == "attribute"] == [
        "Größe",
        "Farbe",
    ]


SHIRTS = """Nummer;Grundartikel;Bezeichnung;Größe;Farbe;Preis;EAN;Gruppe
P;;Kiste;;;10;;Kisten
P-1;P;Kiste klein;S;Rot;10;;Egal
;P;;m;rot;12,5;4006381333931;
P-3;P;;M;Blau;;;
"""


def variants(api) -> dict[str, dict]:
    return {n: i for n, i in items(api, variants=True).items() if i["parent_id"]}


def test_varianten_anlegen(api):
    dry = send(api, SHIRTS)
    assert dry["counts"]["created"] == 4 and items(api) == {}
    r = send(api, SHIRTS, apply=True)
    assert [(e["status"], e["ref"], e["name"]) for e in r["entries"]] == [
        ("created", "P", "Kiste"),
        ("created", "P-1", "Kiste klein – S / Rot"),
        ("created", "P-ROT-M", "P – m / rot"),
        ("created", "P-3", "P – M / Blau"),
    ]
    assert "vom Grundartikel" in r["notes"][-1]
    assert set(items(api)) == {"P"}
    found = variants(api)
    # Merkmale nur einmal, ohne Rücksicht auf Groß- und Kleinschreibung
    assert {n: i["variant_label"] for n, i in found.items()} == {
        "P-1": "Rot / S",
        "P-ROT-M": "Rot / m",
        "P-3": "Blau / m",
    }
    assert {i["name"] for i in found.values()} == {"Kiste"}
    assert {i["category_id"] for i in found.values()} == {items(api)["P"]["category_id"]}
    assert [c["name"] for c in api.get("/api/artikel/categories").json()] == ["Kisten"]
    prices = {n: (i["price_gross"], i["price_manual"]) for n, i in found.items()}
    assert prices == {
        "P-1": ("10.0000", False),
        "P-ROT-M": ("12.5000", True),
        "P-3": ("10.0000", False),
    }
    assert found["P-ROT-M"]["ean"] == "4006381333931"
    assert len(items(api)["P"]["options"]) == 4
    # der Generator kennt die übernommenen Varianten: 2 × 2, eine fehlt
    base = items(api)["P"]["id"]
    g = api.post(f"/api/artikel/items/{base}/variants/generate").json()
    assert g == {"created": 1, "existing": 3}


def test_varianten_wiederholen(api):
    send(api, SHIRTS, apply=True)
    before = variants(api)
    r = send(api, SHIRTS, apply=True)
    assert [e["status"] for e in r["entries"]] == ["skipped"] * 4
    assert r["entries"][2]["messages"] == ["Variante gibt es schon mit der Nummer P-ROT-M"]
    r = send(api, SHIRTS, apply=True, update=True)
    assert [e["status"] for e in r["entries"]] == ["unchanged"] * 4
    after = variants(api)
    for number, item in before.items():
        assert after[number] | {"updated_at": None} == item | {"updated_at": None}
    r = send(api, SHIRTS.replace("12,5", "13").replace("P;;Kiste;;;10", "P;;Kiste;;;11"),
             apply=True, update=True)  # fmt: skip
    # P-1 nennt weiter 10 und behält ihn jetzt als eigenen Preis, P-3 ohne Angabe folgt
    assert [e["changes"] for e in r["entries"]] == [["Preis brutto"]] * 3 + [[]]
    assert {n: i["price_gross"] for n, i in variants(api).items()} == {
        "P-1": "10.0000",
        "P-ROT-M": "13.0000",
        "P-3": "11.0000",
    }


def test_varianten_zu_vorhandenem_grundartikel(api):
    api.post("/api/artikel/items", json={"name": "Kiste", "number": "P", "price_gross": 5})
    r = send(api, "Grundartikel;Größe;Preis\nP;S;4,20\nP;L;\n", apply=True,
             options={"price": "net"})  # fmt: skip
    assert r["counts"]["created"] == 2
    assert {n: i["price_gross"] for n, i in variants(api).items()} == {
        "P-S": "4.9980",
        "P-L": "5.0000",
    }


def test_fehlender_grundartikel(api):
    r = send(
        api,
        "Nummer;Grundartikel;Bezeichnung;Farbe;Preis;Notizen\n"
        "20001;G;Becher;Rot;3;eigene\n"
        "20002;G;Becher;Blau;4;\n"
        "X-1;H;;Rot;1;\n"
        ";;Einzeln;;1;\n",
        apply=True,
    )
    assert [(e["line"], e["status"], e["ref"]) for e in r["entries"]] == [
        (2, "created", "G"),
        (2, "created", "20001"),
        (3, "created", "20002"),
        (4, "rejected", "X-1"),
        # der Nummernkreis weicht auch Nummern von Varianten aus
        (5, "created", "20003"),
    ]
    assert "aus dieser Zeile angelegt" in r["entries"][0]["messages"][0]
    assert "Grundartikel H gibt es nicht" in r["entries"][3]["messages"][0]
    base = items(api)["G"]
    assert (base["name"], base["price_gross"], base["notes"]) == ("Becher", "3.0000", None)
    # Abgelehntes hinterlässt keine Merkmale
    assert len(api.get("/api/artikel/attributes").json()[0]["values"]) == 2


def test_fehler_bei_varianten(api):
    api.post("/api/artikel/items", json={"name": "Allein", "number": "Z"})
    send(api, SHIRTS, apply=True)
    r = send(
        api,
        "Nummer;Grundartikel;Bezeichnung;Größe;Farbe;MwSt;Preis\n"
        "A;P;;;;;\n"  # kein Merkmal
        "B;P;;S;Rot;;\n"  # Kombination gibt es
        "C;P;;XL;;;\n"  # Farbe leer: Hinweis
        "D;P;;xl;;;\n"  # doppelt in der Datei
        "E;P-1;;S;;;\n"  # Variante einer Variante
        "Z;P;;XXL;;;\n"  # eigener Artikel
        "P-1;P;;L;Rot;;\n"  # andere Merkmale als in AuVo
        "F;P;;F;Rot;7;\n"  # Steuersatz weicht ab
        "Q;;;;;;\n"  # Grundartikel ohne Bezeichnung
        "Q-1;Q;;S;;;\n"
        "R;R;Eigene Nummer;S;;;1\n",
        apply=True,
        update=True,
    )
    result = {e["ref"]: (e["status"], " ".join(e["messages"])) for e in r["entries"]}
    assert result["A"][1].startswith("Kein Merkmal ausgefüllt")
    assert result["B"] == ("rejected", "Variante gibt es schon mit der Nummer P-1")
    assert result["C"] == ("created", "Farbe ist leer")
    assert result["D"] == ("rejected", "Diese Variante kommt schon in Zeile 4 vor")
    assert result["E"] == ("rejected", "P-1 ist selbst eine Variante")
    assert result["Z"] == ("rejected", "Nummer Z gehört in AuVo nicht zum Grundartikel P")
    assert result["P-1"] == ("rejected", "Nummer P-1 hat in AuVo andere Merkmale: Rot / S")
    assert result["F"] == ("rejected", "Steuersatz weicht vom Grundartikel ab (19 %)")
    assert result["Q-1"] == ("rejected", "Grundartikel Q wurde abgelehnt (Zeile 10)")
    assert result["R"] == ("created", "Merkmale ohne Grundartikel ausgelassen")
    labels = {v["label"] for a in api.get("/api/artikel/attributes").json() for v in a["values"]}
    assert labels == {"S", "m", "XL", "Rot", "Blau"}


def test_varianten_einer_leistung_und_lieferant(api):
    api.post(
        "/api/parties",
        json={"kind": "company", "company_name": "Liefer GmbH", "is_supplier": True},
    )
    r = send(
        api,
        "Nummer;Grundartikel;Bezeichnung;Art;Größe;Lieferant;Bestellnummer\n"
        "L;;Montage;Leistung;;;\nL-1;L;;;Groß;Liefer GmbH;M-1\n",
        apply=True,
    )
    assert r["counts"]["created"] == 2
    assert api.get("/api/artikel/attributes").json()[0]["kind"] == "service"
    variant = variants(api)["L-1"]
    suppliers = api.get(f"/api/artikel/items/{variant['id']}/suppliers").json()
    assert suppliers[0]["supplier_number"] == "M-1"


def test_bekannte_merkmale_werden_erkannt(api):
    api.post("/api/artikel/attributes", json={"name": "Länge", "values": []})
    file = {"file": ("m.csv", "Nummer;länge;Breite\n1;2;3\n".encode(), "text/csv")}
    p = api.post(f"{URL}/preview", files=file).json()
    assert [c["target"] for c in p["file_columns"]] == ["number", "attribute", None]
    # mehrere Spalten dürfen Merkmale sein
    data = {"data": json.dumps({"mapping": {"1": "attribute", "2": "attribute"}})}
    assert api.post(f"{URL}/run", files=file, data=data).status_code == 200
