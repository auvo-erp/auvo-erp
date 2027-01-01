"""Tests mit dem Plugin des Kerns: echte Testdatenbank, Mandant, angemeldeter Admin, dazu die
Module Artikel und Lager. Ein Prüfmodul macht `auvo_erp_lager.public` über eine Route
erreichbar (so wie Aufträge oder Shopware sie nutzen würden)."""

import uuid
from typing import Annotated

import pytest
from auvo_erp import core_api
from auvo_erp.modules import AuvoModule, ModuleContext, ModuleManifest
from auvo_erp_artikel import ArtikelModul
from fastapi import APIRouter, Query
from sqlalchemy import create_engine, text

from auvo_erp_lager import LagerModul, public

pytest_plugins = ["auvo_erp.testing"]

router = APIRouter(dependencies=[core_api.require("lager.read")])


@router.get("/stock")
async def public_stock(
    session: core_api.Session, item_id: Annotated[list[uuid.UUID], Query()]
) -> dict:
    found = await public.stock(session, item_id)
    return {
        str(k): {
            "stock": str(v.stock),
            "min": str(v.min_stock),
            "tracked": v.tracked,
            "reserved": str(v.reserved),
        }
        for k, v in found.items()
    }


class PruefModul(AuvoModule):
    manifest = ModuleManifest(id="pruef", name="Prüfung", version="0.1.0", depends=["lager"])

    def register(self, ctx: ModuleContext) -> None:
        ctx.add_router(router)


CANDIDATES = [("artikel", lambda: ArtikelModul), ("lager", lambda: LagerModul)]


@pytest.fixture
def module_candidates():
    """Diese Module laden `api` und `anon` (zusätzlich zum Kern)."""
    return [*CANDIDATES, ("pruef", lambda: PruefModul)]


# ---------- Hilfen ----------


def sql(db_url: str, statement: str, **params) -> list[tuple]:
    engine = create_engine(db_url)
    with engine.connect() as conn:
        rows = conn.execute(text(statement), params).all()
    engine.dispose()
    return [tuple(r) for r in rows]


def item(api, **values) -> dict:
    """Artikel im Modul Artikel anlegen (Standard: Produkt, Stück)."""
    body = {"name": "T-Shirt Basic", "price_gross": "19.99", "unit": "C62"} | values
    r = api.post("/api/artikel/items", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def with_variants(api, name: str = "Polo", **values) -> tuple[dict, list[dict]]:
    """Grundartikel mit zwei Varianten (Größe M und XL)."""
    r = api.post(
        "/api/artikel/attributes",
        json={
            "name": f"Größe {name}",
            "values": [{"label": "M", "code": "M"}, {"label": "XL", "code": "XL"}],
        },
    )
    assert r.status_code == 201, r.text
    values_ = [v["id"] for v in r.json()["values"]]
    base = item(api, name=name, **values)
    url = f"/api/artikel/items/{base['id']}"
    r = api.put(f"{url}/options", json=[{"value_id": v} for v in values_])
    assert r.status_code == 200, r.text
    assert api.post(f"{url}/variants/generate").json()["created"] == 2
    variants = sorted(api.get(url).json()["variants"], key=lambda v: v["number"])
    return base, variants


def supplier(api, name: str = "Textil Großhandel Nord GmbH") -> str:
    r = api.post(
        "/api/parties",
        json={"kind": "company", "company_name": name, "is_customer": False, "is_supplier": True},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def receive(api, lines: list[tuple[str, str]], party_id: str | None = None, book=True) -> dict:
    """Wareneingang anlegen (und buchen)."""
    r = api.post(
        "/api/lager/receipts",
        json={
            "party_id": party_id,
            "receipt_date": "2026-12-01",
            "lines": [{"item_id": i, "quantity": q} for i, q in lines],
        },
    )
    assert r.status_code == 201, r.text
    receipt = r.json()
    if book:
        r = api.post(f"/api/lager/receipts/{receipt['id']}/book")
        assert r.status_code == 200, r.text
        receipt = r.json()
    return receipt


def stock(api, item_id: str) -> str:
    r = api.get(f"/api/lager/items/{item_id}")
    assert r.status_code == 200, r.text
    return r.json()["stock"]
