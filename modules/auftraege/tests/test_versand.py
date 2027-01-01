"""Versand (0.89): Versandarten, Sendungen je Lieferschein, Label, Versandmail, Übersicht."""

import pytest
from auvo_erp.testing import CSRF, add_user, assign_role, login, make_app
from fastapi.testclient import TestClient
from test_auftraege import mail_account, party, sql
from test_datenschutz import access
from test_teillieferung import ORDERS, cancel, deliver, notes, shirts

A = "/api/auftraege"
PDF = b"%PDF-1.4 Label"


def methods(api, **params) -> dict:
    r = api.get(f"{A}/shipping-methods", params=params)
    assert r.status_code == 200, r.text
    return {m["name"]: m for m in r.json()}


@pytest.fixture
def o(api):
    """Auftrag mit einem Lieferschein."""
    return deliver(api, shirts(api), ("T-Shirt", 2))


def ship(api, o, name="Päckchen M", code=201, **values) -> dict:
    body = {"document_id": notes(o)[0]["id"], "method_id": methods(api)[name]["id"]} | values
    r = api.post(f"{ORDERS}/{o['id']}/shipments", json=body)
    assert r.status_code == code, r.text
    return r.json()


def test_versandarten(api):
    found = methods(api)
    assert list(found) == [
        "Warensendung",
        "Päckchen S",
        "Päckchen M",
        "Paket bis 2 kg",
        "Paket bis 5 kg",
        "Paket bis 10 kg",
        "Abholung durch den Kunden",
    ]
    assert found["Päckchen S"]["price"] == "4.49" and found["Abholung durch den Kunden"]["pickup"]
    assert len(methods(api)) == 7  # nicht noch einmal angelegt

    url = f"{A}/shipping-methods"
    data = {"name": "GLS Paket S", "carrier": "GLS", "tracking_url": "https://gls.example/{nummer}"}
    r = api.post(url, json=data)
    assert r.status_code == 201, r.text
    for bad in ("http://gls.example/{nummer}", "https://gls.example/", "javascript:{nummer}"):
        assert api.post(url, json=data | {"tracking_url": bad}).status_code == 422, bad
    one = f"{url}/{r.json()['id']}"
    assert api.patch(one, json={"price": "3.89"}).json()["name"] == "GLS Paket S"
    assert api.patch(one, json={"name": None}).status_code == 422
    assert api.patch(one, json={"archived": True}).json()["archived_at"]
    assert "GLS Paket S" not in methods(api) and "GLS Paket S" in methods(api, archived=True)


def test_mehrere_pakete(api, o):
    first = ship(api, o, tracking_number="0034 0434 1610", weight="0.8", cost="5.19")
    assert first["address"][0] == "Brandt Logistik GmbH" and len(first["address"]) == 3
    data = ship(api, o, "Warensendung", shipped_on="2027-01-04")
    a, b = sorted(data["items"], key=lambda s: s["method_name"])
    assert a["tracking_number"] == "003404341610" and a["tracking_url"].endswith("=003404341610")
    assert a["document_number"] == notes(o)[0]["number"]
    assert b["tracking_url"] is None and b["shipped_on"] == "2027-01-04"

    r = api.patch(f"{A}/shipments/{b['id']}", json={"tracking_number": "X/1", "note": "Rest"})
    b = next(s for s in r.json()["items"] if s["id"] == b["id"])
    assert b["tracking_number"] == "X/1" and b["tracking_url"] is None  # Warensendung
    other = methods(api)["Päckchen S"]["id"]
    r = api.patch(f"{A}/shipments/{b['id']}", json={"method_id": other})
    b = next(s for s in r.json()["items"] if s["id"] == b["id"])
    assert b["method_name"] == "Päckchen S" and b["tracking_url"].endswith("=X%2F1")
    assert api.patch(f"{A}/shipments/{b['id']}", json={"shipped_on": None}).status_code == 422

    # Auftrag über die Sendungsnummer finden
    hits = api.get(f"{ORDERS}", params={"q": "0034 0434"}).json()["items"]
    assert [x["id"] for x in hits] == [o["id"]]
    r = api.delete(f"{A}/shipments/{b['id']}")
    assert [s["id"] for s in r.json()["items"]] == [a["id"]]


def test_nur_mit_gueltigem_lieferschein(api, o):
    confirmation = next(d for d in o["documents"] if d["kind"] == "confirmation")
    ship(api, o, document_id=confirmation["id"], code=404)
    fremd = deliver(api, shirts(api, party(api)))
    ship(api, o, document_id=notes(fremd)[0]["id"], code=404)

    sent = ship(api, o)["items"][0]
    cancel(api, o, notes(o)[0])
    [left] = api.get(f"{ORDERS}/{o['id']}/shipments").json()["items"]
    assert left["id"] == sent["id"] and left["document_cancelled"]
    ship(api, o, code=409)


def test_label(api, o, db_url):
    s = ship(api, o)["items"][0]
    url = f"{A}/shipments/{s['id']}/label"
    assert api.get(url).status_code == 404
    assert api.put(url, files={"file": ("x.png", b"\x89PNG", "image/png")}).status_code == 422
    for content in (PDF, PDF + b" neu"):
        r = api.put(url, files={"file": ("dhl.pdf", content, "application/pdf")})
        assert r.status_code == 200 and r.json()["items"][0]["has_label"], r.text
    r = api.get(url)
    assert r.content == PDF + b" neu" and "attachment" in r.headers["content-disposition"]
    count = "SELECT count(*) FROM files WHERE filename LIKE 'Label%'"
    assert sql(db_url, count)[0][0] == 1  # das ersetzte ist weg
    [item] = access(api, {"id": o["party_id"]}, "Aufträge")
    assert "Päckchen M" in str(item) and "Label_" in str(item)
    assert api.delete(f"{A}/shipments/{s['id']}").status_code == 200
    assert sql(db_url, count)[0][0] == 0


def test_versandmail(api, o, db_url):
    a = ship(api, o, tracking_number="111")["items"][0]
    ship(api, o, tracking_number="222")
    url = f"{ORDERS}/{o['id']}/shipments/mail"
    body = {
        "to": ["kim@example.com"],
        "subject": "Unterwegs",
        "body": "Nummer 111",
        "shipment_ids": [a["id"]],
        "attach_delivery_note": True,
    }
    r = api.post(url, json=body)
    assert r.status_code == 422 and "Mailkonto" in r.json()["detail"]
    mail_account(api)
    r = api.post(url, json=body)
    assert r.status_code == 200, r.text
    assert [bool(s["sent_at"]) for s in r.json()["items"]] == [True, False]
    [mail] = sql(db_url, "SELECT * FROM mail_outbox WHERE subject = 'Unterwegs'")
    assert "Nummer 111" in str(mail) and "kim@example.com" in str(mail.to_addrs)
    log = api.get("/api/audit", params={"entity_type": "auftraege.order", "entity_id": o["id"]})
    assert "auftraege.shipment.sent" in [e["action"] for e in log.json()["items"]]

    fremd = deliver(api, shirts(api, party(api)))
    other = ship(api, fremd)["items"][0]
    assert api.post(url, json=body | {"shipment_ids": [other["id"]]}).status_code == 404
    cancel(api, o, notes(o)[0])
    assert api.post(url, json=body).status_code == 409


def test_uebersicht(api, o):
    ship(api, o, tracking_number="4711", cost="5.19", shipped_on="2027-01-04")
    ship(api, o, cost="3.10", shipped_on="2027-01-20")
    ship(api, o, "Abholung durch den Kunden", shipped_on="2027-01-21")
    ship(api, o, cost="7.69", shipped_on="2027-02-01")
    data = api.get(f"{A}/shipments").json()
    assert data["total"] == 4 and data["items"][0]["shipped_on"] == "2027-02-01"
    assert data["items"][0]["order_number"] == o["number"]
    assert data["items"][0]["party_name"] == "Brandt Logistik GmbH"
    # Abholungen sind keine Pakete
    assert data["months"] == [
        {"month": "2027-02", "count": 1, "cost": "7.69"},
        {"month": "2027-01", "count": 2, "cost": "8.29"},
    ]
    for params, count in (
        ({"q": "47 11"}, 1),
        ({"q": "Brandt"}, 4),
        ({"q": o["number"]}, 4),
        ({"q": "nichts"}, 0),
        ({"shipped_from": "2027-01-20", "shipped_to": "2027-01-31"}, 2),
        ({"limit": 1}, 4),
    ):
        assert api.get(f"{A}/shipments", params=params).json()["total"] == count, params


def test_rechte(api, o, db_url, tenant_id, module_candidates):
    s = ship(api, o)["items"][0]
    user = add_user(db_url, tenant_id, "lesen@example.com")
    assign_role(db_url, tenant_id, user, "readonly")
    with TestClient(make_app(db_url, module_candidates), headers=CSRF) as reader:
        login(reader, "lesen@example.com")
        assert reader.get(f"{ORDERS}/{o['id']}/shipments").status_code == 200
        ship_body = {"document_id": s["document_id"], "method_id": s["method_id"]}
        for r in (
            reader.post(f"{ORDERS}/{o['id']}/shipments", json=ship_body),
            reader.patch(f"{A}/shipments/{s['id']}", json={"note": "x"}),
            reader.delete(f"{A}/shipments/{s['id']}"),
            reader.post(f"{A}/shipping-methods", json={"name": "x"}),
        ):
            assert r.status_code == 403
