"""Teillieferungen (0.84): Lieferscheine mit Mengen, Storno, geschützte Positionen, Rest beim
Abschluss, Aufträge mit einem Lieferschein von vor 0.84."""

import pytest
from auvo_erp import core_api
from test_auftraege import article, confirmed, order, party, sql

ORDERS = "/api/auftraege/orders"


def shirts(api, p=None, quantity=5, **values) -> dict:
    """Auftrag über Shirts und Versand mit Überschriften und Texten."""
    shirt = article(api)
    lines = [
        {"kind": "text", "name": "wie besprochen"},
        {"kind": "heading", "name": "Textil"},
        {"kind": "text", "name": "Größen gemischt"},
        {"kind": "item", "item_id": shirt["id"], "quantity": quantity},
        {"kind": "text", "name": "Druck vorn"},
        {"kind": "heading", "name": "Sonstiges"},
        {"kind": "free", "name": "Aufkleber", "quantity": 10, "unit_price_gross": 1},
        {"kind": "subtotal"},
    ]
    return confirmed(api, p or party(api), lines=lines, **values)


def line(o: dict, name: str) -> dict:
    return next(x for x in o["lines"] if (x["name"] or "").startswith(name))


def deliver(api, o: dict, *amounts, code=200, **values) -> dict:
    """Lieferschein über (Positionsname, Menge); ohne Mengen alles Offene."""
    body = {"kind": "delivery_note"} | values
    if amounts:
        body["lines"] = [{"line_id": line(o, n)["id"], "quantity": q} for n, q in amounts]
    r = api.post(f"{ORDERS}/{o['id']}/documents", json=body)
    assert r.status_code == code, r.text
    return r.json()


def notes(o: dict) -> list[dict]:
    return [d for d in o["documents"] if d["kind"] == "delivery_note"]


def cancel(api, o: dict, note: dict, code=200) -> dict:
    r = api.post(f"{ORDERS}/{o['id']}/documents/{note['id']}/cancel")
    assert r.status_code == code, r.text
    return r.json()


def status(api, o: dict, value: str, code=200, **values) -> dict:
    r = api.post(f"{ORDERS}/{o['id']}/status", json={"status": value} | values)
    assert r.status_code == code, r.text
    return r.json()


def edit(api, o: dict, lines: list[dict], code=200) -> dict:
    r = api.patch(f"{ORDERS}/{o['id']}", json={"lines": lines})
    assert r.status_code == code, r.text
    return r.json()


def as_input(o: dict, **quantities) -> list[dict]:
    """Positionen, wie die Oberfläche sie zurückschickt (mit `id`)."""
    out = []
    for x in o["lines"]:
        entry = {"id": x["id"], "kind": x["kind"], "name": x["name"]}
        if x["kind"] in ("item", "free"):
            entry |= {
                "item_id": x["item_id"],
                "quantity": quantities.get(x["name"].split()[0].replace("-", ""), x["quantity"]),
                "unit": x["unit"],
                "unit_price_gross": x["unit_price_gross"],
            }
        out.append(entry)
    return out


def make_legacy(db_url, o: dict) -> None:
    """Lieferschein so hinterlassen, wie ihn Versionen vor 0.84 gespeichert haben."""
    sql(
        db_url,
        "WITH d AS (DELETE FROM auftraege_delivery_lines) UPDATE auftraege_documents SET "
        "number = NULL, delivery_date = NULL WHERE kind = 'delivery_note' "
        f"AND order_id = '{o['id']}' RETURNING id",
    )


def test_teilmengen_und_rest(api):
    o = shirts(api)
    assert o["delivery_state"] == "none"
    o = deliver(api, o, ("T-Shirt", 2), delivery_date="2027-01-05")
    [note] = notes(o)
    assert (note["number"], note["delivery_date"]) == (f"{o['number']}-1", "2027-01-05")
    assert [(x["name"], x["quantity"]) for x in note["lines"]] == [("T-Shirt Basic", "2.000")]
    assert (o["delivery_state"], line(o, "T-Shirt")["delivered"]) == ("partial", "2.000")

    r = deliver(api, o, ("T-Shirt", 4), code=422)
    assert r["detail"][0]["msg"].endswith("Offen sind noch 3")
    deliver(api, o, ("T-Shirt", -1), code=422)
    deliver(api, o, ("T-Shirt", 0), code=422)
    deliver(api, o, ("T-Shirt", 1), ("T-Shirt", 1), code=422)

    o = deliver(api, o)  # ohne Angabe: der ganze Rest
    assert [d["number"] for d in notes(o)] == [f"{o['number']}-2", f"{o['number']}-1"]
    assert [x["quantity"] for x in notes(o)[0]["lines"]] == ["3.000", "10.000"]
    assert o["delivery_state"] == "full"
    assert deliver(api, o, code=409)["detail"] == "Es ist schon alles geliefert"
    # Suche nach der Nummer des Lieferscheins findet den Auftrag
    found = api.get(ORDERS, params={"q": f"{o['number']}-2"}).json()["items"]
    assert [x["id"] for x in found] == [o["id"]]


def test_inhalt_des_lieferscheins(api, monkeypatch):
    seen: list[dict] = []
    original = core_api.render_document

    async def capture(*args, **kwargs):
        seen.append(kwargs)
        return await original(*args, **kwargs)

    o = shirts(api)
    monkeypatch.setattr(core_api, "render_document", capture)
    body = {
        "kind": "delivery_note",
        "lines": [{"line_id": line(o, "T-Shirt")["id"], "quantity": 2}],
    }
    r = api.post(f"{ORDERS}/{o['id']}/delivery-preview", json=body)
    assert r.status_code == 200 and r.content.startswith(b"%PDF-")
    assert notes(api.get(f"{ORDERS}/{o['id']}").json()) == []  # Vorschau speichert nichts
    o = deliver(api, o, ("T-Shirt", 2), delivery_date="2027-01-05")
    preview, first = seen
    assert preview["values"]["object_ref"] == first["values"]["object_ref"] == f"{o['number']}-1"
    assert first["values"]["object_order_ref"] == o["number"]
    assert first["values"]["object_date_delivery"] == "05.01.2027"
    closing = first["values"]["object_text_closing"].splitlines()
    assert closing == ["Es folgt noch:", "3 Stück T-Shirt Basic", "10 Stück Aufkleber"]
    names = [(x["line_product_label"], x["line_qty"]) for x in first["rows"]["lines"]]
    assert names == [
        ("wie besprochen", ""),
        ("Textil", ""),
        ("Größen gemischt", ""),
        ("T-Shirt Basic", "2"),
        ("Druck vorn", ""),
    ]
    deliver(api, o)
    assert seen[-1]["values"]["object_text_closing"] == ""


def test_storno_eines_lieferscheins(api):
    o = shirts(api)
    o = deliver(api, o, ("T-Shirt", 2))
    first = notes(o)[0]
    o = cancel(api, o, first)
    assert (o["delivery_state"], line(o, "T-Shirt")["delivered"]) == ("none", "0")
    assert notes(o)[0]["cancelled_at"]
    cancel(api, o, first, code=409)
    pdf = api.get(f"{ORDERS}/{o['id']}/documents/{first['id']}/pdf")
    assert pdf.status_code == 200  # bleibt als Beleg
    o = deliver(api, o)
    assert notes(o)[0]["number"] == f"{o['number']}-2"  # Nummer wird nicht neu vergeben
    status(api, o, "done")
    cancel(api, o, notes(o)[0], code=409)  # erst wieder öffnen
    confirmation = next(d for d in o["documents"] if d["kind"] == "confirmation")
    cancel(api, o, confirmation, code=404)


def test_gelieferte_positionen_sind_geschuetzt(api):
    o = shirts(api)
    before = {x["name"]: x["id"] for x in o["lines"]}
    o = edit(api, o, as_input(o, TShirt=6))
    assert {x["name"]: x["id"] for x in o["lines"]} == before  # dieselben Positionen
    o = deliver(api, o, ("T-Shirt", 4))

    r = edit(api, o, as_input(o, TShirt=3), code=422)
    assert r["detail"][0]["loc"][-2:] == [3, "quantity"]
    assert "Schon 4 geliefert" in r["detail"][0]["msg"]
    assert line(api.get(f"{ORDERS}/{o['id']}").json(), "T-Shirt")["quantity"] == "6.000"
    without = [x for x in as_input(o) if x["kind"] != "item"]
    assert "T-Shirt Basic" in edit(api, o, without, code=409)["detail"]
    other = as_input(o)
    other[3]["item_id"] = article(api, name="Cap")["id"]
    edit(api, o, other, code=422)
    # ohne `id` (z. B. eine noch offene alte Seite) ginge der Bezug verloren
    edit(api, o, [{k: v for k, v in x.items() if k != "id"} for x in as_input(o)], code=409)

    # Kürzen auf das Gelieferte und nicht Geliefertes löschen geht, neue Positionen auch
    rest = [x for x in as_input(o, TShirt=4) if x["name"] != "Aufkleber"]
    o = edit(api, o, rest)
    assert o["delivery_state"] == "full"
    o = edit(api, o, [*as_input(o), {"kind": "free", "name": "Nachtrag", "unit_price_gross": 1}])
    assert o["delivery_state"] == "partial"
    # nach einem Storno ist die Position wieder frei, der Beleg behält seinen Inhalt
    o = cancel(api, o, notes(o)[0])
    o = edit(api, o, [x for x in as_input(o) if x["kind"] != "item"])
    assert notes(o)[0]["lines"][0]["name"] == "T-Shirt Basic"


def test_erledigt_mit_offenem_rest(api):
    p = party(api)
    o = deliver(api, shirts(api, p), ("T-Shirt", 2))
    assert "Rest" in status(api, o, "done", code=409)["detail"]
    done = status(api, o, "done", rest="dropped")
    assert done["rest"] == "dropped"
    opened = status(api, o, "in_progress")
    assert opened["rest"] is None and opened["delivery_state"] == "partial"
    done = status(api, o, "done", rest="delivered")
    assert done["rest"] == "delivered"
    # ohne Lieferschein und bei voller Lieferung wird nicht gefragt
    assert status(api, shirts(api, p), "done", rest="dropped")["rest"] is None
    assert status(api, deliver(api, shirts(api, p)), "done")["rest"] is None


def test_offene_enden_und_belegfluss(api):
    p = party(api)
    o = deliver(api, shirts(api, p), ("T-Shirt", 2))
    shirts(api, p)  # nichts geliefert
    deliver(api, shirts(api, p))  # alles geliefert

    def rest() -> list[str]:
        r = api.get("/api/flow/open-ends", params={"since": "2020-01-01"})
        assert r.status_code == 200, r.text
        groups = {g["key"]: g for g in r.json()["groups"]}
        return [d["id"] for d in groups.get("auftraege.rest", {"docs": []})["docs"]]

    def step() -> dict:
        r = api.get(f"/api/flow/auftraege.order/{o['id']}")
        return next(s for s in r.json()["steps"] if s["label"] == "Lieferschein")

    assert rest() == [o["id"]]
    assert (step()["number"], step()["state"]) == (f"{o['number']}-1", "Rest offen")
    o = deliver(api, o)
    assert rest() == [] and (step()["state"], step()["more"]) == ("Erstellt", 1)
    for note in notes(o):
        o = cancel(api, o, note)
    assert step()["action"]["label"] == "Lieferschein erstellen"


def test_belege_eines_kunden(api):
    p = party(api)
    o = deliver(api, shirts(api, p), ("T-Shirt", 2))
    o = deliver(api, o, ("T-Shirt", 1))
    o = deliver(api, o, ("T-Shirt", 1))
    cancel(api, o, notes(o)[0])
    docs = api.get(f"/api/parties/{p['id']}/documents").json()
    numbers = {d["number"] for d in docs if d["kind"] == "auftraege.delivery_note"}
    assert numbers == {f"{o['number']}-1", f"{o['number']}-2"}  # stornierte nicht


def test_ruecknahme_mit_negativer_menge(api):
    lines = [
        {"kind": "free", "name": "Schild", "quantity": 1, "unit_price_gross": 50},
        {"kind": "free", "name": "Rücknahme", "quantity": -2, "unit_price_gross": 10},
    ]
    o = confirmed(api, party(api), lines=lines)
    deliver(api, o, ("Rücknahme", 1), code=422)
    o = deliver(api, o, ("Schild", 1), ("Rücknahme", -1))
    assert o["delivery_state"] == "partial"
    assert deliver(api, o)["delivery_state"] == "full"


def test_alter_lieferschein_gilt_fuer_den_ganzen_auftrag(api, db_url):
    p = party(api)
    o = deliver(api, shirts(api, p))
    make_legacy(db_url, o)
    o = api.get(f"{ORDERS}/{o['id']}").json()
    assert o["delivery_state"] == "legacy" and o["changed_since_confirmation"] is False
    deliver(api, o, ("T-Shirt", 1), code=409)
    cancel(api, o, notes(o)[0], code=409)
    # Positionen bleiben frei änderbar, danach entsteht wie bisher eine neue Fassung
    o = edit(api, o, as_input(o, TShirt=1))
    o = deliver(api, o)
    assert [(d["revision"], d["number"]) for d in notes(o)] == [(2, None), (1, None)]
    assert len(notes(deliver(api, o))) == 2  # unverändert
    assert status(api, o, "done")["rest"] is None
    r = api.get("/api/flow/open-ends", params={"since": "2020-01-01"}).json()
    assert "auftraege.rest" not in {g["key"] for g in r["groups"]}


def test_entwurf_hat_keinen_lieferschein(api):
    o = order(api, party(api))
    deliver(api, o, code=409)
    r = api.post(f"{ORDERS}/{o['id']}/delivery-preview", json={"kind": "delivery_note"})
    assert r.status_code == 200 and r.content.startswith(b"%PDF-")


@pytest.mark.parametrize("path", ["documents", "delivery-preview"])
def test_unbekannte_position(api, path):
    o, other = confirmed(api, party(api)), confirmed(api, party(api))
    body = {"kind": "delivery_note", "lines": [{"line_id": other["lines"][0]["id"], "quantity": 1}]}
    assert api.post(f"{ORDERS}/{o['id']}/{path}", json=body).status_code == 422
