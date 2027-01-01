"""Datenschutz (0.70): was das Modul für Auskunft und Löschung meldet."""

import pytest
from sqlalchemy import create_engine, exc, text
from test_rechnungen import (  # noqa: F401 – company: Firmendaten für jeden Test
    FIRMA,
    TODAY,
    company,
    draft,
    finalized,
    party,
)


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


def test_rechnung_haelt_kunden_gesperrt(api):
    p = party(api)
    draft(api, p)
    inv = finalized(api, p)
    data = plan(api, p)
    assert data["result"] == "lock" and data["locked_until"] == f"{TODAY.year + 8}-12-31"
    assert [i["keep"] for i in items(data, "Rechnungen und Mahnungen")].count(True) == 1
    assert "noch offen" in data["blockers"][0]  # erst bezahlen oder stornieren

    url = f"/api/rechnungen/invoices/{inv['id']}"
    pay = {"paid_on": str(TODAY), "amount": inv["amount_due"]}
    assert api.post(f"{url}/payments", json=pay).status_code in (200, 201)
    [entry] = [i for i in access(api, p, "Rechnungen und Mahnungen") if inv["number"] in i["title"]]
    assert entry["files"] and entry["fields"]["Zahlungen"]

    assert erase(api, p)["kind"] == "locked"
    # Entwurf weg, Rechnung unverändert da, nichts Neues möglich
    left = api.get("/api/rechnungen/invoices", params={"party_id": p["id"]}).json()["items"]
    assert [i["number"] for i in left] == [inv["number"]]
    assert api.get(f"{url}/pdf").status_code == 200
    body = {"party_id": p["id"], "lines": [{"kind": "free", "name": "X"}]}
    r = api.post("/api/rechnungen/invoices", json=body)
    assert r.status_code == 409 and "gesperrt" in r.json()["detail"]


def test_ansprechpartner_auf_festgeschriebener_rechnung_loeschen(api):
    """Der Schutz festgeschriebener Rechnungen ließ das Leeren der Zuordnung nicht zu."""
    p = party(api, FIRMA | {"contacts": [{"last_name": "Alt"}, {"last_name": "Neu"}]})
    first, second = p["contacts"]
    inv = finalized(api, p, contact_id=first["id"])
    r = api.delete(f"/api/parties/{p['id']}/contacts/{first['id']}")
    assert r.status_code == 204, r.text
    data = api.get(f"/api/rechnungen/invoices/{inv['id']}").json()
    assert data["contact_id"] is None and data["number"] == inv["number"]
    # auch über den Datenschutz
    inv = finalized(api, p, contact_id=second["id"])
    r = api.post(f"/api/privacy/parties/{p['id']}/contacts/{second['id']}/erasure")
    assert r.status_code == 200, r.text


def pay(api, inv: dict) -> None:
    r = api.post(
        f"/api/rechnungen/invoices/{inv['id']}/payments",
        json={"paid_on": str(TODAY), "amount": inv["amount_due"]},
    )
    assert r.status_code in (200, 201), r.text


def test_alte_rechnungen_nach_freigabe_loeschen(db_url, tenant_id, api):
    p = party(api)
    old, new = finalized(api, p), finalized(api, p)
    pay(api, old)
    assert cleanup(api, "documents") == []
    make_older(db_url, tenant_id, "rechnungen_invoices", "invoice_date", 9, f"id = '{old['id']}'")
    # bezahlt erst dieses Jahr: die Zahlung verlängert die Frist
    assert cleanup(api, "documents") == []
    make_older(db_url, tenant_id, "rechnungen_payments", "paid_on", 9)
    [found] = cleanup(api, "documents")
    assert found["items"] == [f"Rechnung {old['number']}"]
    assert approve(api, found) == {"done": 1, "failed": []}
    assert api.get(f"/api/rechnungen/invoices/{old['id']}").status_code == 404
    assert api.get(f"/api/rechnungen/invoices/{new['id']}/pdf").status_code == 200
    [entry] = api.get("/api/privacy/erasures").json()
    assert (entry["kind"], entry["counts"]) == ("documents", {"Rechnungen und Mahnungen": 1})
    # ein zweites Mal gilt die Freigabe nicht mehr
    assert approve(api, found)["done"] == 0


def test_storno_und_rechnung_laufen_gemeinsam_ab(db_url, tenant_id, api):
    p = party(api)
    inv = finalized(api, p)
    r = api.post(f"/api/rechnungen/invoices/{inv['id']}/cancel", json={"reason": "Test"})
    assert r.status_code in (200, 201), r.text
    make_older(db_url, tenant_id, "rechnungen_invoices", "invoice_date", 9, f"id = '{inv['id']}'")
    assert cleanup(api, "documents") == []
    make_older(
        db_url, tenant_id, "rechnungen_invoices", "invoice_date", 9, f"cancels_id = '{inv['id']}'"
    )
    [found] = cleanup(api, "documents")
    assert len(found["items"]) == 2
    assert approve(api, found) == {"done": 1, "failed": []}


def test_gesperrter_kunde_geht_nach_ablauf_ganz(db_url, tenant_id, api):
    p = party(api)
    inv = finalized(api, p)
    pay(api, inv)
    assert erase(api, p)["kind"] == "locked"
    assert cleanup(api, "locked") == []
    make_older(db_url, tenant_id, "rechnungen_invoices", "invoice_date", 9)
    make_older(db_url, tenant_id, "rechnungen_payments", "paid_on", 9)
    make_older(db_url, tenant_id, "parties", "locked_until", 9)
    found = cleanup(api, "locked")
    assert [s["party_id"] for s in found] == [p["id"]]
    assert approve(api, *found) == {"done": 1, "failed": []}
    assert api.get(f"/api/parties/{p['id']}").status_code == 404
    assert api.get("/api/rechnungen/invoices").json()["total"] == 0


def test_datenbank_schuetzt_bis_zum_ablauf(db_url, tenant_id, api):
    """Auch an der Anwendung vorbei lässt sich nichts vorher löschen oder später ändern."""
    inv = finalized(api, party(api))
    engine = create_engine(db_url)

    def run(query: str) -> None:
        with engine.begin() as conn:
            conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})
            conn.execute(text(query), {"i": inv["id"]})

    files = "DELETE FROM rechnungen_invoice_files WHERE invoice_id = :i"
    delete = "DELETE FROM rechnungen_invoices WHERE id = :i"
    # letzter Tag, der noch nicht abgelaufen ist: 1.1. vor acht Jahren
    years = f"date '{TODAY.year - 8}-01-01'"
    make_older(db_url, tenant_id, "rechnungen_invoices", "invoice_date", 0)
    with engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})
        conn.execute(text("ALTER TABLE rechnungen_invoices DISABLE TRIGGER USER"))
        conn.execute(text(f"UPDATE rechnungen_invoices SET invoice_date = {years}"))
        conn.execute(text("ALTER TABLE rechnungen_invoices ENABLE TRIGGER USER"))
    with pytest.raises(exc.DBAPIError, match="GoBD"):
        run(delete)
    make_older(db_url, tenant_id, "rechnungen_invoices", "invoice_date", 1)
    with pytest.raises(exc.DBAPIError, match="unveränderbar"):
        run("UPDATE rechnungen_invoices SET total_gross = 1 WHERE id = :i")
    run(files)
    run(delete)
    engine.dispose()
