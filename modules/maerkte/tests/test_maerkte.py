"""Märkte über die API: Zugang, Verkäufe holen, Zuordnung, Rechte."""

import uuid
from decimal import Decimal

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from auvo_erp import core_api
from auvo_erp.testing import CSRF, add_user, login, make_app
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from auvo_erp_maerkte import models, pos  # noqa: F401 – Tabellen für den Vergleich

M = "/api/maerkte"
DAYS = {"date_from": "2026-10-02", "date_to": "2026-10-04"}


def ok(r, code=200):
    assert r.status_code == code, r.text
    return r.json() if r.content else None


def connect(api, fake):
    return ok(api.put(f"{M}/account", json={"client_id": "kunde-1", "key": fake.key}))


def market(api, **values) -> dict:
    return ok(api.post(f"{M}/markets", json={"name": "Herbstmarkt", **DAYS, **values}), 201)


def item(api, number, price="10.00", **values) -> str:
    body = {"number": number, "kind": "product", "name": f"Artikel {number}", "price_gross": price}
    return ok(api.post("/api/artikel/items", json=body | values), 201)["id"]


def product(cent, quantity="1", name="Tasse", **values) -> dict:
    return {"type": "PRODUCT", "name": name, "quantity": quantity, "unitPrice": cent} | values


def purchase(number, at, products, amount=None, kind="IZETTLE_CASH", **values) -> dict:
    total = sum(int(float(p["quantity"]) * p["unitPrice"]) for p in products)
    amount = total if amount is None else amount
    return {
        "purchaseUUID1": str(uuid.uuid5(uuid.NAMESPACE_URL, str(number))),
        "purchaseNumber": number,
        "globalPurchaseNumber": number,
        "timestamp": f"{at}.069+0000",
        "currency": "EUR",
        "amount": amount,
        "products": products,
        "payments": [{"uuid": str(uuid.uuid4()), "type": kind, "amount": amount}],
        "refund": amount < 0,
    } | values


def detail(api, m) -> dict:
    return ok(api.get(f"{M}/markets/{m['id']}"))


def test_migration_und_rls(db_url):
    engine = create_engine(db_url)
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), core_api.Base.metadata)
        rls = conn.execute(
            text(
                "SELECT bool_and(relrowsecurity AND relforcerowsecurity), count(*) FROM pg_class "
                "WHERE relname LIKE 'maerkte%' AND relkind = 'r'"
            )
        ).one()
    engine.dispose()
    assert [d for d in diff if "maerkte_" in repr(d)] == [], diff
    assert tuple(rls) == (True, 9)


# ---------- Zugang ----------


def test_zugang(api, fake, db_url):
    assert ok(api.get(f"{M}/account")) == {"connected": False, "client_id": None, "missing": None}
    r = api.put(f"{M}/account", json={"client_id": "kunde-1", "key": "falsch"})
    assert r.status_code == 409 and "Client-ID" in r.json()["detail"]
    assert "falsch" not in r.text
    assert ok(api.get(f"{M}/account"))["connected"] is False
    assert connect(api, fake)["missing"] == []
    fake.denied = {"finance.izettle.com"}
    r = api.post(f"{M}/account/test")
    assert ok(r)["missing"] == ["READ:FINANCE"] and fake.key not in r.text
    engine = create_engine(db_url)
    with engine.connect() as conn:
        stored = conn.execute(text("SELECT key_encrypted FROM maerkte_accounts")).scalars().all()
        log = conn.execute(text("SELECT string_agg(a::text, ' ') FROM audit_log a")).scalar()
    engine.dispose()
    assert all(fake.key not in s for s in [*stored, log or ""])
    ok(api.delete(f"{M}/account"), 204)
    assert api.post(f"{M}/account/test").status_code == 409


# ---------- Märkte ----------


def test_markt_anlegen(api):
    m = market(api, location="Festplatz", booth_fee="120.00")
    assert m["booth_fee"] == "120.00" and m["totals"]["count"] == 0
    r = api.post(f"{M}/markets", json={"name": "Zwei", **DAYS, "date_from": "2026-10-04"})
    assert r.status_code == 409 and "Herbstmarkt" in r.json()["detail"]
    r = api.post(f"{M}/markets", json={"name": "X", **DAYS, "date_to": "2026-10-01"})
    assert r.status_code == 422
    ok(api.put(f"{M}/markets/{m['id']}", json={"name": "Neu", **DAYS}))
    assert [x["name"] for x in ok(api.get(f"{M}/markets"))] == ["Neu"]
    ok(api.delete(f"{M}/markets/{m['id']}"), 204)
    assert api.get(f"{M}/markets/{m['id']}").status_code == 404


# ---------- Verkäufe holen ----------


def test_verkaeufe_holen(api, fake):
    cup = item(api, "T-1", ean="4006381333931")
    m = market(api)
    assert api.post(f"{M}/markets/{m['id']}/fetch").status_code == 409  # nicht verbunden
    connect(api, fake)
    fake.purchases = [
        # 1. Oktober 23:59 deutscher Zeit: vor dem Markt
        purchase(1, "2026-10-01T21:59:00", [product(500)]),
        purchase(2, "2026-10-01T22:00:00", [product(1000, sku="T-1")]),
        purchase(
            3,
            "2026-10-03T10:00:00",
            [product(1000, "2", barcode="4006381333931")],
            kind="IZETTLE_CARD",
        ),
        purchase(4, "2026-10-04T21:59:59", [product(350, name="Sonstiges", comment="Aufkleber")]),
        purchase(5, "2026-10-04T22:00:00", [product(700)]),
    ]
    assert ok(api.post(f"{M}/markets/{m['id']}/fetch")) == {"added": 3, "warning": None}
    d = detail(api, m)
    assert d["totals"] == {
        "count": 3, "refunds": 0, "amount": "33.50", "cash": "13.50", "card": "20.00",
        "other": "0.00",
    }  # fmt: skip
    assert [(x["day"], x["amount"]) for x in d["days"]] == [
        ("2026-10-02", "10.00"),
        ("2026-10-03", "20.00"),
        ("2026-10-04", "3.50"),
    ]
    lines = {s["number"]: s["lines"][0] for s in d["sales"]}
    assert lines[2]["item_id"] == lines[3]["item_id"] == cup
    assert (lines[4]["assignment"], lines[4]["comment"]) == ("open", "Aufkleber")
    assert d["open_lines"] == 1
    # noch einmal holen: nichts doppelt, Zuordnung von Hand bleibt
    ok(api.put(f"{M}/lines/{lines[2]['id']}/assignment", json={"assignment": "none"}))
    assert ok(api.post(f"{M}/markets/{m['id']}/fetch")) == {"added": 0, "warning": None}
    again = {s["number"]: s["lines"][0] for s in detail(api, m)["sales"]}
    assert again[2]["assignment"] == "none" and len(again) == 3
    # Tage mit Verkäufen lassen sich nicht weglassen
    r = api.put(f"{M}/markets/{m['id']}", json={"name": "X", **DAYS, "date_from": "2026-10-03"})
    assert r.status_code == 409


def test_erstattung_nach_dem_markt(api, fake):
    connect(api, fake)
    m = market(api)
    sold = purchase(1, "2026-10-03T10:00:00", [product(1000)], kind="IZETTLE_CARD")
    back = purchase(
        2, "2026-10-08T10:00:00", [product(1000, "-1")], kind="IZETTLE_CARD",
        refundsPurchaseUUID1=sold["purchaseUUID1"],
    )  # fmt: skip
    foreign = purchase(3, "2026-10-08T11:00:00", [product(900, "-1")], refundsPurchaseUUID1="x")
    fake.purchases = [sold, back, foreign]
    assert ok(api.post(f"{M}/markets/{m['id']}/fetch")) == {"added": 2, "warning": None}
    t = detail(api, m)["totals"]
    assert (t["count"], t["refunds"], t["amount"], t["card"]) == (1, 1, "0.00", "0.00")


def test_viele_seiten_und_fehler(api, fake, monkeypatch):
    connect(api, fake)
    m = market(api)
    monkeypatch.setattr(pos, "PAGE_SIZE", 2)
    fake.purchases = [purchase(i, f"2026-10-03T10:0{i}:00", [product(100)]) for i in range(5)]
    assert ok(api.post(f"{M}/markets/{m['id']}/fetch")) == {"added": 5, "warning": None}
    fake.status = 500
    r = api.post(f"{M}/markets/{m['id']}/fetch")
    assert r.status_code == 409 and "500" in r.json()["detail"]
    fake.status, fake.denied = 200, {"purchase.izettle.com"}
    assert "READ:PURCHASE" in api.post(f"{M}/markets/{m['id']}/fetch").json()["detail"]
    fake.denied = set()
    fake.purchases = [purchase(9, "2026-10-03T12:00:00", [product(100)], currency="SEK")]
    assert "nicht in Euro" in api.post(f"{M}/markets/{m['id']}/fetch").json()["detail"]
    future = market(api, name="Später", date_from="2099-01-01", date_to="2099-01-02")
    assert "noch nicht begonnen" in api.post(f"{M}/markets/{future['id']}/fetch").json()["detail"]


@pytest.mark.parametrize(
    ("products", "amount", "expected"),
    [
        # Rabatt auf den ganzen Verkauf: nach Wert verteilt, ohne Rest
        ([product(1000), product(500)], 1200, ["8.00", "4.00"]),
        ([product(333), product(333), product(333)], 1000, ["3.33", "3.33", "3.34"]),
        ([product(1000, "2", discountValue=500)], 1500, ["15.00"]),
        ([product(1000, "-2", discountValue=500)], -1500, ["-15.00"]),
        ([product(0), product(0)], 100, ["0.00", "1.00"]),
        ([product(1000, "0.25")], 250, ["2.50"]),
        ([], 420, ["4.20"]),
    ],
)
def test_zeilen_ergeben_den_betrag(products, amount, expected):
    sale = pos.parse_sale(purchase(1, "2026-10-03T10:00:00", products, amount))
    assert [str(x.amount) for x in sale.lines] == expected
    assert sum(x.amount for x in sale.lines) == sale.amount == Decimal(amount) / 100


def test_gemischte_zahlung_und_unbekanntes_format():
    raw = purchase(1, "2026-10-03T10:00:00", [product(1000)])
    raw["payments"] = [
        {"type": "IZETTLE_CASH", "amount": 400},
        {"type": "IZETTLE_CARD", "amount": 500},
        {"type": "GIFTCARD", "amount": 100},
    ]
    s = pos.parse_sale(raw)
    assert (s.cash, s.card, s.other) == (Decimal("4"), Decimal("5"), Decimal("1"))
    with pytest.raises(pos.PosError, match="unbekannten Format"):
        pos.parse_sale({"amount": 1})


# ---------- Zuordnung ----------


def test_zuordnen(api, fake):
    connect(api, fake)
    m, cup = market(api), item(api, "T-1")
    fake.purchases = [
        purchase(i, f"2026-10-03T10:0{i}:00", [product(100, variantUuid="v1")]) for i in range(3)
    ] + [purchase(7, "2026-10-03T11:00:00", [product(100, variantUuid="v2")])]
    ok(api.post(f"{M}/markets/{m['id']}/fetch"))
    line = next(s for s in detail(api, m)["sales"] if s["number"] == 0)["lines"][0]
    assert line["same_open"] == 2
    url = f"{M}/lines/{line['id']}/assignment"
    assert api.put(url, json={"assignment": "item"}).status_code == 422
    bad = {"assignment": "item", "item_id": str(uuid.uuid4())}
    assert api.put(url, json=bad).status_code == 422
    body = {"assignment": "item", "item_id": cup, "same": True}
    assert ok(api.put(url, json=body)) == {"changed": 3}
    d = detail(api, m)
    assert d["open_lines"] == 1
    assert {x["item_number"] for s in d["sales"] for x in s["lines"]} == {"T-1", None}
    assert [h["number"] for h in ok(api.get(f"{M}/items?q=Artikel"))] == ["T-1"]
    assert ok(api.put(url, json={"assignment": "open"})) == {"changed": 1}


# ---------- Rechte ----------


def test_rechte(api, fake, db_url, tenant_id, module_candidates):
    m = market(api)
    user = add_user(db_url, tenant_id, "team@example.com", name="Team")
    role = ok(
        api.post("/api/access/roles", json={"name": "Leser", "permissions": ["maerkte.read"]}), 201
    )
    ok(api.put(f"/api/access/users/{user}/roles", json={"role_ids": [role["id"]]}))
    with TestClient(make_app(db_url, module_candidates), headers=CSRF) as reader:
        login(reader, "team@example.com")
        ok(reader.get(f"{M}/markets/{m['id']}"))
        assert reader.post(f"{M}/markets", json={"name": "X", **DAYS}).status_code == 403
        assert reader.put(f"{M}/account", json={"client_id": "a", "key": "b"}).status_code == 403
        assert reader.post(f"{M}/markets/{m['id']}/fetch").status_code == 403
