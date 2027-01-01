"""Sortiment, Übertragung in die App, Drucksachen."""

import io
import uuid

import pypdf
import pytest
from test_maerkte import M, connect, detail, item, market, ok, product, purchase


def put(api, m, item_id, code=204, **values):
    url = f"{M}/markets/{m['id']}/assortment/{item_id}"
    return ok(api.put(url, json={"quantity": 5} | values), code)


def rows(api, m) -> list[dict]:
    return ok(api.get(f"{M}/markets/{m['id']}/assortment"))


def push(api, m, code=200):
    return ok(api.post(f"{M}/markets/{m['id']}/push"), code)


def test_sortiment(api, fake):
    m, cup, cap = market(api), item(api, "T-1", "10.00"), item(api, "K-1", "15.00")
    put(api, m, cup, quantity="12", price="8.50")
    put(api, m, cap)
    ok(api.post("/api/lager/corrections", json={
        "item_id": cup, "quantity": 7, "reason": "Test"
    }), 201)  # fmt: skip
    by = {r["number"]: r for r in rows(api, m)}
    assert (by["T-1"]["price"], by["T-1"]["item_price"], by["T-1"]["app"]) == (
        "8.50", "10.00", "missing",
    )  # fmt: skip
    assert by["K-1"]["price"] is None
    put(api, m, cup, packed=True)  # ohne Preis: wieder Artikelpreis
    assert next(r for r in rows(api, m) if r["number"] == "T-1")["price"] is None
    put(api, m, str(uuid.uuid4()), 422)
    put(api, m, cup, 422, quantity=0)
    # auf den nächsten Markt übernehmen: vorhandene bleiben, nichts ist gepackt
    later = {"date_from": "2027-10-01", "date_to": "2027-10-03"}
    n = market(api, name="Nächster", **later)
    put(api, n, cap, quantity=1)
    url = f"{M}/markets/{n['id']}/assortment"
    assert ok(api.post(f"{url}/copy", json={"market_id": m["id"]})) == {"added": 1}
    assert {(r["number"], r["quantity"], r["packed"]) for r in rows(api, n)} == {
        ("T-1", "5.000", False),
        ("K-1", "1.000", False),
    }
    ok(api.delete(f"{url}/{cap}"), 204)
    assert [r["number"] for r in rows(api, n)] == ["T-1"]
    ok(api.delete(f"{M}/markets/{m['id']}"), 204)


def test_uebertragen(api, fake):
    m, cup, cap = market(api), item(api, "T-1", "10.00", ean="4006381333931"), item(api, "K-1")
    put(api, m, cup, price="8.50")
    put(api, m, cap)
    push(api, m, 409)  # nicht verbunden
    connect(api, fake)
    fake.refuse = "Artikel T-1"
    r = push(api, m, 409)
    assert "Artikel T-1" in r["detail"]
    fake.refuse = None
    # macht dort weiter: K-1 ist schon drüben
    assert push(api, m) == {"created": 3, "updated": 0, "unchanged": 1}
    assert push(api, m) == {"created": 0, "updated": 0, "unchanged": 4}
    by = {p["name"]: p for p in fake.products.values()}
    assert set(by) == {"Artikel T-1", "Artikel K-1", "Sonstiges", "Anzahlung"}
    [variant] = by["Artikel T-1"]["variants"]
    assert variant["price"] == {"amount": 850, "currencyId": "EUR"}
    assert (variant["sku"], variant["barcode"]) == ("T-1", "4006381333931")
    assert (variant["vatPercentage"], uuid.UUID(variant["uuid"]).version) == ("19", 1)
    assert "price" not in by["Sonstiges"]["variants"][0]  # die App fragt nach dem Betrag
    # geänderter Preis
    put(api, m, cup, price="9.00")
    assert {r["number"]: r["app"] for r in rows(api, m)} == {"T-1": "changed", "K-1": "current"}
    assert push(api, m)["updated"] == 1
    # in der App gelöscht: wird neu angelegt
    del fake.products[by["Artikel T-1"]["uuid"]]
    put(api, m, cup, price="7.00")
    assert push(api, m)["updated"] == 1
    assert by["Artikel T-1"]["uuid"] in fake.products
    # Verkauf ohne Nummer und EAN: über das übertragene Produkt zugeordnet
    fake.purchases = [
        purchase(1, "2026-10-03T10:00:00", [product(700, "3", variantUuid=variant["uuid"])])
    ]
    ok(api.post(f"{M}/markets/{m['id']}/fetch"))
    assert detail(api, m)["sales"][0]["lines"][0]["item_id"] == cup
    assert {r["number"]: r["sold"] for r in rows(api, m)} == {"T-1": "3.000", "K-1": "0"}
    fake.denied = {"products.izettle.com"}
    put(api, m, cup, price="6.00")
    assert "WRITE:PRODUCT" in push(api, m, 409)["detail"]


def test_kleinunternehmer_ohne_steuer(api, fake):
    company = {"company_name": "Muster", "small_business": True}
    ok(api.put("/api/company", json=company))
    m = market(api)
    put(api, m, item(api, "T-1"))
    connect(api, fake)
    push(api, m)
    assert {p["variants"][0]["vatPercentage"] for p in fake.products.values()} == {"0"}


@pytest.mark.parametrize(
    ("kind", "pages", "words"),
    [
        ("packliste", 1, ["Packliste", "Herbstmarkt", "02.10.2026", "04.10.2026", "T-1", "8,50 €"]),
        ("preisschilder", 1, ["Artikel T-1", "8,50 €", "10,00 €"]),
        (
            "bestellzettel",
            2,
            ["Bestellung B1", "Bestellung B4", "Artikel, Ausführung: __", "Wünsche: __"],
        ),
        ("notbelege", 2, ["Beleg N4", "Muster", "Kasse ausgefallen", "§ 19 UStG"]),
    ],
)
def test_drucken(api, kind, pages, words):
    body = {"company_name": "Muster", "small_business": True}
    ok(api.put("/api/company", json=body))
    m = market(api, location="Festplatz")
    url = f"{M}/markets/{m['id']}/print/{kind}?count=4"
    if kind in ("packliste", "preisschilder"):
        assert api.get(url).status_code == 409  # Sortiment leer
        put(api, m, item(api, "T-1"), price="8.50")
        for i in range(2, 5):
            put(api, m, item(api, f"T-{i}"))
    r = api.get(url)
    assert r.status_code == 200, r.text
    pdf = pypdf.PdfReader(io.BytesIO(r.content))
    content = "\n".join(p.extract_text() for p in pdf.pages)
    assert len(pdf.pages) == pages
    assert [w for w in words if w not in content] == []
    assert "{" not in content and "BEGIN" not in content
    assert api.get(f"{M}/markets/{m['id']}/print/quatsch").status_code == 422


def test_bestellzettel_mit_eigenen_feldern(api):
    values = {"slip_item_label": "Schmuckstück, Ringgröße, Länge", "slip_note_label": "Gravur"}
    ok(api.put("/api/modules/maerkte/settings", json={"values": values}))
    m = market(api)
    r = api.get(f"{M}/markets/{m['id']}/print/bestellzettel?count=2")
    pdf = pypdf.PdfReader(io.BytesIO(r.content))
    content = pdf.pages[0].extract_text()
    assert len(pdf.pages) == 1
    assert "Schmuckstück, Ringgröße, Länge: __" in content and "Gravur: __" in content


def test_migration_behaelt_bestellzettel(api, db_url, tenant_id):
    """Wer schon Märkte hat, behält die Felder des Bestellzettels."""
    import importlib

    import sqlalchemy as sa
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    step = importlib.import_module("auvo_erp_maerkte.migrations.mk005_bestellzettel")
    engine = sa.create_engine(db_url)
    found = sa.text("SELECT values FROM module_settings WHERE module_id = 'maerkte'")
    tenant = sa.text("SELECT set_config('app.tenant_id', :t, true)")

    def values():
        with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
            step.upgrade()
            conn.execute(tenant, {"t": str(tenant_id)})
            return conn.scalar(found)

    assert values() is None  # neuer Betrieb: Standard
    market(api)
    assert values() == {
        "slip_item_label": "Artikel, Größe, Farbe",
        "slip_note_label": "Text/Motiv",
    }
    engine.dispose()
