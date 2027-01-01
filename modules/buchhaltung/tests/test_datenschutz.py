"""Datenschutz (0.70): was das Modul für Auskunft und Löschung meldet."""

import uuid
from datetime import date

from sqlalchemy import create_engine, text
from test_fahrten import TODAY, trip


def plan(api, p: dict, **params) -> dict:
    r = api.get(f"/api/privacy/parties/{p['id']}/erasure", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def erase(api, p: dict, **params) -> dict:
    data = plan(api, p, **params)
    body = {"fingerprint": data["fingerprint"], "number": p["number"]} | params
    r = api.post(f"/api/privacy/parties/{p['id']}/erasure", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def items(data: dict, label: str) -> list[dict]:
    return [i for s in data["sections"] if s["label"] == label for i in s["items"]]


def access(api, p: dict, label: str) -> list[dict]:
    r = api.get(f"/api/privacy/parties/{p['id']}/access")
    assert r.status_code == 200, r.text
    return items(r.json(), label)


def test_fahrt_bleibt_als_nachweis(api):
    body = {"kind": "company", "company_name": "Ziel GmbH"}
    p = api.post("/api/parties", json=body).json()
    trip(api, party_id=p["id"])
    [entry] = access(api, p, "Fahrten")
    assert entry["fields"] == {"Ziel": "Beispielstadt", "Zweck": "Auslieferung"}
    data = plan(api, p)
    assert data["result"] == "lock" and data["locked_until"] == f"{TODAY.year + 8}-12-31"


def test_rechnung_zu_einem_anlagegut_bleibt(db_url, tenant_id, api):
    """Solange das Gut im Verzeichnis steht, belegt die Rechnung die Abschreibung."""
    supplier = api.post(
        "/api/parties",
        json={"kind": "company", "company_name": "Maschinen AG", "is_supplier": True},
    ).json()
    number, asset = str(uuid.uuid4()), str(uuid.uuid4())
    day = date(TODAY.year - 12, 5, 1)
    engine = create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})
        conn.execute(text("ALTER TABLE ei_invoices DISABLE TRIGGER USER"))
        conn.execute(
            text(
                "INSERT INTO ei_invoices (id, tenant_id, party_id, number, status, booked_at, "
                "invoice_date) VALUES (:i, :t, :p, 'E1', 'paid', now(), :d)"
            ),
            {"i": number, "t": tenant_id, "p": supplier["id"], "d": day},
        )
        conn.execute(text("ALTER TABLE ei_invoices ENABLE TRIGGER USER"))
    assert [s["items"] for s in api.get("/api/privacy/cleanup").json()] == [["Eingangsrechnung E1"]]

    insert = (
        "INSERT INTO bh_assets (id, tenant_id, name, asset_group, acquired_on, cost, method, "
        "invoice_id) VALUES (:a, :t, 'Presse', 'machine', :d, 100, 'linear', :i)"
    )
    with engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})
        conn.execute(text(insert), {"a": asset, "t": tenant_id, "d": day, "i": number})
    assert api.get("/api/privacy/cleanup").json() == []
    [entry] = items(plan(api, supplier), "Eingangsrechnungen")
    assert entry["keep"] and "gehört zu einem Anlagegut" in entry["reason"]
    # die Frist zählt ab dem Abgang
    with engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})
        conn.execute(
            text("UPDATE bh_assets SET disposed_on = :d, disposal = 'scrapped'"),
            {"d": date(TODAY.year - 9, 5, 1)},
        )
    assert len(api.get("/api/privacy/cleanup").json()) == 1
    engine.dispose()
