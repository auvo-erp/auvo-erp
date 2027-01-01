"""Tests mit dem Plugin des Kerns: alle Module, die Bestellungen nutzt."""

import pytest
from auvo_erp_angebote import AngeboteModul
from auvo_erp_artikel import ArtikelModul
from auvo_erp_auftraege import AuftraegeModul
from auvo_erp_eingangsrechnungen import EingangsrechnungenModul
from auvo_erp_lager import LagerModul
from auvo_erp_produktion import ProduktionModul
from sqlalchemy import create_engine, text

from auvo_erp_bestellungen import BestellungenModul

pytest_plugins = ["auvo_erp.testing"]


@pytest.fixture
def module_candidates():
    return [
        ("artikel", lambda: ArtikelModul),
        ("lager", lambda: LagerModul),
        ("angebote", lambda: AngeboteModul),
        ("auftraege", lambda: AuftraegeModul),
        ("eingangsrechnungen", lambda: EingangsrechnungenModul),
        ("produktion", lambda: ProduktionModul),
        ("bestellungen", lambda: BestellungenModul),
    ]


# ---------- Hilfen ----------


def ok(r, code: int = 200):
    assert r.status_code == code, r.text
    return r.json() if r.content else None


def num(row: dict, *keys: str) -> tuple[float | None, ...]:
    """Mengen als Zahl: „0“ und „0.000“ sind dasselbe."""
    return tuple(None if row[k] is None else float(row[k]) for k in keys)


def sql(db_url: str, statement: str, **params) -> list[tuple]:
    engine = create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(
            text("SELECT set_config('app.tenant_id', (SELECT id::text FROM tenants), true)")
        )
        rows = conn.execute(text(statement), params).all()
    engine.dispose()
    return [tuple(r) for r in rows]


def item(api, name: str = "Vinylfolie weiß", **values) -> dict:
    body = {"name": name, "price_gross": "19.99", "unit": "C62"} | values
    return ok(api.post("/api/artikel/items", json=body), 201)


def shirt(api, name: str = "Polo") -> tuple[dict, dict[str, dict]]:
    """Grundartikel mit Farbe × Größe (4 Varianten), Schlüssel z. B. „Rot XL“."""
    values = []
    for axis, options in (("Farbe", ("Weiß", "Rot")), ("Größe", ("S", "XL"))):
        a = ok(
            api.post(
                "/api/artikel/attributes",
                json={
                    "name": f"{axis} {name}",
                    "values": [
                        {"label": o, "code": o[:2].upper(), "position": i}
                        for i, o in enumerate(options)
                    ],
                },
            ),
            201,
        )
        values += [v["id"] for v in a["values"]]
    base = item(api, name)
    url = f"/api/artikel/items/{base['id']}"
    ok(api.put(f"{url}/options", json=[{"value_id": v} for v in values]))
    assert ok(api.post(f"{url}/variants/generate"))["created"] == 4
    data = ok(api.get(f"/api/bestellungen/items/{base['id']}/variants"))
    return base, {" ".join(v["options"]): v for v in data["items"]}


def supplier(api, name: str = "Textil Nord GmbH", **values) -> str:
    body = {"kind": "company", "company_name": name, "is_customer": False, "is_supplier": True}
    return ok(api.post("/api/parties", json=body | values), 201)["id"]


def order(api, party_id: str, lines: list[dict], **values) -> dict:
    body = {"party_id": party_id, "lines": lines} | values
    return ok(api.post("/api/bestellungen/orders", json=body), 201)


def place(api, o: dict, **values) -> dict:
    return ok(api.post(f"/api/bestellungen/orders/{o['id']}/place", json=values))


def get(api, o: dict) -> dict:
    return ok(api.get(f"/api/bestellungen/orders/{o['id']}"))


def deliver(api, o: dict, quantities: dict[str, int] | None = None) -> dict:
    """Wareneingang aus der Bestellung anlegen, auf Wunsch Mengen ändern, buchen."""
    rid = ok(api.post(f"/api/bestellungen/orders/{o['id']}/receipt"))["receipt_id"]
    r = ok(api.get(f"/api/lager/receipts/{rid}"))
    if quantities is not None:
        body = {
            "party_id": r["party_id"],
            "receipt_date": r["receipt_date"],
            "lines": [{"item_id": i, "quantity": q} for i, q in quantities.items()],
        }
        ok(api.put(f"/api/lager/receipts/{rid}", json=body))
    return ok(api.post(f"/api/lager/receipts/{rid}/book"))


def sales_order(api, lines: list[tuple[str, int]], confirm: bool = True) -> dict:
    p = ok(api.post("/api/parties", json={"kind": "company", "company_name": "Brandt GmbH"}), 201)
    body = {
        "party_id": p["id"],
        "lines": [{"kind": "item", "item_id": i, "quantity": q} for i, q in lines],
    }
    o = ok(api.post("/api/auftraege/orders", json=body), 201)
    return ok(api.post(f"/api/auftraege/orders/{o['id']}/confirm")) if confirm else o


def minimum(api, item_id: str, quantity: int) -> None:
    body = {"tracked": True, "min_stock": quantity, "bin": None, "note": None}
    ok(api.put(f"/api/lager/items/{item_id}", json=body))
