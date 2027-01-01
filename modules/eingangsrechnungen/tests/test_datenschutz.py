"""Datenschutz (0.70): was das Modul für Auskunft und Löschung meldet."""

from sqlalchemy import create_engine, text
from test_eingangsrechnungen import TODAY, booked, draft, pay, sql, supplier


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


def cleanup(api, kind: str) -> list[dict]:
    r = api.get("/api/privacy/cleanup")
    assert r.status_code == 200, r.text
    return [s for s in r.json() if s["kind"] == kind]


def approve(api, *found: dict) -> dict:
    items = [{k: s[k] for k in ("kind", "party_id", "fingerprint")} for s in found]
    r = api.post("/api/privacy/cleanup", json={"items": items})
    assert r.status_code == 200, r.text
    return r.json()


def make_older(db_url, tenant_id, table: str, column: str, years: int, where: str = "true"):
    """Belege altern lassen; der Schutz ist dafür kurz aus."""
    engine = create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})
        conn.execute(text(f"ALTER TABLE {table} DISABLE TRIGGER USER"))
        conn.execute(
            text(
                f"UPDATE {table} SET {column} = {column} - make_interval(years => {years}) "
                f"WHERE {where}"
            )
        )
        conn.execute(text(f"ALTER TABLE {table} ENABLE TRIGGER USER"))
    engine.dispose()


def test_belege_eines_lieferanten(api):
    p = supplier(api)
    inv = booked(api, p)
    draft(api, p, supplier_number="RE-4712")
    data = plan(api, p)
    assert "noch offen" in data["blockers"][0]
    assert pay(api, inv, inv["total_gross"]).status_code in (200, 201)
    data = plan(api, p)
    assert not data["blockers"] and data["locked_until"] == f"{TODAY.year + 8}-12-31"
    assert {i["title"]: i["keep"] for i in items(data, "Eingangsrechnungen")} == {
        f"Eingangsrechnung {inv['number']}": True,
        "Eingangsrechnung RE-4712": False,
        # gelernt beim Buchen, bleibt beim gesperrten Lieferanten
        **{
            i["title"]: True
            for i in items(data, "Eingangsrechnungen")
            if i["title"].startswith("Gelernte")
        },
    }
    assert erase(api, p)["kind"] == "locked"
    left = api.get("/api/eingangsrechnungen/invoices", params={"party_id": p["id"]}).json()
    assert [i["number"] for i in left["items"]] == [inv["number"]]


def test_nur_entwurf_wird_ganz_geloescht(api):
    p = supplier(api)
    draft(api, p)
    assert erase(api, p)["kind"] == "deleted"
    assert api.get(f"/api/parties/{p['id']}").status_code == 404


def test_gelernte_zuordnung_haelt_die_loeschung_nicht_auf(db_url, tenant_id, api):
    p = supplier(api)
    sql(
        db_url,
        "INSERT INTO ei_account_rules (id, tenant_id, party_id, key, account) "
        "VALUES (gen_random_uuid(), :t, :p, 'porto', '4910') RETURNING id",
        {"t": tenant_id, "p": p["id"]},
    )
    assert plan(api, p)["result"] == "delete"
    assert erase(api, p)["kind"] == "deleted"


def test_alte_belege_nach_freigabe_loeschen(db_url, tenant_id, api):
    p = supplier(api)
    inv = booked(api, p)
    assert pay(api, inv, inv["total_gross"]).status_code in (200, 201)
    make_older(db_url, tenant_id, "ei_invoices", "invoice_date", 9)
    make_older(db_url, tenant_id, "ei_payments", "paid_on", 9)
    [found] = cleanup(api, "documents")
    assert found["items"] == [f"Eingangsrechnung {inv['number']}"]
    assert approve(api, found) == {"done": 1, "failed": []}
    assert api.get(f"/api/eingangsrechnungen/invoices/{inv['id']}").status_code == 404
    assert api.get(f"/api/parties/{p['id']}").status_code == 200
