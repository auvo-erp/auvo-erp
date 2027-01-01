"""Aufgaben über die API: Anlegen, Erledigen, Wiederholung, Bezug, Angebote nachfassen, Rechte."""

import uuid
from datetime import date, timedelta

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from auvo_erp import core_api
from auvo_erp.testing import CSRF, add_user, assign_role, login, make_app
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from auvo_erp_aufgaben import service

TASKS = "/api/aufgaben/tasks"
TODAY = service.today()
CUSTOMER = {"kind": "company", "company_name": "Brandt Logistik GmbH", "is_customer": True}


def day(n: int) -> str:
    return (TODAY + timedelta(days=n)).isoformat()


def ok(r, code=200):
    assert r.status_code == code, r.text
    return r.json() if r.content else None


def add(api, title="Anrufen", **values) -> dict:
    return ok(api.post(TASKS, json={"title": title} | values), 201)


def titles(api, **params) -> list[str]:
    return [t["title"] for t in ok(api.get(TASKS, params=params))["tasks"]]


def party(api) -> dict:
    return ok(api.post("/api/parties", json=CUSTOMER), 201)


# ---------- Datenbank ----------


def menu_count(api) -> int:
    return ok(api.get("/api/menu/counts"))["/aufgaben"]


def test_migration_und_rls(db_url):
    engine = create_engine(db_url)
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), core_api.Base.metadata)
        rls = conn.execute(
            text(
                "SELECT relrowsecurity AND relforcerowsecurity FROM pg_class "
                "WHERE relname = 'aufgaben_tasks'"
            )
        ).scalar()
    engine.dispose()
    assert [d for d in diff if "aufgaben_" in repr(d)] == [], diff
    assert rls is True


# ---------- Rhythmus ----------


@pytest.mark.parametrize(
    ("planned", "repeat", "wanted", "after", "expected"),
    [
        ("2026-01-05", "daily", 5, "2026-01-05", "2026-01-06"),
        ("2026-01-05", "daily", 5, "2026-01-09", "2026-01-10"),
        ("2026-01-05", "weekly", 5, "2026-01-05", "2026-01-12"),
        ("2026-01-05", "weekly", 5, "2026-01-12", "2026-01-19"),  # verpasste überspringen
        ("2026-01-05", "weekly", 5, "2026-01-02", "2026-01-12"),  # vorzeitig erledigt
        ("2026-01-31", "monthly", 31, "2026-01-31", "2026-02-28"),
        ("2026-02-28", "monthly", 31, "2026-02-28", "2026-03-31"),
        ("2026-12-15", "monthly", 15, "2027-02-20", "2027-03-15"),
        ("2028-02-29", "yearly", 29, "2028-02-29", "2029-02-28"),
        ("2031-02-28", "yearly", 29, "2031-03-01", "2032-02-29"),
    ],
)
def test_naechster_termin(planned, repeat, wanted, after, expected):
    d = date.fromisoformat
    assert service.next_due(d(planned), repeat, wanted, d(after)) == d(expected)


def test_wiederholung_entsteht_beim_erledigen(api):
    t = add(api, "Presse warten", due=day(-1), repeat="weekly", note="Öl")
    ok(api.post(f"{TASKS}/{t['id']}/move", json={"due": day(2)}))
    done = ok(api.post(f"{TASKS}/{t['id']}/done"))
    assert done["done_at"]
    # verschoben ändert den Rhythmus nicht: eine Woche nach dem geplanten Tag
    [following] = ok(api.get(TASKS))["tasks"]
    assert (following["due"], following["repeat"], following["note"]) == (day(6), "weekly", "Öl")
    # doppelt abhaken legt keinen zweiten Termin an
    ok(api.post(f"{TASKS}/{t['id']}/done"))
    assert ok(api.get(TASKS))["total"] == 1
    # zurücknehmen entfernt den neuen Termin wieder
    ok(api.post(f"{TASKS}/{t['id']}/reopen"))
    assert [x["id"] for x in ok(api.get(TASKS))["tasks"]] == [t["id"]]
    # ist der nächste Termin schon erledigt, geht es nicht mehr
    ok(api.post(f"{TASKS}/{t['id']}/done"))
    [following] = ok(api.get(TASKS))["tasks"]
    ok(api.post(f"{TASKS}/{following['id']}/done"))
    assert api.post(f"{TASKS}/{t['id']}/reopen").status_code == 409


# ---------- Liste ----------


def test_reihenfolge_filter_und_zahl_im_menue(api):
    add(api, "ohne Datum")
    add(api, "später", due=day(20))
    add(api, "heute normal", due=day(0), due_time="09:00")
    add(api, "heute wichtig", due=day(0), important=True)
    late = add(api, "überfällig", due=day(-3))
    assert titles(api) == ["überfällig", "heute wichtig", "heute normal", "später", "ohne Datum"]
    assert titles(api, view="due") == ["überfällig", "heute wichtig", "heute normal"]
    assert titles(api, q="WICHTIG") == ["heute wichtig"]
    assert menu_count(api) == 3
    ok(api.post(f"{TASKS}/{late['id']}/done"))
    assert titles(api, view="done") == ["überfällig"]
    assert menu_count(api) == 2
    assert api.post(f"{TASKS}/{late['id']}/move", json={"due": day(1)}).status_code == 409


def test_aendern_pruefen_loeschen(api):
    p = party(api)
    t = add(api, "  Anrufen  ", party_id=p["id"])
    assert (t["title"], t["party_name"]) == ("Anrufen", "Brandt Logistik GmbH")
    assert titles(api, party_id=p["id"]) == ["Anrufen"]
    for bad in ({"title": " "}, {"repeat": "weekly"}, {"due_time": "10:00"}, {"repeat": "x"}):
        assert api.post(TASKS, json={"title": "x"} | bad).status_code == 422, bad
    assert api.post(TASKS, json={"title": "x", "party_id": str(uuid.uuid4())}).status_code == 422
    new = {"title": "Mailen", "due": day(1), "due_time": "10:30", "important": True}
    changed = ok(api.put(f"{TASKS}/{t['id']}", json=new))
    assert (changed["due_time"], changed["important"], changed["party_id"]) == (
        "10:30:00",
        True,
        None,
    )
    ok(api.delete(f"{TASKS}/{t['id']}"), 204)
    assert api.get(f"{TASKS}/{t['id']}").status_code == 404


def test_globale_suche(api):
    add(api, "Druckdaten anfordern", due=day(1))
    groups = ok(api.post("/api/search", json={"q": "druckdaten"}))["groups"]
    assert [(g["label"], g["hits"][0]["title"]) for g in groups] == [
        ("Aufgaben", "Druckdaten anfordern")
    ]


# ---------- Bezug und Angebote ----------


@pytest.fixture
def mailbox(api):
    ok(
        api.post(
            "/api/mail/accounts",
            json={
                "purpose": "offer",
                "host": "127.0.0.1",
                "port": 2525,
                "security": "starttls",
                "username": "test",
                "password": "geheim-genug-123",
                "from_name": "Angebote",
                "from_address": "angebote@example.com",
            },
        ),
        201,
    )
    company = {
        "company_name": "Muster Werbetechnik",
        "street": "Musterweg 1",
        "postal_code": "12345",
        "city": "Musterstadt",
        "small_business": True,
    }
    ok(api.put("/api/company", json=company))


def quote(api) -> dict:
    data = {"party_id": party(api)["id"], "subject": "Banner"}
    data["lines"] = [{"kind": "free", "name": "Banner", "unit_price_gross": "50.00"}]
    return ok(api.post("/api/angebote/quotes", json=data), 201)


def send(api, q: dict) -> dict:
    mail = {"to": ["info@brandt.example.com"], "subject": "Angebot", "body": "Hallo"}
    return ok(api.post(f"/api/angebote/quotes/{q['id']}/send", json=mail))


def decide(api, q: dict, status: str) -> None:
    ok(api.post(f"/api/angebote/quotes/{q['id']}/status", json={"status": status}))


def of(api, q: dict, view="open") -> list[dict]:
    params = {"ref_type": "angebote.quote", "ref_id": q["id"], "view": view}
    return ok(api.get(TASKS, params=params))["tasks"]


def test_bezug_auf_angebot(api):
    q = quote(api)
    ref = {"ref_type": "angebote.quote", "ref_id": q["id"]}
    t = add(api, "Maße klären", **ref)
    assert (t["ref_label"], t["ref_path"], t["party_id"]) == (
        "Angebot (Entwurf)",
        f"/angebote/{q['id']}",
        q["party_id"],
    )
    ok(api.delete(f"/api/angebote/quotes/{q['id']}"), 204)
    assert ok(api.get(f"{TASKS}/{t['id']}"))["ref_path"] is None
    for bad in (
        ref,  # gelöscht
        {"ref_type": "angebote.quote"},
        {"ref_type": "gibts.nicht", "ref_id": str(uuid.uuid4())},
        {"ref_type": "rechnungen.invoice", "ref_id": str(uuid.uuid4())},  # Modul nicht aktiv
        {"ref_type": "posteingang.message", "ref_id": str(uuid.uuid4())},
    ):
        assert api.post(TASKS, json={"title": "x"} | bad).status_code == 422, bad


def test_angebot_nachfassen(api, mailbox):
    q = quote(api)
    own = add(api, "Eigene", ref_type="angebote.quote", ref_id=q["id"])
    sent = send(api, q)
    [task] = [t for t in of(api, q) if t["followup"]]
    assert (task["title"], task["note"], task["due"]) == ("Angebot nachfassen", "Banner", day(7))
    assert task["ref_label"] == f"Angebot {sent['number']}"
    assert task["party_id"] == q["party_id"]
    # die eigene Aufgabe vom Entwurf zeigt jetzt die Nummer
    assert ok(api.get(f"{TASKS}/{own['id']}"))["ref_label"] == f"Angebot {sent['number']}"
    # erneut senden: keine zweite Aufgabe, Frist läuft neu
    ok(api.post(f"{TASKS}/{task['id']}/move", json={"due": day(1)}))
    send(api, q)
    assert [t["due"] for t in of(api, q) if t["followup"]] == [day(7)]
    # Entscheidung erledigt nur die Nachfass-Aufgabe, Rücknahme holt sie zurück
    decide(api, q, "accepted")
    assert [t["title"] for t in of(api, q)] == ["Eigene"]
    assert [t["done_reason"] for t in of(api, q, "done")] == ["Angebot angenommen"]
    send(api, q)  # angenommenes Angebot noch einmal schicken: nichts nachzufassen
    assert len(of(api, q)) == 1
    decide(api, q, "open")
    assert len(of(api, q)) == 2
    # von Hand erledigt bleibt erledigt
    ok(api.post(f"{TASKS}/{task['id']}/done"))
    decide(api, q, "declined")
    decide(api, q, "open")
    assert [t["title"] for t in of(api, q)] == ["Eigene"]


def test_neue_version_ersetzt_die_aufgabe(api, mailbox):
    q = quote(api)
    send(api, q)
    new = ok(api.post(f"/api/angebote/quotes/{q['id']}/new-version"), 201)
    send(api, new)
    assert of(api, q) == []
    assert [t["done_reason"] for t in of(api, q, "done")] == ["Neue Version des Angebots"]
    assert len(of(api, new)) == 1


def test_nachfassen_abgeschaltet(api, mailbox):
    ok(api.put("/api/modules/aufgaben/settings", json={"values": {"quote_followup_days": 0}}))
    q = quote(api)
    send(api, q)
    assert of(api, q) == []


# ---------- Rechte ----------


def test_rechte(api, db_url, tenant_id, module_candidates):
    t = add(api, due=day(0))
    user = add_user(db_url, tenant_id, "leser@example.com", name="Leser")
    with TestClient(make_app(db_url, module_candidates), headers=CSRF) as c:
        login(c, "leser@example.com")
        assert c.get(TASKS).status_code == 403
        assert ok(c.get("/api/menu/counts")) == {}
        assign_role(db_url, tenant_id, user, "readonly")
        assert titles(c) == ["Anrufen"]
        assert ok(c.get("/api/menu/counts")) == {"/aufgaben": 1}
        assert c.post(TASKS, json={"title": "x"}).status_code == 403
        assert c.post(f"{TASKS}/{t['id']}/done").status_code == 403
        assert c.delete(f"{TASKS}/{t['id']}").status_code == 403
