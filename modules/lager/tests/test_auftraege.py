"""Lager 0.2 mit dem Modul Aufträge: Reservierung, Abgang beim Lieferschein bzw. Abschluss,
Abgleich nach Änderungen, Storno, alte Aufträge."""

import pytest
from conftest import CANDIDATES, PruefModul, item, receive, stock

auftraege = pytest.importorskip("auvo_erp_auftraege")
from auvo_erp_angebote import AngeboteModul  # noqa: E402

from auvo_erp_lager import MODULE_ID, orders  # noqa: E402

if not orders.installed():
    pytest.skip("Aufträge vor 0.5 (ohne Haken)", allow_module_level=True)


@pytest.fixture
def module_candidates():
    return [
        *CANDIDATES,
        ("angebote", lambda: AngeboteModul),
        ("auftraege", lambda: auftraege.AuftraegeModul),
        ("pruef", lambda: PruefModul),
    ]


def customer(api) -> str:
    r = api.post("/api/parties", json={"kind": "company", "company_name": "Brandt Logistik GmbH"})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def confirmed_order(api, lines: list[tuple[str, int]], extra=()) -> dict:
    body = {
        "party_id": customer(api),
        "lines": [{"kind": "item", "item_id": i, "quantity": q} for i, q in lines] + list(extra),
    }
    r = api.post("/api/auftraege/orders", json=body)
    assert r.status_code == 201, r.text
    r = api.post(f"/api/auftraege/orders/{r.json()['id']}/confirm")
    assert r.status_code == 200, r.text
    return r.json()


def delivery_note(api, order_id: str, *amounts: tuple[str, int]) -> dict:
    """Lieferschein über (Artikel, Menge), ohne Angabe über alles Offene."""
    url = f"/api/auftraege/orders/{order_id}"
    body = {"kind": "delivery_note"}
    if amounts:
        ids = {x["item_id"]: x["id"] for x in api.get(url).json()["lines"]}
        body["lines"] = [{"line_id": ids[i], "quantity": q} for i, q in amounts]
    r = api.post(f"{url}/documents", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def set_status(api, order_id: str, value: str, **values) -> dict:
    r = api.post(f"/api/auftraege/orders/{order_id}/status", json={"status": value} | values)
    assert r.status_code == 200, r.text
    return r.json()


def order_movements(api, item_id: str, order_id: str) -> list[tuple]:
    """Bewegungen eines Artikels aus dem Auftrag, älteste zuerst."""
    r = api.get(f"/api/lager/items/{item_id}/movements")
    assert r.status_code == 200, r.text
    return [
        (m["kind"], m["quantity"], m["reason"])
        for m in reversed(r.json()["items"])
        if m["source"] == "auftraege.order" and m["source_id"] == order_id
    ]


def test_reservierung_abgang_abgleich_und_storno(api):
    shirt = item(api)
    receive(api, [(shirt["id"], "10")])
    o = confirmed_order(api, [(shirt["id"], 3)])
    url = f"/api/auftraege/orders/{o['id']}"

    card = api.get(f"/api/lager/items/{shirt['id']}").json()
    assert (card["stock"], card["reserved"], card["available"]) == ("10.000", "3.000", "7.000")
    assert card["orders_installed"] and card["reservations"][0]["number"] == o["number"]
    row = api.get("/api/lager/stock").json()["items"][0]
    assert (row["reserved"], row["available"]) == ("3.000", "7.000")
    found = api.get("/api/pruef/stock", params={"item_id": shirt["id"]}).json()
    assert found[shirt["id"]]["reserved"] == "3.000"
    assert api.get(f"/api/lager/orders/{o['id']}").json()["state"] == "reserved"
    assert order_movements(api, shirt["id"], o["id"]) == []

    # erster Lieferschein bucht ab, Reservierung entfällt
    delivery_note(api, o["id"])
    assert order_movements(api, shirt["id"], o["id"]) == [("issue", "-3.000", "Lieferschein")]
    card = api.get(f"/api/lager/items/{shirt['id']}").json()
    assert (card["stock"], card["reserved"]) == ("7.000", "0")
    lager_card = api.get(f"/api/lager/orders/{o['id']}").json()
    assert lager_card["state"] == "issued" and lager_card["lines"][0]["issued"] == "3.000"
    # mehr bestellt: erst reserviert, mit dem nächsten Lieferschein ausgebucht
    set_status(api, o["id"], "in_progress")
    line = {"id": o["lines"][0]["id"], "kind": "item", "item_id": shirt["id"], "quantity": 5}
    assert api.patch(url, json={"lines": [line]}).status_code == 200
    card = api.get(f"/api/lager/items/{shirt['id']}").json()
    assert (card["stock"], card["reserved"], card["available"]) == ("7.000", "2.000", "5.000")
    delivery_note(api, o["id"])
    assert stock(api, shirt["id"]) == "5.000"
    set_status(api, o["id"], "done")
    set_status(api, o["id"], "in_progress")  # wieder öffnen: bleibt ausgebucht
    assert stock(api, shirt["id"]) == "5.000"
    assert api.get(f"/api/lager/items/{shirt['id']}").json()["reserved"] == "0"

    set_status(api, o["id"], "cancelled")  # Storno bucht zurück
    assert stock(api, shirt["id"]) == "10.000"
    assert [m[:2] for m in order_movements(api, shirt["id"], o["id"])] == [
        ("issue", "-3.000"),
        ("issue", "-2.000"),
        ("issue", "5.000"),
    ]


def test_abgang_beim_abschluss_und_warnung(api):
    shirt, cap = item(api), item(api, name="Cap")
    service = api.post(
        "/api/artikel/items", json={"name": "Druck", "kind": "service", "price_gross": "5"}
    ).json()
    receive(api, [(shirt["id"], "1"), (cap["id"], "4")])
    api.put(f"/api/lager/items/{cap['id']}", json={"tracked": False})
    o = confirmed_order(
        api,
        [(shirt["id"], 3), (cap["id"], 2), (service["id"], 1)],
        extra=[{"kind": "free", "name": "Versand", "unit_price_gross": 5}],
    )
    assert api.get(f"/api/lager/items/{cap['id']}").json()["reserved"] == "0"  # nicht geführt
    done = set_status(api, o["id"], "done")
    assert len(done["warnings"]) == 1 and "negativ" in done["warnings"][0]
    assert order_movements(api, shirt["id"], o["id"]) == [("issue", "-3.000", "Auftrag erledigt")]
    assert stock(api, cap["id"]) == "4.000"


def test_nachbestellen_nach_verfuegbarem_bestand(api):
    shirt = item(api)
    receive(api, [(shirt["id"], "6")])
    api.put(f"/api/lager/items/{shirt['id']}", json={"tracked": True, "min_stock": "5"})
    assert api.get("/api/lager/reorder").json() == []
    confirmed_order(api, [(shirt["id"], 3)])
    rows = api.get("/api/lager/reorder").json()
    assert [(r["stock"], r["reserved"], r["available"], r["missing"]) for r in rows] == [
        ("6.000", "3.000", "3.000", "2.000")
    ]
    assert api.get("/api/lager/summary").json()["below_count"] == 1
    assert api.get("/api/lager/stock", params={"filter": "below"}).json()["total"] == 1


def test_alter_lieferschein_wird_nicht_ausgebucht(api):
    shirt = item(api)
    receive(api, [(shirt["id"], "10")])
    o = confirmed_order(api, [(shirt["id"], 3)])
    # Lieferschein von vor Lager 0.2: Haken noch nicht angemeldet
    auftraege.public.unregister_order_hook(MODULE_ID)
    try:
        delivery_note(api, o["id"])
    finally:
        auftraege.public.register_order_hook(MODULE_ID, orders.OrderHook())
    assert api.get(f"/api/lager/items/{shirt['id']}").json()["reserved"] == "0"
    assert api.get(f"/api/lager/orders/{o['id']}").json()["state"] == "exempt"
    set_status(api, o["id"], "done")
    set_status(api, o["id"], "in_progress")
    set_status(api, o["id"], "cancelled")
    assert order_movements(api, shirt["id"], o["id"]) == []
    assert api.get(f"/api/lager/orders/{o['id']}").json()["state"] == "exempt"


def test_storno_vor_abgang_bucht_nichts(api):
    shirt = item(api)
    o = confirmed_order(api, [(shirt["id"], 2)])
    set_status(api, o["id"], "cancelled")
    assert order_movements(api, shirt["id"], o["id"]) == []
    assert api.get(f"/api/lager/items/{shirt['id']}").json()["reserved"] == "0"


def test_entfernter_auftrag_hinterlaesst_nichts(api, db_url, tenant_id):
    """Testbestellung (0.52): `remove_order` löscht Bewegungen und Stand des Auftrags."""
    import asyncio

    from auvo_erp.db import make_engine, make_sessionmaker
    from sqlalchemy import func, select

    from auvo_erp_lager.models import LagerMovement, LagerOrder

    shirt = item(api)
    receive(api, [(shirt["id"], "5")])
    o = confirmed_order(api, [(shirt["id"], 2)])
    delivery_note(api, o["id"])
    assert stock(api, shirt["id"]) == "3.000"

    async def go():
        engine = make_engine(db_url)
        try:
            async with make_sessionmaker(engine)() as session:
                session.info["tenant_id"] = tenant_id
                await auftraege.public.remove_order(session, o["id"])
                await session.commit()
                left = await session.scalar(
                    select(func.count())
                    .select_from(LagerMovement)
                    .where(LagerMovement.source_id == o["id"])
                )
                states = await session.scalar(select(func.count()).select_from(LagerOrder))
                return left, states
        finally:
            await engine.dispose()

    assert asyncio.run(go()) == (0, 0)
    detail = api.get(f"/api/lager/items/{shirt['id']}").json()
    assert (detail["stock"], detail["reserved"]) == ("5.000", "0")


# ---------- Teillieferungen (Aufträge 0.84) ----------


def level(api, item_id: str) -> tuple[str, str]:
    """Bestand und Reservierung."""
    card = api.get(f"/api/lager/items/{item_id}").json()
    return card["stock"], card["reserved"]


def last_note(o: dict) -> str:
    return next(d["id"] for d in o["documents"] if d["kind"] == "delivery_note")


def cancel_note(api, o: dict) -> dict:
    r = api.post(f"/api/auftraege/orders/{o['id']}/documents/{last_note(o)}/cancel")
    assert r.status_code == 200, r.text
    return r.json()


def test_teillieferung_bucht_nur_gelieferte_mengen(api):
    shirt, cap = item(api), item(api, name="Cap")
    receive(api, [(shirt["id"], "10"), (cap["id"], "4")])
    o = confirmed_order(api, [(shirt["id"], 5), (cap["id"], 2)])
    o = delivery_note(api, o["id"], (shirt["id"], 2))
    assert level(api, shirt["id"]) == ("8.000", "3.000")
    assert level(api, cap["id"]) == ("4.000", "2.000")
    state = api.get(f"/api/lager/orders/{o['id']}").json()
    assert state["state"] == "partial"
    assert [(x["quantity"], x["issued"]) for x in state["lines"]] == [
        ("5.000", "2.000"),
        ("2.000", "0"),
    ]
    o = delivery_note(api, o["id"], (shirt["id"], 1))
    assert level(api, shirt["id"]) == ("7.000", "2.000")

    # Storno eines Lieferscheins bucht nur dessen Mengen zurück
    o = cancel_note(api, o)
    assert level(api, shirt["id"]) == ("8.000", "3.000")
    assert order_movements(api, shirt["id"], o["id"]) == [
        ("issue", "-2.000", "Lieferschein"),
        ("issue", "-1.000", "Lieferschein"),
        ("issue", "1.000", "Lieferschein storniert"),
    ]
    delivery_note(api, o["id"])
    assert level(api, shirt["id"]) == ("5.000", "0")
    assert level(api, cap["id"]) == ("2.000", "0")
    assert api.get(f"/api/lager/orders/{o['id']}").json()["state"] == "issued"
    set_status(api, o["id"], "done")
    set_status(api, o["id"], "in_progress")
    set_status(api, o["id"], "cancelled")
    assert level(api, shirt["id"]) == ("10.000", "0") and stock(api, cap["id"]) == "4.000"


def test_storno_des_einzigen_lieferscheins_reserviert_wieder(api):
    shirt = item(api)
    receive(api, [(shirt["id"], "10")])
    o = confirmed_order(api, [(shirt["id"], 5)])
    o = cancel_note(api, delivery_note(api, o["id"]))
    assert level(api, shirt["id"]) == ("10.000", "5.000")
    assert api.get(f"/api/lager/orders/{o['id']}").json()["state"] == "reserved"
    delivery_note(api, o["id"], (shirt["id"], 4))
    assert level(api, shirt["id"]) == ("6.000", "1.000")


def test_rest_gilt_als_geliefert_oder_entfaellt(api):
    shirt = item(api)
    receive(api, [(shirt["id"], "10")])
    o = confirmed_order(api, [(shirt["id"], 5)])
    delivery_note(api, o["id"], (shirt["id"], 2))
    set_status(api, o["id"], "done", rest="dropped")
    assert level(api, shirt["id"]) == ("8.000", "0")
    set_status(api, o["id"], "in_progress")
    assert level(api, shirt["id"]) == ("8.000", "3.000")
    set_status(api, o["id"], "done", rest="delivered")
    assert level(api, shirt["id"]) == ("5.000", "0")
    set_status(api, o["id"], "in_progress")  # wieder offen: Rest ist nicht geliefert
    assert level(api, shirt["id"]) == ("8.000", "3.000")


def test_alte_auftraege_buchen_nach_dem_update_nichts(api, db_url, tenant_id):
    """Lieferschein von vor Aufträge 0.84: Auftrag bleibt ganz ausgebucht, auch wenn danach
    etwas geschieht."""
    from sqlalchemy import create_engine, text

    shirt = item(api)
    receive(api, [(shirt["id"], "10")])
    o = confirmed_order(api, [(shirt["id"], 3)])
    delivery_note(api, o["id"])
    engine = create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})
        conn.execute(text("DELETE FROM auftraege_delivery_lines"))
        conn.execute(text("UPDATE auftraege_documents SET number = NULL, delivery_date = NULL"))
    engine.dispose()
    assert level(api, shirt["id"]) == ("7.000", "0")
    api.patch(f"/api/auftraege/orders/{o['id']}", json={"notes": "nur eine Notiz"})
    set_status(api, o["id"], "in_progress")
    set_status(api, o["id"], "done")
    set_status(api, o["id"], "in_progress")
    assert level(api, shirt["id"]) == ("7.000", "0")
    assert api.get(f"/api/lager/orders/{o['id']}").json()["state"] == "issued"
    # wie bisher gleicht eine geänderte Menge sofort ab
    lines = [{"kind": "item", "item_id": shirt["id"], "quantity": 4}]
    assert api.patch(f"/api/auftraege/orders/{o['id']}", json={"lines": lines}).status_code == 200
    assert level(api, shirt["id"]) == ("6.000", "0")


def test_unbemerkte_teillieferung_wird_nicht_nachgebucht(api):
    shirt = item(api)
    receive(api, [(shirt["id"], "10")])
    o = confirmed_order(api, [(shirt["id"], 5)])
    auftraege.public.unregister_order_hook(MODULE_ID)
    try:
        delivery_note(api, o["id"], (shirt["id"], 2))
    finally:
        auftraege.public.register_order_hook(MODULE_ID, orders.OrderHook())
    assert level(api, shirt["id"]) == ("10.000", "0")
    delivery_note(api, o["id"])
    assert level(api, shirt["id"]) == ("10.000", "0")
    assert api.get(f"/api/lager/orders/{o['id']}").json()["state"] == "exempt"
