"""Artikel 0.2: Import aus Altsystemen (Dolibarr) mit Varianten, wiederholbar."""

import asyncio
from decimal import Decimal

import pytest
from auvo_erp import core_api

from auvo_erp_artikel.public import ImportVariant, VariantValue, dolibarr_item_ids, import_item

SHIRT = {
    "number": "TS-100",
    "name": "T-Shirt",
    "unit": "C62",
    "tax_rate": 19,
    "price_gross": "12.50",
}


def run(db_url, tenant_id, fn, *, commit=True):
    """fn(session) in einer Sitzung des Mandanten ausführen."""
    from auvo_erp.db import make_engine, make_sessionmaker
    from auvo_erp.tenants import set_tenant_now

    async def go():
        engine = make_engine(db_url)
        try:
            async with make_sessionmaker(engine)() as session:
                await set_tenant_now(session, tenant_id)
                result = await fn(session)
                await (session.commit() if commit else session.rollback())
                return result
        finally:
            await engine.dispose()

    return asyncio.run(go())


def variant(did, number, size, color, price, archived=False):
    return ImportVariant(
        dolibarr_id=did,
        number=number,
        values=[VariantValue("Größe", size), VariantValue("Farbe", color, "RT")],
        price_gross=Decimal(price),
        archived=archived,
    )


def test_artikel_mit_varianten_wiederholbar(api, db_url, tenant_id):
    variants = [
        variant(21, "TS-100-M-RT", "M", "Rot", "12.50"),
        variant(22, "TS-100-XL-RT", "XL", "Rot", "14.00"),
    ]

    async def first(session):
        return await import_item(
            session, dolibarr_id=20, data=SHIRT, category="Textil", variants=variants
        )

    res = run(db_url, tenant_id, first)
    assert res.created and res.variants_created == 2 and res.variants_changed == 0
    item = api.get(f"/api/artikel/items/{res.item_id}").json()
    assert item["number"] == "TS-100" and item["dolibarr_id"] == 20
    by_number = {v["number"]: v for v in item["variants"]}
    assert by_number["TS-100-XL-RT"]["price_gross"].startswith("14.00")
    assert by_number["TS-100-XL-RT"]["variant_label"] == "XL / Rot"
    assert by_number["TS-100-XL-RT"]["price_manual"] is True
    assert len(item["options"]) == 3  # M, XL, Rot als wählbare Ausprägungen
    attrs = {a["name"]: a for a in api.get("/api/artikel/attributes").json()}
    assert {v["code"] for v in attrs["Größe"]["values"]} == {"M", "XL"}
    assert [v["code"] for v in attrs["Farbe"]["values"]] == ["RT"]

    again = run(db_url, tenant_id, first)
    assert again.item_id == res.item_id and not again.created
    assert again.changed == [] and again.variants_created == 0 and again.variants_changed == 0

    async def changed(session):
        return await import_item(
            session,
            dolibarr_id=20,
            data={**SHIRT, "name": "T-Shirt Bio", "price_gross": "13.00"},
            variants=[
                variant(21, "TS-100-M-RT", "M", "Rot", "13.00"),
                variant(22, "TS-100-XL-RT", "XL", "Rot", "14.00", archived=True),
            ],
            archived=True,
        )

    res2 = run(db_url, tenant_id, changed)
    assert set(res2.changed) == {"Bezeichnung", "Preis brutto", "Warengruppe", "Archiviert"}
    assert res2.variants_changed == 2
    item = api.get(f"/api/artikel/items/{res.item_id}").json()
    assert item["archived_at"]
    assert sum(1 for v in item["variants"] if v["archived_at"]) == 1
    xl = next(v for v in item["variants"] if v["number"] == "TS-100-XL-RT")
    assert api.get(f"/api/artikel/items/{xl['id']}").json()["name"] == "T-Shirt Bio"

    ids = run(db_url, tenant_id, dolibarr_item_ids)
    assert set(ids) == {20, 21, 22}


def test_probelauf_und_ablehnungen(api, db_url, tenant_id):
    async def go(session):
        return await import_item(session, dolibarr_id=1, data={"name": "Ohne Nummer"})

    run(db_url, tenant_id, go, commit=False)
    assert api.get("/api/artikel/items", params={"q": "Ohne Nummer"}).json()["total"] == 0
    res = run(db_url, tenant_id, go)
    assert api.get(f"/api/artikel/items/{res.item_id}").json()["number"] == "10001"

    def reject(**kwargs):
        async def fn(session):
            return await import_item(session, **kwargs)

        with pytest.raises(core_api.ImportRejected) as exc:
            run(db_url, tenant_id, fn)
        return exc.value.messages

    assert reject(dolibarr_id=2, data={"name": "Doppelt", "number": "10001"}) == [
        "Artikelnummer 10001 ist schon vergeben (Ohne Nummer)"
    ]
    assert reject(dolibarr_id=2, data={"name": "X", "tax_rate": 16}) != []
    assert reject(dolibarr_id=2, data={"name": "X", "custom": {"fehlt": 1}}) == [
        "Eigenes Feld, fehlt: Unbekanntes Feld"
    ]
    bad = ImportVariant(3, "V-1", [VariantValue("Größe", "M")], Decimal("-1"))
    msgs = reject(dolibarr_id=2, data={"name": "X"}, variants=[bad])
    assert msgs and msgs[0].startswith("Variante V-1:")


def test_gruppen_und_merkmale_je_art(api, db_url, tenant_id):
    """Seit 0.9: Leistungen bekommen eine Dienstleistungsgruppe gleichen Namens."""

    async def go(session):
        product = await import_item(session, dolibarr_id=30, data=SHIRT, category="Druck")
        service = await import_item(
            session,
            dolibarr_id=31,
            data={**SHIRT, "number": "DL-1", "kind": "service", "name": "Siebdruck"},
            category="Druck",
        )
        return product.item_id, service.item_id

    run(db_url, tenant_id, go)
    groups = {(c["kind"], c["name"]) for c in api.get("/api/artikel/categories").json()}
    assert {("product", "Druck"), ("service", "Druck")} <= groups
