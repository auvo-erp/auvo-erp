"""Zeiten über die API: Stoppuhr, Nachtragen, Auftrag mit Ergebnis, Auswertung, Rechte."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from auvo_erp import core_api
from auvo_erp.testing import CSRF, add_user, login, make_app
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from auvo_erp_zeiten import service

Z = "/api/zeiten"
TODAY = service.today()


def ok(r, code=200):
    assert r.status_code == code, r.text
    return r.json() if r.content else None


def day(n: int = 0) -> str:
    return (TODAY - timedelta(days=n)).isoformat()


def activity(api, name="Montage") -> str:
    return next(a["id"] for a in ok(api.get(f"{Z}/activities")) if a["name"] == name)


def add(api, minutes=60, name="Montage", **values) -> dict:
    body = {"day": day(), "minutes": minutes, "activity_id": activity(api, name)} | values
    return ok(api.post(f"{Z}/entries", json=body), 201)


def party(api, name="Brandt GmbH") -> str:
    return ok(api.post("/api/parties", json={"kind": "company", "company_name": name}), 201)["id"]


def order(api, party_id: str, price="119.00", confirm=True, **line) -> dict:
    line = {"kind": "free", "name": "Beschriftung", "quantity": 1, "unit_price_gross": price} | line
    body = {"party_id": party_id, "subject": "Transporter", "lines": [line]}
    o = ok(api.post("/api/auftraege/orders", json=body), 201)
    return ok(api.post(f"/api/auftraege/orders/{o['id']}/confirm")) if confirm else o


def finish(api, o: dict) -> dict:
    return ok(api.post(f"/api/auftraege/orders/{o['id']}/status", json={"status": "done"}))


def set_rate(api, value) -> None:
    ok(api.put("/api/modules/zeiten/settings", json={"values": {"hourly_rate": value}}))


def times(api, o: dict) -> dict:
    return ok(api.get(f"{Z}/orders/{o['id']}"))


def start(api, code=201, **body):
    return ok(api.post(f"{Z}/timer/start", json=body), code)


def rewind(db_url: str, minutes: int) -> None:
    """Die laufende Uhr so stellen, als wäre sie früher gestartet."""
    engine = create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(
            text("SELECT set_config('app.tenant_id', (SELECT id::text FROM tenants), true)")
        )
        conn.execute(
            text(
                "UPDATE zeiten_entries SET started_at = started_at - make_interval(mins => :m) "
                "WHERE minutes IS NULL"
            ),
            {"m": minutes},
        )
    engine.dispose()


def test_migration_und_rls(db_url):
    engine = create_engine(db_url)
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), core_api.Base.metadata)
        rls = conn.execute(
            text(
                "SELECT bool_and(relrowsecurity AND relforcerowsecurity), count(*) FROM pg_class "
                "WHERE relname IN ('zeiten_activities', 'zeiten_entries', 'zeiten_plans')"
            )
        ).one()
    engine.dispose()
    assert [d for d in diff if "zeiten_" in repr(d)] == [], diff
    assert tuple(rls) == (True, 3)


# ---------- Stoppuhr ----------


def test_stoppuhr(api, db_url):
    assert ok(api.get(f"{Z}/timer"))["entry"] is None
    ok(api.post(f"{Z}/timer/stop", json={}), 409)
    first = start(api)["entry"]
    assert first["minutes"] is None and first["activity"] == "Ausführung"
    assert ok(api.get(f"{Z}/entries"))["total"] == 0  # läuft noch
    rewind(db_url, 90)
    # eine neue Uhr hält die alte an
    second = start(api, activity_id=activity(api), note="Halle")["entry"]
    [saved] = ok(api.get(f"{Z}/entries"))["entries"]
    assert (saved["id"], saved["minutes"]) == (first["id"], 90)
    # Vorgabe ist die zuletzt benutzte Tätigkeit, eine Minute ist das Mindeste
    stopped = ok(api.post(f"{Z}/timer/stop", json={}))
    assert (stopped["id"], stopped["minutes"]) == (second["id"], 1)
    assert start(api)["entry"]["activity"] == "Montage"


def test_vergessene_uhr(api, db_url):
    p = party(api)
    entry = start(api)["entry"]
    # Bezug nachtragen, während sie läuft
    body = {"activity_id": activity(api, "Büro"), "party_id": p, "note": " Ablage "}
    entry = ok(api.put(f"{Z}/timer", json=body))["entry"]
    assert (entry["activity"], entry["party_name"], entry["note"]) == (
        "Büro",
        "Brandt GmbH",
        "Ablage",
    )
    rewind(db_url, 11 * 60)
    assert "über 10 Stunden" in api.post(f"{Z}/timer/stop", json={}).json()["detail"]
    ok(api.post(f"{Z}/timer/start", json={}), 409)
    assert ok(api.get(f"{Z}/timer"))["entry"]["id"] == entry["id"]  # nichts verloren
    assert ok(api.post(f"{Z}/timer/stop", json={"minutes": 45}))["minutes"] == 45
    # verwerfen
    running = start(api)["entry"]
    ok(api.put(f"{Z}/entries/{running['id']}", json=body | {"day": day(), "minutes": 5}), 409)
    ok(api.delete(f"{Z}/entries/{running['id']}"), 204)
    assert ok(api.get(f"{Z}/timer"))["entry"] is None


# ---------- Nachtragen ----------


def test_nachtragen_und_aendern(api):
    a, b = party(api), party(api, "Muster KG")
    e = add(api, 90, party_id=a, start="09:15", note="Schild")
    # als Zeitpunkt vergleichen: die Zeitzone der Antwort hängt von der Datenbank ab
    started = datetime.fromisoformat(e["started_at"]).astimezone(ZoneInfo("Europe/Berlin"))
    assert f"{started:%H:%M}" == "09:15" and e["own"] is True
    body = {"day": day(1), "minutes": 30, "activity_id": e["activity_id"], "party_id": b}
    e = ok(api.put(f"{Z}/entries/{e['id']}", json=body))
    assert (e["day"], e["minutes"], e["started_at"], e["party_name"], e["note"]) == (
        day(1),
        30,
        None,
        "Muster KG",
        None,
    )
    add(api, 15, "Büro")
    data = ok(api.get(f"{Z}/entries"))
    assert (data["total"], data["minutes"], data["entries"][0]["activity"]) == (2, 45, "Büro")
    assert ok(api.get(f"{Z}/entries", params={"party_id": b}))["minutes"] == 30
    assert ok(api.get(f"{Z}/entries", params={"until": day(1)}))["minutes"] == 30
    ok(api.delete(f"{Z}/entries/{e['id']}"), 204)
    assert ok(api.get(f"{Z}/entries"))["total"] == 1


@pytest.mark.parametrize(
    "values",
    [
        {"minutes": 0},
        {"minutes": 1441},
        {"day": (TODAY + timedelta(days=1)).isoformat()},
        {"activity_id": "00000000-0000-0000-0000-000000000000"},
        {"party_id": "00000000-0000-0000-0000-000000000000"},
        {"order_id": "00000000-0000-0000-0000-000000000000"},
    ],
)
def test_falsche_eingaben(api, values):
    body = {"day": day(), "minutes": 10, "activity_id": activity(api)} | values
    ok(api.post(f"{Z}/entries", json=body), 422)


def test_taetigkeiten(api):
    names = [a["name"] for a in ok(api.get(f"{Z}/activities"))]
    assert names == list(service.DEFAULT_ACTIVITIES)
    new = ok(api.post(f"{Z}/activities", json={"name": "Einkauf"}), 201)
    ok(api.post(f"{Z}/activities", json={"name": "Einkauf"}), 409)
    e = add(api, 10, "Einkauf")
    url = f"{Z}/activities/{new['id']}"
    ok(api.put(url, json={"name": "Besorgung", "active": False}))
    # alte Zeiten behalten die ausgeblendete Tätigkeit, neue nicht
    body = {"day": day(), "minutes": 20, "activity_id": new["id"]}
    assert ok(api.put(f"{Z}/entries/{e['id']}", json=body))["activity"] == "Besorgung"
    ok(api.post(f"{Z}/entries", json=body), 422)
    assert start(api)["entry"]["activity"] == "Ausführung"
    rest = [a for a in ok(api.get(f"{Z}/activities")) if a["active"]]
    for a in rest[1:]:
        ok(api.put(f"{Z}/activities/{a['id']}", json={"name": a["name"], "active": False}))
    last = {"name": rest[0]["name"], "active": False}
    ok(api.put(f"{Z}/activities/{rest[0]['id']}", json=last), 409)


# ---------- Auftrag ----------


def test_ergebnis_am_auftrag(api):
    p = party(api)
    o = order(api, p, "238.00")
    e = add(api, 90, order_id=o["id"])
    assert (e["party_id"], e["order_number"], e["order_subject"]) == (p, o["number"], "Transporter")
    # ohne Stundensatz kein Gewinn, aber was je Stunde übrig bleibt
    t = times(api, o)
    assert (t["value"], t["material"], t["labor"], t["profit"], t["per_hour"]) == (
        "200.00",
        "0",
        None,
        None,
        "133.33",
    )
    set_rate(api, "60")
    add(api, 30, "Ausführung", order_id=o["id"])
    set_rate(api, "80")  # die zweite Zeit behält 60, die erste ohne eigenen Satz bekommt 80
    t = times(api, o)
    assert (t["minutes"], t["labor"], t["profit"], t["per_hour"]) == (
        120,
        "150.00",
        "50.00",
        "100.00",
    )
    assert [(a["name"], a["minutes"]) for a in t["activities"]] == [
        ("Montage", 90),
        ("Ausführung", 30),
    ]
    url = f"{Z}/orders/{o['id']}/plan"
    assert ok(api.put(url, json={"minutes": 150}))["planned"] == 150
    assert ok(api.put(url, json={"minutes": 100}))["planned"] == 100
    assert ok(api.put(url, json={"minutes": None}))["planned"] is None


def test_material_und_kleinunternehmer(api):
    company = ok(api.get("/api/company"))
    ok(api.put("/api/company", json=company | {"small_business": True}))
    item = {"name": "Folie", "price_gross": "20.00", "purchase_price_net": "10.00", "unit": "C62"}
    i = ok(api.post("/api/artikel/items", json=item), 201)
    o = order(api, party(api), "50.00", kind="item", item_id=i["id"], quantity=2)
    set_rate(api, "40")
    add(api, 60, order_id=o["id"])
    t = times(api, o)
    assert (t["gross"], t["value"], t["material"], t["rest"], t["profit"]) == (
        True,
        "100.00",
        "23.80",
        "76.20",
        "36.20",
    )
    assert t["material_estimated"] is True


def test_auftrag_aendert_sich(api):
    a, b = party(api), party(api, "Muster KG")
    o = order(api, a, confirm=False)
    add(api, 20, order_id=o["id"])
    line = {"kind": "free", "name": "Schild", "quantity": 1, "unit_price_gross": "10.00"}
    ok(api.patch(f"/api/auftraege/orders/{o['id']}", json={"party_id": b, "lines": [line]}))
    assert ok(api.get(f"{Z}/entries"))["entries"][0]["party_id"] == b
    assert ok(api.get(f"{Z}/entries"))["entries"][0]["order_number"] == "Entwurf"
    # Entwurf gelöscht: die Zeit bleibt beim Kunden
    ok(api.delete(f"/api/auftraege/orders/{o['id']}"), 204)
    [e] = ok(api.get(f"{Z}/entries"))["entries"]
    assert (e["order_id"], e["party_id"]) == (None, b)


def test_hinweis_wenn_die_uhr_noch_laeuft(api):
    o = order(api, party(api))
    start(api, order_id=o["id"])
    assert "läuft noch die Stoppuhr" in str(finish(api, o))


def test_auswahl_der_auftraege(api):
    p = party(api)
    a, b = order(api, p), order(api, p)
    finish(api, a)
    found = ok(api.get(f"{Z}/order-choices"))
    assert [(o["number"], o["party_name"]) for o in found] == [(b["number"], "Brandt GmbH")]
    assert len(ok(api.get(f"{Z}/order-choices", params={"q": "Brandt"}))) == 2
    assert [o["id"] for o in ok(api.get(f"{Z}/order-choices", params={"q": a["number"]}))] == [
        a["id"]
    ]


# ---------- Auswertung ----------


def test_auswertung(api):
    p = party(api)
    o, still_open = order(api, p, "119.00"), order(api, p)
    set_rate(api, "50")
    add(api, 60, order_id=o["id"])
    add(api, 30, order_id=still_open["id"])
    add(api, 45, "Büro")
    add(api, 600, day="2020-01-01")
    finish(api, o)
    period = {"since": day(7), "until": day()}
    r = ok(api.get(f"{Z}/report", params=period))
    assert (r["minutes"], r["order_minutes"]) == (135, 90)
    assert [(x["name"], x["minutes"]) for x in r["activities"]] == [("Montage", 90), ("Büro", 45)]
    assert [(x["name"], x["minutes"]) for x in r["parties"]] == [
        ("Brandt GmbH", 90),
        ("Ohne Kunde", 45),
    ]
    monday = (TODAY - timedelta(days=TODAY.weekday())).isoformat()
    assert r["weeks"] == [{"start": monday, "minutes": 135, "order_minutes": 90}]
    assert r["months"][0]["start"] == TODAY.replace(day=1).isoformat()
    [row] = ok(api.get(f"{Z}/report/orders", params=period))["orders"]
    assert (row["number"], row["minutes"], row["profit"]) == (o["number"], 60, "50.00")
    empty = ok(api.get(f"{Z}/report", params={"since": "2019-01-01", "until": "2019-12-31"}))
    assert (empty["minutes"], empty["weeks"]) == (0, [])


def test_csv(api):
    add(api, 90, note="=SUMME(A1)", start="08:00")
    r = api.get(f"{Z}/entries.csv", params={"since": day()})
    assert r.content.startswith(b"\xef\xbb\xbf")
    row = r.content.decode("utf-8-sig").splitlines()[1].split(";")
    assert row[:5] == [f"{TODAY:%d.%m.%Y}", "08:00", "1,50", "90", "Montage"]
    assert row[7] == "'=SUMME(A1)"


# ---------- Rechte, Datenschutz ----------


def test_rechte(api, db_url, tenant_id, module_candidates):
    o = order(api, party(api))
    e = add(api, 60, order_id=o["id"])
    user = add_user(db_url, tenant_id, "team@example.com", name="Team")
    rights = {"name": "Team", "permissions": ["zeiten.read", "zeiten.write"]}
    role = ok(api.post("/api/access/roles", json=rights), 201)
    ok(api.put(f"/api/access/users/{user}/roles", json={"role_ids": [role["id"]]}))
    with TestClient(make_app(db_url, module_candidates), headers=CSRF) as other:
        login(other, "team@example.com")
        [seen] = ok(other.get(f"{Z}/entries"))["entries"]
        # ohne Recht auf Aufträge keine Nummer, fremde Zeiten nur ansehen
        assert (seen["own"], seen["order_id"], seen["order_number"]) == (False, None, None)
        ok(other.delete(f"{Z}/entries/{e['id']}"), 403)
        ok(other.get(f"{Z}/orders/{o['id']}"), 403)
        ok(other.get(f"{Z}/report/orders", params={"since": day(), "until": day()}), 403)
        body = {"day": day(), "minutes": 5, "activity_id": e["activity_id"], "order_id": o["id"]}
        ok(other.post(f"{Z}/entries", json=body), 422)
        # jeder hat seine eigene Uhr
        start(api)
        start(other)
        assert (
            ok(other.get(f"{Z}/timer"))["entry"]["id"] != ok(api.get(f"{Z}/timer"))["entry"]["id"]
        )


def test_datenschutz(api):
    p = ok(api.post("/api/parties", json={"kind": "company", "company_name": "Brandt"}), 201)
    add(api, 90, party_id=p["id"], note="bei Brandt")
    url = f"/api/privacy/parties/{p['id']}"
    [section] = [
        s for s in ok(api.get(f"{url}/access"))["sections"] if s["label"] == "Arbeitszeiten"
    ]
    assert section["items"][0]["fields"] == {"Notiz": "bei Brandt"}
    plan = ok(api.get(f"{url}/erasure"))
    body = {"fingerprint": plan["fingerprint"], "number": p["number"]}
    assert ok(api.post(f"{url}/erasure", json=body))["kind"] == "deleted"
    [e] = ok(api.get(f"{Z}/entries"))["entries"]
    assert (e["party_id"], e["note"], e["minutes"]) == (None, None, 90)
