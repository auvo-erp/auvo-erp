"""Artikel: Anlegen, Nummern, Prüfung, Suche, Warengruppen, eigene Felder, Rechte, Bilder."""

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from auvo_erp import core_api
from auvo_erp.testing import CSRF, add_user, assign_role, login, make_app
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

import auvo_erp_artikel.models  # noqa: F401 – Tabellen in den Metadaten

TABLES = [
    "artikel_categories",
    "artikel_manufacturers",
    "artikel_attributes",
    "artikel_attribute_values",
    "artikel_items",
    "artikel_price_tiers",
    "artikel_item_options",
    "artikel_images",
    "artikel_supplier_items",
]
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32
SHIRT = {"name": "T-Shirt Basic", "price_gross": "19.99", "unit": "C62"}


def create(api, **values) -> dict:
    r = api.post("/api/artikel/items", json={**SHIRT, **values})
    assert r.status_code == 201, r.text
    return r.json()


# ---------- Datenbank ----------


def test_migration_entspricht_dem_modell(db_url):
    engine = create_engine(db_url)
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), core_api.Base.metadata)
    engine.dispose()
    assert [d for d in diff if "artikel_" in repr(d)] == [], diff


def test_alle_tabellen_mit_rls(db_url):
    engine = create_engine(db_url)
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT relname, relrowsecurity AND relforcerowsecurity FROM pg_class "
                "WHERE relname LIKE 'artikel\\_%' AND relkind = 'r'"
            )
        ).all()
    engine.dispose()
    assert dict(rows) == dict.fromkeys(TABLES, True)


# ---------- Anlegen und Nummern ----------


def test_anlegen_mit_nummer_aus_nummernkreis(api):
    a = create(api)
    assert a["number"] == "10001"
    assert a["price_gross"] == "19.9900" and a["tax_rate"] == "19.00"
    assert a["kind"] == "product" and a["custom"] == {} and a["variants"] == []
    assert create(api, name="Hoodie")["number"] == "10002"
    # eigene Nummer (z. B. aus Dolibarr) und doppelte Nummer
    assert create(api, number="TS-100", dolibarr_id=17)["number"] == "TS-100"
    r = api.post("/api/artikel/items", json={**SHIRT, "number": "TS-100"})
    assert r.status_code == 409 and r.json()["detail"] == "Artikelnummer ist bereits vergeben"
    r = api.post("/api/artikel/items", json={**SHIRT, "dolibarr_id": 17})
    assert r.status_code == 409

    ranges = {x["key"]: x for x in api.get("/api/number-ranges").json()}
    assert ranges["artikel.artikel"]["label"] == "Artikel"


def test_pruefung_der_eingaben(api):
    for bad in (
        {"tax_rate": 16},
        {"unit": "XYZ"},
        {"price_gross": "-1"},
        {"price_gross": "1.23456"},
        {"ean": "4006381333932"},
        {"name": " "},
        {"kind": "rental"},
    ):
        r = api.post("/api/artikel/items", json={**SHIRT, **bad})
        assert r.status_code == 422, bad
    r = api.post("/api/artikel/items", json={**SHIRT, "ean": "4006381333932"})
    assert r.json()["detail"][0]["loc"] == ["body", "ean"]
    leistung = create(api, kind="service", unit="HUR", tax_rate=7, ean="4006381333931")
    assert leistung["unit"] == "HUR" and leistung["ean"] == "4006381333931"

    # Freitext darf ausdrücklich leer (null) sein, zu lang bleibt ein Prüffehler
    leer = create(api, number=None, description=None, notes=None)
    assert leer["notes"] is None and leer["number"]
    r = api.patch(f"/api/artikel/items/{leer['id']}", json={"description": None, "notes": None})
    assert r.status_code == 200, r.text
    r = api.post("/api/artikel/items", json={**SHIRT, "notes": "x" * 10001})
    assert r.status_code == 422 and r.json()["detail"][0]["loc"] == ["body", "notes"]


def test_aendern_archivieren_und_suche(api):
    a = create(api, ean="4006381333931")
    create(api, name="Folierung Motorhaube", kind="service", unit="MTK")
    r = api.patch(
        f"/api/artikel/items/{a['id']}",
        json={"name": "T-Shirt Premium", "description": "Baumwolle", "ean": None},
    )
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "T-Shirt Premium" and r.json()["ean"] is None
    assert api.patch(f"/api/artikel/items/{a['id']}", json={"name": None}).status_code == 422

    def names(**params):
        return [i["name"] for i in api.get("/api/artikel/items", params=params).json()["items"]]

    assert names() == ["Folierung Motorhaube", "T-Shirt Premium"]
    assert names(q="premium") == ["T-Shirt Premium"]
    assert names(q="10002") == ["Folierung Motorhaube"]
    assert names(kind="service") == ["Folierung Motorhaube"]
    assert names(sort="-name") == ["T-Shirt Premium", "Folierung Motorhaube"]

    api.patch(f"/api/artikel/items/{a['id']}", json={"archived": True})
    assert names() == ["Folierung Motorhaube"]
    assert names(archived=True) == ["T-Shirt Premium"]

    log = api.get("/api/audit", params={"entity_type": "artikel.item", "entity_id": a["id"]})
    assert "artikel.item.updated" in [e["action"] for e in log.json()["items"]]


def test_warengruppen(api):
    r = api.post("/api/artikel/categories", json={"name": "Textil"})
    assert r.status_code == 201
    textil = r.json()
    assert api.post("/api/artikel/categories", json={"name": "Textil"}).status_code == 409
    a = create(api, category_id=textil["id"])
    create(api, name="Ohne Gruppe")
    found = api.get("/api/artikel/items", params={"category_id": textil["id"]}).json()
    assert [i["id"] for i in found["items"]] == [a["id"]]
    r = api.post("/api/artikel/items", json={**SHIRT, "category_id": a["id"]})
    assert r.status_code == 422 and r.json()["detail"][0]["loc"] == ["body", "category_id"]

    api.patch(f"/api/artikel/categories/{textil['id']}", json={"archived": True})
    assert api.get("/api/artikel/categories").json() == []
    assert len(api.get("/api/artikel/categories", params={"archived": True}).json()) == 1


SERVICE = {**SHIRT, "name": "Folierung Motorhaube", "kind": "service", "unit": "HUR"}


def test_gruppen_und_merkmale_je_art(api):
    """Warengruppen nur für Produkte, Dienstleistungsgruppen nur für Leistungen (seit 0.9)."""
    textil = api.post("/api/artikel/categories", json={"name": "Textil"}).json()
    assert textil["kind"] == "product"
    folie = api.post("/api/artikel/categories", json={"name": "Folie", "kind": "service"}).json()
    # gleicher Name je Art erlaubt
    r = api.post("/api/artikel/categories", json={"name": "Textil", "kind": "service"})
    assert r.status_code == 201
    names = lambda kind: [  # noqa: E731
        c["name"] for c in api.get("/api/artikel/categories", params={"kind": kind}).json()
    ]
    assert names("product") == ["Textil"]
    assert names("service") == ["Folie", "Textil"]

    r = api.post("/api/artikel/items", json={**SHIRT, "category_id": folie["id"]})
    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"] == ["body", "category_id"]
    assert "Warengruppe" in r.json()["detail"][0]["msg"]
    service = create(api, **{**SERVICE, "category_id": folie["id"]})
    shirt = create(api, category_id=textil["id"])
    # Art wechseln, ohne die Gruppe anzupassen: abgelehnt am Feld „kind“
    r = api.patch(f"/api/artikel/items/{shirt['id']}", json={"kind": "service"})
    assert r.status_code == 422 and r.json()["detail"][0]["loc"] == ["body", "kind"]
    r = api.patch(
        f"/api/artikel/items/{service['id']}",
        json={"kind": "product", "category_id": textil["id"]},
    )
    assert r.status_code == 200, r.text

    groesse = api.post(
        "/api/artikel/attributes", json={"name": "Größe", "values": [{"label": "XL", "code": "XL"}]}
    ).json()
    flaeche = api.post(
        "/api/artikel/attributes",
        json={"name": "Fläche", "kind": "service", "values": [{"label": "Klein", "code": "K"}]},
    ).json()
    assert [
        a["name"] for a in api.get("/api/artikel/attributes", params={"kind": "service"}).json()
    ] == ["Fläche"]
    r = api.put(
        f"/api/artikel/items/{shirt['id']}/options",
        json=[{"value_id": flaeche["values"][0]["id"]}],
    )
    assert r.status_code == 422 and "anderen Art" in r.text
    r = api.put(
        f"/api/artikel/items/{shirt['id']}/options",
        json=[{"value_id": groesse["values"][0]["id"]}],
    )
    assert r.status_code == 200, r.text
    r = api.patch(
        f"/api/artikel/items/{shirt['id']}", json={"kind": "service", "category_id": None}
    )
    assert r.status_code == 422 and r.json()["detail"][0]["loc"] == ["body", "kind"]


def test_migration_ordnet_gruppen_nach_nutzung(api, db_url, tenant_id):
    """Migration a004: Gruppen und Merkmale nur an Leistungen werden Leistungsgruppen."""
    from auvo_erp_artikel.migrations.a004_gruppen_je_art import (
        ATTRIBUTES_TO_SERVICE,
        CATEGORIES_TO_SERVICE,
    )

    cat = {
        n: api.post("/api/artikel/categories", json={"name": n}).json()["id"]
        for n in ("Nur Leistung", "Gemischt", "Leer")
    }
    attr = {
        n: api.post(
            "/api/artikel/attributes", json={"name": n, "values": [{"label": n, "code": code}]}
        ).json()
        for n, code in (("Fläche", "FL"), ("Größe", "GR"))
    }
    service = create(api, **SERVICE)
    shirt = create(api)
    # Stand vor 0.9: Gruppen und Merkmale ohne Art (alle „product“), an Leistungen hängend
    engine = create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})
        conn.execute(
            text("UPDATE artikel_items SET category_id = :c WHERE id = :i"),
            [
                {"c": cat["Nur Leistung"], "i": service["id"]},
            ],
        )
        conn.execute(
            text("UPDATE artikel_items SET category_id = :c WHERE id = :i"),
            {"c": cat["Gemischt"], "i": shirt["id"]},
        )
        conn.execute(
            text(
                "INSERT INTO artikel_item_options (id, item_id, value_id)"
                " VALUES (gen_random_uuid(), :i, :v)"
            ),
            [
                {"i": service["id"], "v": attr["Fläche"]["values"][0]["id"]},
                {"i": shirt["id"], "v": attr["Größe"]["values"][0]["id"]},
            ],
        )
        conn.execute(text(CATEGORIES_TO_SERVICE))
        conn.execute(text(ATTRIBUTES_TO_SERVICE))
    engine.dispose()

    kinds = {c["name"]: c["kind"] for c in api.get("/api/artikel/categories").json()}
    assert kinds == {"Gemischt": "product", "Leer": "product", "Nur Leistung": "service"}
    kinds = {a["name"]: a["kind"] for a in api.get("/api/artikel/attributes").json()}
    assert kinds == {"Fläche": "service", "Größe": "product"}


def test_eigene_felder(api):
    entities = {e["key"]: e["label"] for e in api.get("/api/fields/entities").json()}
    assert entities["artikel.item"] == "Artikel"
    r = api.post(
        "/api/fields",
        json={
            "entity": "artikel.item",
            "key": "material",
            "label": "Material",
            "field_type": "text",
            "required": True,
            "searchable": True,
        },
    )
    assert r.status_code == 201, r.text
    r = api.post("/api/artikel/items", json=SHIRT)
    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"] == ["body", "custom", "material"]
    a = create(api, custom={"material": "Baumwolle"})
    assert a["custom"] == {"material": "Baumwolle"}
    found = api.get("/api/artikel/items", params={"q": "baumw"}).json()["items"]
    assert [i["id"] for i in found] == [a["id"]]
    r = api.patch(f"/api/artikel/items/{a['id']}", json={"custom": {"material": None}})
    assert r.status_code == 422


# ---------- Rechte ----------


def test_rechte(api, anon, db_url, tenant_id, module_candidates):
    a = create(api)
    assert anon.get("/api/artikel/items").status_code == 401

    leser = add_user(db_url, tenant_id, "leser@example.com")
    assign_role(db_url, tenant_id, leser, "readonly")
    ohne = add_user(db_url, tenant_id, "ohne@example.com")
    with TestClient(make_app(db_url, module_candidates), headers=CSRF) as c:
        login(c, "leser@example.com")
        assert c.get("/api/artikel/items").status_code == 200
        assert c.get(f"/api/artikel/items/{a['id']}").status_code == 200
        assert c.post("/api/artikel/items", json=SHIRT).status_code == 403
        assert c.patch(f"/api/artikel/items/{a['id']}", json={"name": "X"}).status_code == 403
        assert c.post("/api/artikel/categories", json={"name": "X"}).status_code == 403
    with TestClient(make_app(db_url, module_candidates), headers=CSRF) as c:
        login(c, "ohne@example.com")
        assert c.get("/api/artikel/items").status_code == 403
        assert [m for m in c.get("/api/menu").json() if m["module"] == "artikel"] == []
    assert ohne

    menu = [m for m in api.get("/api/menu").json() if m["module"] == "artikel"]
    assert [(m["path"], m["parent"]) for m in menu] == [
        ("/artikel", None),
        ("/artikel/warengruppen", "/artikel"),
        ("/artikel/hersteller", "/artikel"),
        ("/artikel/merkmale", "/artikel"),
        ("/artikel/leistungen", None),
        ("/artikel/leistungen/gruppen", "/artikel/leistungen"),
        ("/artikel/leistungen/merkmale", "/artikel/leistungen"),
    ]
    keys = {p["key"] for p in api.get("/api/access/permissions").json()}
    assert {"artikel.read", "artikel.write"} <= keys


# ---------- Bilder ----------


def test_bilder(api):
    a = create(api)
    url = f"/api/artikel/items/{a['id']}/images"
    r = api.post(url, files={"file": ("foto.png", PNG, "image/png")})
    assert r.status_code == 201, r.text
    first = r.json()
    assert first["filename"] == "foto.png" and first["content_type"] == "image/png"
    r = api.post(url, files={"file": ("x.gif", b"GIF89a....", "image/gif")})
    assert r.status_code == 422 and r.json()["detail"][0]["loc"] == ["body", "file"]
    second = api.post(url, files={"file": ("rueck.jpeg", b"\xff\xd8\xff" + b"0" * 20)}).json()
    assert second["filename"] == "rueck.jpg" and second["position"] == 1

    r = api.get(f"/api/artikel/images/{first['id']}")
    assert r.status_code == 200 and r.content == PNG
    assert r.headers["content-type"] == "application/octet-stream"
    listed = api.get("/api/artikel/items").json()["items"][0]
    assert listed["image_id"] == first["id"]

    r = api.post(f"/api/artikel/images/{second['id']}/main")
    assert [i["id"] for i in r.json()["images"]] == [second["id"], first["id"]]
    assert api.delete(f"/api/artikel/images/{second['id']}").status_code == 204
    assert [i["id"] for i in api.get(f"/api/artikel/items/{a['id']}").json()["images"]] == [
        first["id"]
    ]
    assert api.get(f"/api/artikel/images/{second['id']}").status_code == 404
