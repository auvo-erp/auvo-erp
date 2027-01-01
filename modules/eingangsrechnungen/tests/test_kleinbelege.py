"""Kleinbelege (0.66): Kassenbon mit Foto erfassen, prüfen, buchen; nie „zu zahlen“."""

import json
from datetime import timedelta

import pytest
from auvo_erp.testing import CSRF, add_user, assign_role, login, make_app
from fastapi.testclient import TestClient
from test_eingangsrechnungen import BASE, TODAY, draft, sql

from auvo_erp_eingangsrechnungen import EingangsrechnungenModul

ROOT = "/api/eingangsrechnungen"
JPEG = b"\xff\xd8\xff\xe0 Kassenbon"


def receipt(api, photo: bytes = JPEG, **values):
    data = {
        "supplier": "Baumarkt Muster",
        "day": str(TODAY),
        "category": "werkzeug",
        "paid_with": "cash",
        "amounts": [{"tax_rate": 19, "gross": "11.90"}],
    } | values
    return api.post(
        f"{ROOT}/receipts",
        data={"data": json.dumps(data)},
        files={"file": ("bon.jpg", photo, "image/jpeg")},
    )


def saved(api, photo: bytes = JPEG, **values) -> dict:
    r = receipt(api, photo, **values)
    assert r.status_code == 201, r.text
    return r.json()


def listed(api, status: str) -> set[str]:
    r = api.get(BASE, params={"status": status})
    assert r.status_code == 200, r.text
    return {x["id"] for x in r.json()["items"]}


def test_bar_erfassen_pruefen_buchen(api):
    inv = saved(
        api,
        amounts=[{"tax_rate": 19, "gross": "11.90"}, {"tax_rate": 7, "gross": "10.70"}],
        notes="für die Presse",
    )
    assert (inv["status"], inv["paid_with"], inv["prices_gross"]) == ("draft", "cash", True)
    assert (inv["total_gross"], inv["total_net"], inv["total_vat"]) == ("22.60", "20.00", "2.60")
    assert [ln["name"] for ln in inv["lines"]] == ["Werkzeug und Kleingeräte"] * 2
    assert inv["errors"] == [] and inv["warnings"] == []

    [d] = api.get(f"{ROOT}/receipts/drafts").json()
    assert (d["id"], d["supplier"], d["notes"]) == (inv["id"], "Baumarkt Muster", "für die Presse")
    assert d["file"]["content_type"] == "image/jpeg" and d["errors"] == []

    r = api.post(f"{ROOT}/receipts/book", json={"ids": [inv["id"], inv["id"]]})
    assert r.status_code == 200 and r.json() == {"booked": 1, "failed": [], "notices": []}
    done = api.get(f"{BASE}/{inv['id']}").json()
    assert done["status"] == "paid" and done["due_date"] is None
    assert [(p["method"], p["amount"], p["paid_on"]) for p in done["payments"]] == [
        ("cash", "22.60", str(TODAY))
    ]
    assert api.get(f"{ROOT}/receipts/drafts").json() == []


def test_karte_bleibt_offen_aber_nie_zu_zahlen(api, db_url):
    old = str(TODAY - timedelta(days=3))
    inv = saved(api, paid_with="card", day=old)
    r = api.post(f"{BASE}/{inv['id']}/book")
    assert r.status_code == 200, r.text
    done = r.json()
    assert (done["status"], done["payments"], done["overdue"]) == ("open", [], False)

    assert listed(api, "receipt") == {inv["id"]} == listed(api, "awaiting")
    assert listed(api, "open") == listed(api, "overdue") == set()
    assert api.get(BASE).json()["open_total"] in ("0", "0.00")
    dash = api.get(f"{ROOT}/dashboard").json()
    assert dash["open_count"] == dash["overdue_count"] == 0 and dash["items"] == []
    assert api.get(f"{ROOT}/transfers/open").json() == []
    r = api.post(
        f"{ROOT}/transfers/preview",
        json={"items": [{"invoice_id": inv["id"]}]},
    )
    assert r.status_code == 409 and "schon bezahlt" in r.json()["detail"]
    # nach dem Buchen unveränderbar
    assert api.patch(f"{BASE}/{inv['id']}", json={"paid_with": "cash"}).status_code == 409


def test_zahlart_im_entwurf_aendern(api):
    inv = saved(api, paid_with="card")
    r = api.patch(f"{BASE}/{inv['id']}", json={"paid_with": "cash"})
    assert r.status_code == 200 and r.json()["paid_with"] == "cash"
    assert r.json()["total_gross"] == "11.90"
    assert api.post(f"{BASE}/{inv['id']}/book").json()["status"] == "paid"


def test_doppelte(api):
    first = saved(api)
    r = receipt(api)
    assert r.status_code == 409 and "gehört schon zu" in r.json()["detail"]
    assert len(api.get(f"{ROOT}/receipts/drafts").json()) == 1  # nichts Halbes gespeichert

    params = {"supplier": " baumarkt MUSTER ", "day": str(TODAY), "gross": "11.90"}
    found = api.get(f"{ROOT}/receipts/duplicates", params=params).json()
    assert [x["id"] for x in found] == [first["id"]]
    params["gross"] = "11.91"
    assert api.get(f"{ROOT}/receipts/duplicates", params=params).json() == []
    second = saved(api, JPEG + b"2")
    assert "vielleicht doppelt" in second["warnings"][0]


@pytest.mark.parametrize(
    "values",
    [
        {"supplier": " "},
        {"day": str(TODAY + timedelta(days=5))},
        {"category": "tanken"},
        {"paid_with": "transfer"},
        {"amounts": []},
        {"amounts": [{"tax_rate": 19, "gross": 0}]},
        {"amounts": [{"tax_rate": 19, "gross": 1}, {"tax_rate": "19.00", "gross": 2}]},
    ],
)
def test_ungueltige_angaben(api, values):
    r = receipt(api, **values)
    assert r.status_code == 422, r.text
    assert r.json()["detail"][0]["loc"][1] == next(iter(values))


def test_ungueltige_datei(api):
    r = receipt(api, b"\x00\x00\x00\x18ftypheic")
    assert r.status_code == 422 and r.json()["detail"][0]["loc"] == ["body", "file"]
    assert api.get(f"{ROOT}/receipts/drafts").json() == []


def test_haendler_merkt_sich_die_kategorie(api):
    saved(api)
    saved(api, JPEG + b"2", supplier="baumarkt muster", category="reinigung")
    data = api.get(f"{ROOT}/receipts/options").json()
    assert data["suppliers"] == [{"name": "baumarkt muster", "category": "reinigung"}]
    assert "tanken" not in {c["key"] for c in data["categories"]}


def test_hinweis_ueber_250_euro(api):
    inv = saved(api, amounts=[{"tax_rate": 19, "gross": "250.01"}])
    assert "vollständige Rechnung" in inv["warnings"][0] and inv["errors"] == []


def test_buchen_meldet_fehler_je_beleg(api):
    good = saved(api)
    bad = saved(api, JPEG + b"2", supplier="Kiosk")
    normal = draft(api, None, supplier_name="Normal")
    api.patch(f"{BASE}/{bad['id']}", json={"invoice_date": None})
    r = api.post(f"{ROOT}/receipts/book", json={"ids": [bad["id"], normal["id"], good["id"]]})
    out = r.json()
    assert out["booked"] == 1
    assert [f["id"] for f in out["failed"]] == [bad["id"], normal["id"]]
    assert out["failed"][0]["supplier"] == "Kiosk" and "datum" in out["failed"][0]["message"]
    assert api.get(f"{BASE}/{good['id']}").json()["status"] == "paid"


def test_bar_buchen_braucht_zahlungsrecht(api, db_url, tenant_id):
    inv = saved(api)
    card = saved(api, JPEG + b"2", paid_with="card", supplier="Kiosk")
    user = add_user(db_url, tenant_id, "buero@example.com", name="Büro")
    sql(
        db_url,
        "WITH r AS (INSERT INTO roles (id, key, name, description, is_system) "
        "VALUES (gen_random_uuid(), 'einkauf', 'Einkauf', '', false) RETURNING id) "
        "INSERT INTO role_permissions (role_id, permission) "
        "SELECT r.id, p FROM r, unnest(ARRAY['eingangsrechnungen.read', "
        "'eingangsrechnungen.write']) p",
    )
    assign_role(db_url, tenant_id, user, "einkauf")
    candidates = [("eingangsrechnungen", lambda: EingangsrechnungenModul)]
    with TestClient(make_app(db_url, candidates), headers=CSRF) as c:
        login(c, "buero@example.com")
        assert receipt(c, JPEG + b"3", supplier="Post").status_code == 201
        assert c.post(f"{BASE}/{inv['id']}/book").status_code == 403
        out = c.post(f"{ROOT}/receipts/book", json={"ids": [inv["id"], card["id"]]}).json()
        assert out["booked"] == 1 and "Recht" in out["failed"][0]["message"]
    assert api.get(f"{BASE}/{inv['id']}").json()["status"] == "draft"
