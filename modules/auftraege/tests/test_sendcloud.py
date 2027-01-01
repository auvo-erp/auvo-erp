"""Labels über Sendcloud (0.90) gegen eine nachgebildete Schnittstelle: Zugang, Versandarten,
Preis, Kauf, Kauf ohne Antwort, Storno, Rechte. Es geht nie eine Anfrage ins Netz."""

import base64
import json
from datetime import timedelta

import pytest
from auvo_erp.testing import CSRF, add_user, assign_role, login, make_app
from fastapi.testclient import TestClient
from test_auftraege import COMPANY, mail_account, sql
from test_teillieferung import ORDERS, notes
from test_versand import A, methods, o  # noqa: F401 – Fixture

from auvo_erp_auftraege import labels, sendcloud
from auvo_erp_auftraege.labels import parse_recipient, split_street

PDF = b"%PDF-1.4 Label von DHL"
KLEIN = "dhl_de:warenpost/kg=0-1"
KEYS = {"public_key": "oeffentlich", "secret_key": "streng-geheim"}
TO = {"name": "Kim Brandt", "street": "Hafenstraße 3a", "postal_code": "20457", "city": "Hamburg"}


def option(code: str, name: str, price: str | None = None, **values) -> dict:
    out = {
        "code": code,
        "name": name,
        "carrier": {"code": "dhl_de", "name": "DHL"},
        "contract": {"id": 7, "name": "Sendcloud"},
        "weight": {"max": {"value": "1.001", "unit": "kg"}},
        "max_dimensions": {"length": "35.0", "width": "25", "height": "8", "unit": "cm"},
        "functionalities": {"returns": False, "insurance": 20},
        "requirements": {"fields": [], "is_service_point_required": False},
        "quotes": None,
    }
    if price:
        total = {"value": price, "currency": "EUR"}
        out["quotes"] = [{"price": {"total": total, "converted_price": None}}]
    return out | values


class Fake:
    """Sendcloud mit einem Konto; merkt sich Anfragen und gekaufte Sendungen."""

    def __init__(self):
        self.calls: list[tuple[str, str, dict | None]] = []
        self.shipments: dict[str, dict] = {}  # nach eigener Kennung
        self.price = "4.17"
        self.needs: list[str] = []
        self.buy = "ok"
        self.cancel = (200, {"data": {"status": "cancelled", "message": ""}})
        self.with_label = True

    def bought(self) -> list[dict]:
        return [c[2] for c in self.calls if c[1] == "/shipments/announce"]

    def shipment(self, reference: str) -> dict:
        n = len(self.shipments) + 1
        return {
            "id": f"sc-{n}",
            "external_reference_id": reference,
            "errors": [],
            "parcels": [
                {
                    "id": 500 + n,
                    "status": {"code": "READY_TO_SEND", "message": ""},
                    "tracking_number": f"0034{n}",
                    "tracking_url": f"https://tracking.example/{n}",
                }
            ],
        }

    def __call__(self, method, url, headers, body=None):
        assert url.startswith("https://panel.sendcloud.sc/api/v3/")
        path = url.removeprefix(sendcloud.API)
        data = json.loads(body) if body else None
        self.calls.append((method, path, data))
        user = base64.b64decode(headers["Authorization"].removeprefix("Basic ")).decode()
        if user != "oeffentlich:streng-geheim":
            return 401, b'{"errors": []}'
        code, answer = self.answer(method, path, data)
        return code, answer if isinstance(answer, bytes) else json.dumps(answer).encode()

    def answer(self, method, path, data):
        if path == "/shipping-options":
            if "shipping_option_code" not in data:
                hidden = {"requirements": {"fields": [], "is_service_point_required": True}}
                back = {"functionalities": {"returns": True}}
                return 200, {
                    "data": [
                        option(KLEIN, "DHL Kleinpaket 0-1kg"),
                        option(sendcloud.TEST_CODE, "Unstamped letter", contract=None),
                        option("dhl_de:shop", "Abholstelle", **hidden),
                        option("dhl_de:retoure", "Retoure", **back),
                    ]
                }
            needs = {"requirements": {"fields": self.needs}}
            return 200, {"data": [option(data["shipping_option_code"], "x", self.price, **needs)]}
        if path == "/shipments/announce":
            if self.buy == "rejected":
                error = {"detail": "Ungültig", "source": {"pointer": "/to_address/postal_code"}}
                return 400, {"errors": [error]}
            row = self.shipment(data["external_reference_id"])
            if self.buy == "carrier":
                row["parcels"][0] |= {"status": {"code": "ANNOUNCEMENT_FAILED"}}
                row["parcels"][0]["tracking_number"] = None
                row["errors"] = [{"code": "parcel_announcement_error", "detail": "DHL sagt nein"}]
                return 201, {"data": row}
            if self.buy != "lost":  # „lost“: nie angekommen
                self.shipments[data["external_reference_id"]] = row
            if self.buy in ("lost", "unanswered"):
                raise sendcloud.Uncertain("keine Antwort")
            first = dict(row["parcels"][0])
            if self.with_label:
                first["label_file"] = base64.b64encode(PDF).decode()
            return 201, {"data": row | {"parcels": [first]}}
        if path.startswith("/shipments?external_reference_id="):
            row = self.shipments.get(path.partition("=")[2])
            return 200, {"data": [row] if row else []}
        if path.endswith("/cancel"):
            return self.cancel
        if path.endswith("/documents/label"):
            return 200, PDF
        raise AssertionError(path)


@pytest.fixture
def cloud(monkeypatch):
    fake = Fake()
    monkeypatch.setattr(sendcloud, "_request", fake)
    return fake


@pytest.fixture
def connected(api, cloud):
    assert api.put("/api/company", json=COMPANY).status_code == 200
    r = api.put(f"{A}/sendcloud/account", json=KEYS)
    assert r.status_code == 200, r.text
    wanted = [{"code": KLEIN, "contract_id": 7}]
    r = api.post(f"{A}/sendcloud/options", json={"options": wanted})
    assert r.status_code == 201, r.text
    cloud.calls.clear()
    return cloud


def body(api, o, **values) -> dict:  # noqa: F811
    method = next(m for m in methods(api).values() if m["option_code"] == KLEIN)
    base = {"document_id": notes(o)[0]["id"], "method_id": method["id"], "recipient": TO}
    return base | {"weight": "0.8"} | values


def quote(api, o, code=200, **values) -> dict:  # noqa: F811
    r = api.post(f"{ORDERS}/{o['id']}/shipments/quote", json=body(api, o, **values))
    assert r.status_code == code, r.text
    return r.json()


def buy(api, o, code=200, q=None, **values) -> dict:  # noqa: F811
    q = q or quote(api, o, **values)
    data = body(api, o, **values) | {"purchase_id": q["purchase_id"], "price": q["price"]}
    r = api.post(f"{ORDERS}/{o['id']}/shipments/label", json=data)
    assert r.status_code == code, r.text
    return r.json()


def action(api, shipment: dict, what: str, code: int = 200) -> dict:
    r = api.post(f"{A}/shipments/{shipment['id']}/label/{what}")
    assert r.status_code == code, r.text
    return r.json()


def test_zugang(api, cloud, db_url):
    url = f"{A}/sendcloud/account"
    assert api.get(url).json() == {"connected": False, "public_key": None}
    assert api.get(f"{A}/sendcloud/options").status_code == 409
    assert "Firmendaten" in api.put(url, json=KEYS).json()["detail"]
    assert api.put("/api/company", json=COMPANY).status_code == 200
    r = api.put(url, json=KEYS | {"secret_key": "falsch"})
    assert r.status_code == 409 and "Schlüssel" in r.json()["detail"]
    assert not api.get(url).json()["connected"]  # nichts Ungeprüftes speichern
    r = api.put(url, json=KEYS)
    assert r.json() == {"connected": True, "public_key": "oeffentlich"}

    stored = sql(db_url, "SELECT * FROM auftraege_carrier_accounts")
    log = sql(db_url, "SELECT * FROM audit_log")
    assert len(stored) == 1 and "streng-geheim" not in f"{stored} {log}"
    assert api.delete(url).status_code == 204
    assert not api.get(url).json()["connected"]


def test_versandarten_uebernehmen(api, connected):
    found = api.get(f"{A}/sendcloud/options").json()
    # ohne Abholstellen und Retouren; das Testlabel ist gekennzeichnet
    assert [(x["code"], x["test"], x["added"]) for x in found] == [
        (KLEIN, False, True),
        (sendcloud.TEST_CODE, True, False),
    ]
    m = methods(api)["DHL Kleinpaket 0-1kg"]
    assert (m["carrier"], m["max_weight"], m["dimensions"]) == ("DHL", "1.000", "35 × 25 × 8 cm")
    assert m["liability"] == "20.00" and "{nummer}" in m["tracking_url"]
    before = len(methods(api))
    again = {"options": [{"code": KLEIN, "contract_id": 7}]}
    assert api.post(f"{A}/sendcloud/options", json=again).status_code == 201
    assert len(methods(api)) == before
    unknown = {"options": [{"code": "gibt:es-nicht"}]}
    assert api.post(f"{A}/sendcloud/options", json=unknown).status_code == 404


def test_kauf(api, o, connected, db_url):  # noqa: F811
    q = quote(api, o)
    assert (q["price"], q["price_gross"]) == ("4.17", "4.96")
    assert connected.bought() == []  # der Preis kostet nichts
    [s] = buy(api, o, q=q, note="Zerbrechlich")["items"]
    assert s["label_state"] == "bought" and s["has_label"] and s["cost"] == "4.17"
    assert s["tracking_number"] == "00341" and s["tracking_url"].endswith("piececode=00341")
    assert api.get(f"{A}/shipments/{s['id']}/label").content == PDF

    [sent] = connected.bought()
    assert sent["to_address"] == {
        "name": "Kim Brandt",
        "address_line_1": "Hafenstraße",
        "house_number": "3a",
        "postal_code": "20457",
        "city": "Hamburg",
        "country_code": "DE",
    }
    assert sent["ship_with"]["properties"] == {"shipping_option_code": KLEIN, "contract_id": 7}
    assert sent["order_number"] == o["number"] and sent["external_reference_id"] == s["id"]
    assert "Zerbrechlich" not in str(sent)

    # doppelter Klick kauft nicht noch einmal
    assert "schon gekauft" in buy(api, o, 409, q=q)["detail"]
    assert len(connected.bought()) == 1
    # das gekaufte Label liegt fest, Notiz und Datum nicht
    url = f"{A}/shipments/{s['id']}"
    assert api.patch(url, json={"tracking_number": "1"}).status_code == 409
    assert api.patch(url, json={"note": "neu"}).status_code == 200
    assert api.delete(url).status_code == 409
    file = {"file": ("x.pdf", PDF, "application/pdf")}
    assert api.put(f"{url}/label", files=file).status_code == 409
    log = str(sql(db_url, "SELECT summary FROM audit_log WHERE action LIKE 'auftraege.shipment%'"))
    assert "Label über Sendcloud gekauft" in log


def test_kleinunternehmer_zahlt_brutto(api, o, connected):  # noqa: F811
    assert api.put("/api/company", json=COMPANY | {"small_business": True}).status_code == 200
    assert buy(api, o)["items"][0]["cost"] == "4.96"


def test_preis_und_pflichtangaben(api, o, connected):  # noqa: F811
    q = quote(api, o)
    connected.price = "4.50"
    assert "4,50" in buy(api, o, 409, q=q)["detail"]
    connected.needs = ["to_email", "length", "width", "height"]
    q = quote(api, o)
    assert q["needs"] == connected.needs
    r = buy(api, o, 422, q=q)
    assert {tuple(e["loc"]) for e in r["detail"]} == {
        ("body", "recipient", "email"),
        ("body", "length"),
        ("body", "width"),
        ("body", "height"),
    }
    assert connected.bought() == []
    size = {"length": 30, "width": 20, "height": "7.5"}
    full = {"recipient": TO | {"email": "kim@example.com", "phone": "040 1"}, **size}
    assert buy(api, o, q=q, **full)["items"][0]["has_label"]
    [sent] = connected.bought()
    assert sent["to_address"]["email"] == "kim@example.com"
    assert "phone_number" not in sent["to_address"]  # nicht verlangt, also nicht übermittelt
    assert sent["parcels"][0]["dimensions"]["height"] == "7.5"


@pytest.mark.parametrize(
    ("how", "text"), [("rejected", "PLZ: Ungültig"), ("carrier", "DHL sagt nein")]
)
def test_abgelehnt(api, o, connected, how, text):  # noqa: F811
    connected.buy = how
    assert text in buy(api, o, 409)["detail"]
    assert api.get(f"{ORDERS}/{o['id']}/shipments").json()["items"] == []


def test_kauf_ohne_antwort(api, o, connected):  # noqa: F811
    connected.buy = "unanswered"
    [s] = buy(api, o)["items"]
    assert s["label_state"] == "pending" and not s["has_label"]
    assert api.delete(f"{A}/shipments/{s['id']}").status_code == 409
    assert api.delete(f"{A}/sendcloud/account").status_code == 409
    assert api.get(f"{A}/shipments").json()["months"] == []
    # Nachsehen findet den Kauf und lädt das Label nach, ohne neu zu kaufen
    [s] = action(api, s, "check")["items"]
    assert s["label_state"] == "bought" and s["has_label"] and s["tracking_number"] == "00341"
    assert len(connected.bought()) == 1


def test_kauf_nie_angekommen(api, o, connected, monkeypatch):  # noqa: F811
    connected.buy = "lost"
    [s] = buy(api, o)["items"]
    # gleich danach kann die Anfrage noch unterwegs sein
    assert "zwei Minuten" in action(api, s, "check", 409)["detail"]
    monkeypatch.setattr(labels, "WAIT", timedelta(0))
    assert action(api, s, "check")["items"] == []


def test_label_fehlt_in_der_antwort(api, o, connected):  # noqa: F811
    connected.with_label = False
    assert buy(api, o)["items"][0]["has_label"]


def test_storno(api, o, connected):  # noqa: F811
    mail_account(api)
    [s] = buy(api, o)["items"]
    connected.cancel = (409, {"errors": [{"detail": "Zu spät"}]})
    assert "Zu spät" in action(api, s, "cancel", 409)["detail"]
    connected.cancel = (202, {"data": {"status": "queued", "message": ""}})
    assert action(api, s, "cancel")["items"][0]["label_state"] == "cancelling"
    mail = {"to": ["kim@example.com"], "subject": "x", "body": "y", "shipment_ids": [s["id"]]}
    assert api.post(f"{ORDERS}/{o['id']}/shipments/mail", json=mail).status_code == 409
    # später nachgesehen: durch
    connected.shipments[s["id"]]["parcels"][0]["status"]["code"] = "CANCELLED"
    assert action(api, s, "check")["items"][0]["label_state"] == "cancelled"
    assert api.get(f"{A}/shipments").json()["months"] == []
    assert api.delete(f"{A}/shipments/{s['id']}").json()["items"] == []


def test_rechte(api, o, connected, db_url, tenant_id, module_candidates):  # noqa: F811
    q = quote(api, o)
    data = body(api, o) | {"purchase_id": q["purchase_id"], "price": q["price"]}
    user = add_user(db_url, tenant_id, "lesen@example.com")
    assign_role(db_url, tenant_id, user, "readonly")
    with TestClient(make_app(db_url, module_candidates), headers=CSRF) as reader:
        login(reader, "lesen@example.com")
        for r in (
            reader.post(f"{ORDERS}/{o['id']}/shipments/label", json=data),
            reader.put(f"{A}/sendcloud/account", json=KEYS),
            reader.delete(f"{A}/sendcloud/account"),
        ):
            assert r.status_code == 403
    assert connected.bought() == []


def test_anschrift_deuten():
    def parse(*lines):
        r = parse_recipient(list(lines), None)
        return r and (r.name, r.contact, r.street, r.extra, r.postal_code, r.city)

    assert parse("Brandt GmbH", "Hafenstraße 3", "20457 Hamburg") == (
        "Brandt GmbH", None, "Hafenstraße 3", None, "20457", "Hamburg",
    )  # fmt: skip
    assert parse("Brandt GmbH", "Kim Brandt", "Weg 1", "Hinterhaus", "D-01067 Dresden", "DE") == (
        "Brandt GmbH", "Kim Brandt", "Weg 1", "Hinterhaus", "01067", "Dresden",
    )  # fmt: skip
    assert parse("Brandt GmbH", "Rue 1", "75001 Paris", "FR") is None
    assert parse("20457 Hamburg") is None
    assert split_street("Straße des 17. Juni 135 b")["house_number"] == "135 b"
    assert split_street("Weg 12-14") == {"address_line_1": "Weg", "house_number": "12-14"}
    assert split_street("Am Markt") == {"address_line_1": "Am Markt"}
