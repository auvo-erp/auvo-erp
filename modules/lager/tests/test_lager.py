"""Lager 0.1: Datenbank, Bestand, Lagerangaben, Korrekturen, Rechte, Schnittstelle."""

import psycopg
import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from auvo_erp import core_api
from auvo_erp.testing import CSRF, add_user, assign_role, login, make_app
from conftest import CANDIDATES, item, receive, sql, stock, with_variants
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

TABLES = [
    "lager_inventories",
    "lager_inventory_lines",
    "lager_movements",
    "lager_orders",
    "lager_receipt_lines",
    "lager_receipts",
    "lager_stock_items",
]


# ---------- Datenbank ----------


def test_migration_entspricht_dem_modell(db_url):
    engine = create_engine(db_url)
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), core_api.Base.metadata)
    engine.dispose()
    assert [d for d in diff if "lager_" in repr(d)] == [], diff


def test_alle_tabellen_mit_rls(db_url):
    rows = sql(
        db_url,
        "SELECT relname, relrowsecurity AND relforcerowsecurity FROM pg_class "
        "WHERE relname LIKE 'lager\\_%' AND relkind = 'r'",
    )
    assert sorted(rows) == [(t, True) for t in TABLES]


def test_bewegungen_nur_anfuegbar(db_url, tenant_id, api):
    shirt = item(api)
    receive(api, [(shirt["id"], "5")])
    engine = create_engine(db_url)
    with engine.connect() as conn:
        allowed = conn.execute(
            text(
                "SELECT CASE WHEN EXISTS (SELECT FROM pg_roles WHERE rolname = 'auvo_app') "
                "THEN pg_has_role('auvo_app', 'SET') ELSE false END"
            )
        ).scalar()
        if not allowed:
            pytest.skip("Rolle auvo_app fehlt oder SET ROLE nicht erlaubt")
        conn.execute(text("SET ROLE auvo_app"))
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})
        assert conn.execute(text("SELECT count(*) FROM lager_movements")).scalar_one() == 1
        for statement in ("UPDATE lager_movements SET quantity = 1", "DELETE FROM lager_movements"):
            conn.execute(text("SAVEPOINT s"))
            with pytest.raises(DBAPIError) as exc:
                conn.execute(text(statement))
            assert isinstance(exc.value.orig, psycopg.errors.InsufficientPrivilege)
            conn.execute(text("ROLLBACK TO SAVEPOINT s"))
    engine.dispose()


# ---------- Bestand und Lagerangaben ----------


def test_bestand_lagerangaben_und_korrektur(api):
    shirt = item(api, name="T-Shirt", purchase_price_net="4.50")
    url = f"/api/lager/items/{shirt['id']}"
    card = api.get(url).json()
    assert card["kind"] == "single" and card["stock"] == "0" and card["tracked"] is True

    r = api.put(url, json={"min_stock": "10", "bin": " A-01 ", "note": "oben"})
    assert r.status_code == 200, r.text
    assert (r.json()["min_stock"], r.json()["bin"]) == ("10.000", "A-01")

    receive(api, [(shirt["id"], "4")])
    assert stock(api, shirt["id"]) == "4.000"

    # Korrektur: nicht 0, bei „Sonstiges“ Notiz Pflicht, negativer Bestand mit Warnung
    corr = f"{url}/corrections"
    other = {"quantity": "-1", "reason_kind": "other", "reason": " "}
    assert api.post(corr, json=other).status_code == 422
    assert api.post(corr, json={"quantity": "-1", "reason_kind": "gibtsnicht"}).status_code == 422
    assert api.post(corr, json={"quantity": "0", "reason": "Bruch"}).status_code == 422
    r = api.post(corr, json={"quantity": "-6", "reason": "Bruch"})
    assert r.status_code == 201, r.text
    assert r.json()["stock"] == "-2.000"
    assert r.json()["warnings"] == ["10001 T-Shirt: Bestand jetzt -2 (negativ)"]

    moves = api.get(f"{url}/movements").json()
    assert moves["total"] == 2
    assert [(m["kind"], m["quantity"]) for m in moves["items"]] == [
        ("correction", "-6.000"),
        ("receipt", "4.000"),
    ]
    assert moves["items"][1]["source_label"].startswith("WE")

    # Filter und Kennzahlen
    below = api.get("/api/lager/stock", params={"filter": "below"}).json()
    assert [x["number"] for x in below["items"]] == ["10001"]
    negative = api.get("/api/lager/stock", params={"filter": "negative"}).json()
    assert negative["total"] == 1
    s = api.get("/api/lager/summary").json()
    assert s == {
        "tracked_count": 1,
        "below_count": 1,
        "negative_count": 1,
        "value": "0.00",
        "without_price": 0,
    }

    # Protokoll der Lagerangaben am Artikel
    r = api.get("/api/audit", params={"entity_type": "artikel.item", "entity_id": shirt["id"]})
    assert any(e["action"] == "lager.item.created" for e in r.json()["items"]), r.text


def test_umbuchungen_liste_und_storno(api):
    """Umbuchungen über alle Artikel mit Grund, Filter und Storno (seit 0.6)."""
    shirt = item(api, name="T-Shirt")
    folie = item(api, name="Folie")
    receive(api, [(shirt["id"], "10"), (folie["id"], "5")])

    url = "/api/lager/corrections"
    body = {"item_id": shirt["id"], "quantity": "-2", "reason_kind": "own_use", "reason": "Messe"}
    r = api.post(url, json=body)
    assert r.status_code == 201, r.text
    own_use = r.json()["movement"]
    assert own_use["reason_kind"] == "own_use" and r.json()["stock"] == "8.000"
    r = api.post(url, json={"item_id": folie["id"], "quantity": "3", "reason_kind": "correction"})
    assert r.status_code == 201, r.text
    # Leistungen haben keinen Bestand
    gravur = item(api, name="Gravur", kind="service")
    r = api.post(url, json={"item_id": gravur["id"], "quantity": "1"})
    assert r.status_code == 422

    rows = api.get(url).json()
    assert rows["total"] == 2  # Wareneingänge zählen nicht
    first = rows["items"][0]
    assert first["created_by_name"] and first["reversed"] is False
    assert {x["name"] for x in rows["items"]} == {"T-Shirt", "Folie"}
    assert api.get(url, params={"reason_kind": "own_use"}).json()["total"] == 1
    assert api.get(url, params={"q": "Folie"}).json()["items"][0]["quantity"] == "3.000"
    assert api.get(url, params={"date_from": "2999-01-01"}).json()["total"] == 0

    # Storno: Gegenbuchung, nur einmal, ein Storno nicht stornierbar
    r = api.post(f"{url}/{own_use['id']}/reverse")
    assert r.status_code == 201, r.text
    assert r.json()["stock"] == "10.000"
    storno = r.json()["movement"]
    assert storno["reverses_id"] == own_use["id"] and storno["quantity"] == "2.000"
    assert api.post(f"{url}/{own_use['id']}/reverse").status_code == 422
    assert api.post(f"{url}/{storno['id']}/reverse").status_code == 422
    rows = {x["id"]: x for x in api.get(url).json()["items"]}
    assert rows[own_use["id"]]["reversed"] is True
    assert rows[storno["id"]]["reverses_id"] == own_use["id"]

    # Wareneingänge lassen sich hier nicht stornieren
    receipt = api.get(f"/api/lager/items/{shirt['id']}/movements").json()["items"][-1]
    assert api.post(f"{url}/{receipt['id']}/reverse").status_code == 422


def test_lagerwert_und_nicht_gefuehrte(api):
    shirt = item(api, name="Shirt", purchase_price_net="4.50")
    folie = item(api, name="Folie")  # ohne Einkaufspreis
    gravur = item(api, name="Gravur", kind="service")
    receive(api, [(shirt["id"], "3"), (folie["id"], "2")])

    s = api.get("/api/lager/summary").json()
    assert (s["value"], s["without_price"], s["tracked_count"]) == ("13.50", 1, 2)
    rows = {x["name"]: x for x in api.get("/api/lager/stock").json()["items"]}
    assert set(rows) == {"Shirt", "Folie"}  # keine Leistungen
    assert (rows["Shirt"]["value"], rows["Folie"]["value"]) == ("13.50", None)

    # nicht geführt: fällt aus Lagerwert und Zählung
    r = api.put(f"/api/lager/items/{folie['id']}", json={"tracked": False})
    assert r.status_code == 200
    s = api.get("/api/lager/summary").json()
    assert (s["without_price"], s["tracked_count"]) == (0, 1)
    untracked = api.get("/api/lager/stock", params={"filter": "untracked"}).json()
    assert [x["name"] for x in untracked["items"]] == ["Folie"]

    # Leistungen: keine Lagerangaben, Karte meldet „service“
    assert api.get(f"/api/lager/items/{gravur['id']}").json()["kind"] == "service"
    r = api.put(f"/api/lager/items/{gravur['id']}", json={"min_stock": "1"})
    assert r.status_code == 422


def test_varianten_fuehren_den_bestand(api):
    base, variants = with_variants(api)
    m, xl = variants
    r = api.put(f"/api/lager/items/{base['id']}", json={"min_stock": "1"})
    assert r.status_code == 422
    assert "je Variante" in r.text
    receive(api, [(m["id"], "2"), (xl["id"], "5")])
    card = api.get(f"/api/lager/items/{base['id']}").json()
    assert card["kind"] == "variants" and card["stock"] == "7.000"
    assert [(v["variant_label"], v["stock"]) for v in card["variants"]] == [
        ("M", "2.000"),
        ("XL", "5.000"),
    ]
    assert len(card["movements"]) == 2
    assert api.get(f"/api/lager/items/{base['id']}/movements").json()["total"] == 2
    assert api.get(f"/api/lager/items/{m['id']}").json()["stock"] == "2.000"


def test_bestand_fuer_die_artikelliste(api):
    base, (m, xl) = with_variants(api)
    shirt = item(api, name="Shirt")
    folie = item(api, name="Folie")
    gravur = item(api, name="Gravur", kind="service")
    api.put(f"/api/lager/items/{shirt['id']}", json={"min_stock": "5"})
    api.put(f"/api/lager/items/{folie['id']}", json={"tracked": False})
    receive(api, [(m["id"], "2"), (xl["id"], "5"), (shirt["id"], "3")])
    ids = [base["id"], shirt["id"], folie["id"], gravur["id"]]
    r = api.get("/api/lager/stock/items", params={"ids": ids})
    assert r.status_code == 200, r.text
    data = r.json()
    assert set(data) == {base["id"], shirt["id"], folie["id"]}  # keine Leistungen
    assert data[base["id"]] == {
        "tracked": True,
        "stock": "7.000",
        "available": "7.000",
        "low": False,
        "variants": 2,
    }
    assert (data[shirt["id"]]["stock"], data[shirt["id"]]["low"]) == ("3.000", True)
    assert data[shirt["id"]]["variants"] == 0
    assert data[folie["id"]]["tracked"] is False


def test_schnittstelle_fuer_andere_module(api):
    shirt = item(api)
    other = item(api, name="Ohne Bewegung")
    api.put(f"/api/lager/items/{shirt['id']}", json={"min_stock": "2"})
    receive(api, [(shirt["id"], "1.5")])
    r = api.get("/api/pruef/stock", params={"item_id": [shirt["id"], other["id"]]})
    assert r.status_code == 200, r.text
    assert r.json() == {
        shirt["id"]: {"stock": "1.500", "min": "2.000", "tracked": True, "reserved": "0"},
        other["id"]: {"stock": "0", "min": "None", "tracked": True, "reserved": "0"},
    }


# ---------- Rechte ----------


def test_rechte(db_url, tenant_id, api):
    shirt = item(api)
    user = add_user(db_url, tenant_id, "lesen@example.com", name="Nur lesen")
    assign_role(db_url, tenant_id, user, "readonly")
    with TestClient(make_app(db_url, CANDIDATES), headers=CSRF) as c:
        login(c, "lesen@example.com")
        assert c.get("/api/lager/stock").status_code == 200
        assert c.get(f"/api/lager/items/{shirt['id']}").status_code == 200
        r = c.post(
            f"/api/lager/items/{shirt['id']}/corrections",
            json={"quantity": "1", "reason": "Fund"},
        )
        assert r.status_code == 403
        r = c.post("/api/lager/receipts", json={"receipt_date": "2026-12-01", "lines": []})
        assert r.status_code == 403
        assert c.post("/api/lager/inventories", json={}).status_code == 403
