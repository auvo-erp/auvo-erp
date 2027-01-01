"""Aufträge 0.5: Haken für andere Module (z. B. Lager) und offene Artikelmengen."""

import pytest
from test_auftraege import article, confirmed, order, party

from auvo_erp_auftraege import public


class Recorder:
    def __init__(self):
        self.calls: list[tuple] = []

    async def order_changed(self, session, order, *, event, new_delivery_note):
        items = {
            str(ln.item_id): f"{ln.quantity.normalize():f}"
            for ln in order.lines
            if ln.kind == "item"
        }
        self.calls.append((event, order.status, order.delivery_notes, new_delivery_note, items))
        return [f"Hinweis zu {event}"] if event == "delivery_note" else []


@pytest.fixture
def recorder():
    rec = Recorder()
    public.register_order_hook("pruef", rec)  # Prüfmodul ist in den Tests aktiv
    yield rec
    public.unregister_order_hook("pruef")


def test_haken_bei_aenderung_status_und_lieferschein(api, recorder):
    p = party(api)
    shirt = article(api)
    lines = [{"kind": "item", "item_id": shirt["id"], "quantity": 3}]
    draft = order(api, p, lines=lines)
    assert recorder.calls == []  # Anlegen eines Entwurfs meldet nichts
    url = f"/api/auftraege/orders/{draft['id']}"
    assert api.post(f"{url}/confirm").status_code == 200
    r = api.patch(url, json={"lines": [{"kind": "item", "item_id": shirt["id"], "quantity": 5}]})
    assert r.status_code == 200 and r.json()["warnings"] == []
    r = api.post(f"{url}/documents", json={"kind": "delivery_note"})
    assert r.json()["warnings"] == ["Hinweis zu delivery_note"]
    note = next(d for d in r.json()["documents"] if d["kind"] == "delivery_note")
    api.post(f"{url}/documents/{note['id']}/cancel")
    api.post(f"{url}/status", json={"status": "done"})
    assert recorder.calls == [
        ("status", "confirmed", 0, False, {shirt["id"]: "3"}),
        ("updated", "confirmed", 0, False, {shirt["id"]: "5"}),
        ("delivery_note", "confirmed", 1, True, {shirt["id"]: "5"}),
        ("delivery_cancelled", "confirmed", 0, False, {shirt["id"]: "5"}),
        ("status", "done", 0, False, {shirt["id"]: "5"}),
    ]


def test_haken_nur_wenn_modul_aktiv(api, recorder):
    public.unregister_order_hook("pruef")
    public.register_order_hook("nicht-installiert", recorder)
    try:
        o = confirmed(api, party(api))
        api.post(f"/api/auftraege/orders/{o['id']}/status", json={"status": "done"})
        assert recorder.calls == []
    finally:
        public.unregister_order_hook("nicht-installiert")


def test_offene_artikelmengen(api):
    p = party(api)
    shirt, cap = article(api), article(api, name="Cap")
    lines = [
        {"kind": "item", "item_id": shirt["id"], "quantity": 2},
        {"kind": "item", "item_id": shirt["id"], "quantity": 1},
        {"kind": "item", "item_id": cap["id"], "quantity": 4},
        {"kind": "free", "name": "Versand", "unit_price_gross": 5},
    ]
    a = confirmed(api, p, lines=lines, delivery_date="2026-12-20")
    order(api, p, lines=lines)  # Entwurf zählt nicht
    done = confirmed(api, p, lines=lines)
    api.post(f"/api/auftraege/orders/{done['id']}/status", json={"status": "done"})
    r = api.get("/api/pruef/open-items")
    assert r.status_code == 200, r.text
    assert r.json() == [
        {"number": a["number"], "notes": 0, "items": {shirt["id"]: "3.000", cap["id"]: "4.000"}}
    ]
    assert api.get("/api/pruef/open-items", params={"item_id": cap["id"]}).json()[0]["number"]


def _remove(db_url, tenant_id, order_id: str):
    """`public.remove_order` in einer eigenen Sitzung des Test-Mandanten (wie der Shop-Befehl)."""
    import asyncio

    from auvo_erp.db import make_engine, make_sessionmaker

    async def go():
        engine = make_engine(db_url)
        try:
            async with make_sessionmaker(engine)() as session:
                session.info["tenant_id"] = tenant_id
                label = await public.remove_order(session, order_id)
                await session.commit()
                return label
        finally:
            await engine.dispose()

    return asyncio.run(go())


def test_auftrag_endgueltig_entfernen(api, recorder, db_url, tenant_id):
    shirt = article(api)
    o = confirmed(api, party(api), lines=[{"kind": "item", "item_id": shirt["id"], "quantity": 2}])
    url = f"/api/auftraege/orders/{o['id']}"
    assert api.post(f"{url}/documents", json={"kind": "delivery_note"}).status_code == 200
    recorder.calls.clear()
    assert _remove(db_url, tenant_id, o["id"]) == o["number"]
    assert [c[0] for c in recorder.calls] == ["deleted"]
    assert api.get(url).status_code == 404
    log = api.get("/api/audit", params={"entity_type": "auftraege.order", "entity_id": o["id"]})
    assert "auftraege.order.removed" in [e["action"] for e in log.json()["items"]]


def test_abgerechneter_auftrag_bleibt(api, db_url, tenant_id):
    from sqlalchemy import create_engine, text

    o = confirmed(api, party(api))
    engine = create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})
        conn.execute(
            text("UPDATE auftraege_orders SET invoiced_at = now() WHERE id = :i"), {"i": o["id"]}
        )
    engine.dispose()
    with pytest.raises(ValueError, match="abgerechnet"):
        _remove(db_url, tenant_id, o["id"])
    assert api.get(f"/api/auftraege/orders/{o['id']}").status_code == 200
