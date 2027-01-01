"""Belegfluss im Verkauf: Leiste, zusammengehörige Belege, Rechte, offene Enden (seit 0.75)."""

from datetime import date, timedelta

from auvo_erp.testing import add_user, login
from test_rechnungen import LINES, TODAY, company, confirmed_order, draft, finalized, party, sql

RE = "/api/rechnungen/invoices"
AU = "/api/auftraege/orders"
AN = "/api/angebote/quotes"

__all__ = ["company"]  # Firmendaten für jeden Test


def ok(r, code: int = 200):
    assert r.status_code == code, r.text
    return r.json()


def flow(api, kind: str, doc: dict) -> dict:
    return ok(api.get(f"/api/flow/{kind}/{doc['id']}"))


def steps(data: dict) -> dict[str, dict]:
    return {s["label"]: s for s in data["steps"]}


def states(data: dict) -> list[str | None]:
    return [s["state"] for s in data["steps"]]


def ids(data: dict, kind: str) -> list[str]:
    return [d["id"] for g in data["groups"] for d in g["docs"] if d["kind"] == kind]


def open_ends(api, since: date = TODAY, **params) -> dict[str, list[str]]:
    r = ok(api.get("/api/flow/open-ends", params={"since": str(since)} | params))
    assert r["failed"] == []
    return {g["key"]: [d["id"] for d in g["docs"]] for g in r["groups"]}


def test_vom_angebot_bis_zur_zahlung(api):
    p = party(api)
    first = ok(api.post(AN, json={"party_id": p["id"], "lines": LINES}), 201)
    data = flow(api, "angebote.quote", first)
    assert [s["label"] for s in data["steps"]] == [
        "Angebot",
        "Auftrag",
        "Lieferschein",
        "Rechnung",
        "Zahlung",
    ]
    assert states(data) == ["Entwurf", None, None, None, None]
    assert all(s["action"] is None for s in data["steps"])  # Entwurf: erst freigeben
    ok(api.post(f"{AN}/{first['id']}/finalize"))
    quote = ok(api.post(f"{AN}/{first['id']}/new-version"), 201)
    quote = ok(api.post(f"{AN}/{quote['id']}/finalize"))
    assert steps(flow(api, "angebote.quote", quote))["Auftrag"]["action"] == {
        "label": "Auftrag anlegen",
        "path": f"/auftraege/neu?angebot={quote['id']}",
    }

    order = ok(api.post(f"{AU}/from-quote/{quote['id']}"), 201)
    order = ok(api.post(f"{AU}/{order['id']}/confirm"))
    s = steps(flow(api, "auftraege.order", order))
    assert s["Angebot"]["state"] == "Angenommen" and s["Angebot"]["number"] == quote["number"]
    assert s["Auftrag"]["current"] and not s["Angebot"]["current"]
    assert s["Lieferschein"]["action"]["path"] == f"/auftraege/{order['id']}?tab=documents"
    assert s["Rechnung"]["action"]["path"] == f"/rechnungen/neu?auftrag={order['id']}"
    ok(api.post(f"{AU}/{order['id']}/documents", json={"kind": "delivery_note"}))

    inv = ok(api.post(f"{RE}/from-order/{order['id']}", json={"kind": "invoice"}), 201)
    s = steps(flow(api, "auftraege.order", order))
    assert s["Lieferschein"]["state"] == "Erstellt"
    assert s["Rechnung"]["state"] == "Entwurf" and s["Rechnung"]["action"] is None
    assert s["Zahlung"]["path"] is None
    inv = ok(api.post(f"{RE}/{inv['id']}/finalize"))
    s = steps(flow(api, "auftraege.order", order))
    assert s["Rechnung"]["state"] == "Erstellt"
    assert s["Zahlung"]["state"].startswith("offen, fällig ")
    assert s["Zahlung"]["path"] == f"/rechnungen/{inv['id']}?tab=payments"

    pay = {"paid_on": str(TODAY), "method": "transfer"}
    ok(api.post(f"{RE}/{inv['id']}/payments", json=pay | {"amount": "19.00"}), 201)
    s = steps(flow(api, "rechnungen.invoice", inv))
    assert s["Zahlung"]["state"].startswith("teilweise bezahlt, fällig ")
    ok(api.post(f"{RE}/{inv['id']}/payments", json=pay | {"amount": "100.00"}), 201)

    # von jedem Beleg aus dieselbe Kette, auch mit der alten Fassung des Angebots
    for kind, doc in (
        ("angebote.quote", first),
        ("angebote.quote", quote),
        ("auftraege.order", order),
        ("rechnungen.invoice", inv),
    ):
        data = flow(api, kind, doc)
        assert set(ids(data, "angebote.quote")) == {first["id"], quote["id"]}
        assert ids(data, "auftraege.order") == [order["id"]]
        assert ids(data, "rechnungen.invoice") == [inv["id"]]
        assert len(ids(data, "auftraege.delivery")) == 1
        assert len(ids(data, "rechnungen.payment")) == 2
        assert steps(data)["Zahlung"]["state"] == "bezahlt"
        assert data["hints"] == []


def test_belege_eines_kunden(api, anon, db_url, tenant_id):
    """Zum Anhängen an eine Mail (Kern 0.76): Angebot, Auftrag mit Papieren, Rechnung."""
    p, other = party(api), party(api)
    quote = ok(api.post(AN, json={"party_id": p["id"], "lines": LINES}), 201)
    url = f"/api/parties/{p['id']}/documents"
    assert ok(api.get(url)) == []  # Entwürfe haben kein PDF
    quote = ok(api.post(f"{AN}/{quote['id']}/finalize"))
    order = ok(api.post(f"{AU}/from-quote/{quote['id']}"), 201)
    order = ok(api.post(f"{AU}/{order['id']}/confirm"))
    ok(api.post(f"{AU}/{order['id']}/documents", json={"kind": "delivery_note"}))
    inv = ok(api.post(f"{RE}/from-order/{order['id']}", json={"kind": "invoice"}), 201)
    ok(api.post(f"{RE}/{inv['id']}/finalize"))
    docs = {d["kind"]: d for d in ok(api.get(url))}
    assert set(docs) == {
        "angebote.quote",
        "auftraege.order",
        "auftraege.confirmation",
        "auftraege.delivery_note",
        "rechnungen.invoice",
    }
    assert docs.pop("auftraege.order")["filename"] is None
    assert all(d["filename"].endswith(".pdf") and d["size"] for d in docs.values())
    assert ok(api.get(f"/api/parties/{other['id']}/documents")) == []

    user = add_user(db_url, tenant_id, "nur-angebote@example.com")
    role = {"name": "Angebote", "permissions": ["parties.read", "angebote.read"]}
    role_id = ok(api.post("/api/access/roles", json=role), 201)["id"]
    ok(api.put(f"/api/access/users/{user}/roles", json={"role_ids": [role_id]}))
    login(anon, "nur-angebote@example.com")
    assert [d["kind"] for d in ok(anon.get(url))] == ["angebote.quote"]


def test_storno_mahnung_und_erneute_rechnung(api):
    p = party(api)
    order = confirmed_order(api, p)
    inv = ok(api.post(f"{RE}/from-order/{order['id']}", json={"kind": "invoice"}), 201)
    inv = ok(api.post(f"{RE}/{inv['id']}/finalize"))
    late = date.fromisoformat(inv["due_date"]) + timedelta(days=5)
    body = {"invoice_ids": [inv["id"]], "dunning_date": str(late)}
    dunning = ok(api.post("/api/rechnungen/dunnings", json=body), 201)[0]
    assert ids(flow(api, "auftraege.order", order), "rechnungen.dunning") == [dunning["id"]]

    r = api.post(f"{RE}/{inv['id']}/cancel")
    assert r.status_code in (200, 201), r.text
    data = flow(api, "auftraege.order", order)
    assert len(ids(data, "rechnungen.invoice")) == 2  # Original und Storno
    s = steps(data)
    assert s["Rechnung"]["action"]["label"] == "Rechnung erstellen"
    assert s["Zahlung"]["path"] is None
    # vom Original aus steht dieses in der Leiste
    assert steps(flow(api, "rechnungen.invoice", inv))["Rechnung"]["number"] == inv["number"]


def test_abschlag_und_schlussrechnung(api):
    order = confirmed_order(api, party(api))
    body = {"kind": "advance", "advance_percent": "50"}
    advance = ok(api.post(f"{RE}/from-order/{order['id']}", json=body), 201)
    advance = ok(api.post(f"{RE}/{advance['id']}/finalize"))
    final = ok(api.post(f"{RE}/from-order/{order['id']}", json={"kind": "final"}), 201)
    s = steps(flow(api, "rechnungen.invoice", advance))
    assert s["Rechnung"]["number"] == advance["number"] and s["Rechnung"]["more"] == 1
    assert set(ids(flow(api, "rechnungen.invoice", final), "rechnungen.invoice")) == {
        advance["id"],
        final["id"],
    }


def test_ueberfaellig(api, db_url):
    inv = finalized(api, party(api))
    sql(db_url, "ALTER TABLE rechnungen_invoices DISABLE TRIGGER USER")
    try:
        sql(db_url, "UPDATE rechnungen_invoices SET due_date = current_date - 3")
    finally:
        sql(db_url, "ALTER TABLE rechnungen_invoices ENABLE TRIGGER USER")
    s = steps(flow(api, "rechnungen.invoice", inv))
    assert s["Zahlung"]["state"].startswith("überfällig seit ") and s["Zahlung"]["tone"] == "warn"


def test_offene_enden(api, db_url):
    p = party(api)
    quote = ok(api.post(AN, json={"party_id": p["id"], "lines": LINES}), 201)
    ok(api.post(f"{AN}/{quote['id']}/finalize"))
    assert open_ends(api) == {}
    ok(api.post(f"{AN}/{quote['id']}/status", json={"status": "accepted"}))
    order = confirmed_order(api, p)
    ok(api.post(f"{AU}/{order['id']}/status", json={"status": "done"}))
    inv = draft(api, p)
    assert open_ends(api) == {
        "auftraege.quote": [quote["id"]],
        "auftraege.uninvoiced": [order["id"]],
    }
    sql(db_url, "UPDATE rechnungen_invoices SET created_at = now() - interval '9 days'")
    assert "rechnungen.draft" not in open_ends(api)  # vor dem gewählten Tag
    since = TODAY - timedelta(days=20)
    assert open_ends(api, since)["rechnungen.draft"] == [inv["id"]]
    assert open_ends(api, TODAY + timedelta(days=1)) == {}

    hint = flow(api, "auftraege.order", order)["hints"]
    assert [h["text"] for h in hint] == ["Auftrag erledigt, aber noch keine Rechnung"]
    assert hint[0]["number"] == order["number"] and hint[0]["path"] == f"/auftraege/{order['id']}"

    # abgerechnet bzw. beauftragt: nichts mehr offen
    bill = ok(api.post(f"{RE}/from-order/{order['id']}", json={"kind": "invoice"}), 201)
    ok(api.post(f"{RE}/{bill['id']}/finalize"))
    ok(api.post(f"{AU}/from-quote/{quote['id']}"), 201)
    assert open_ends(api) == {}
    assert api.get("/api/flow/open-ends").status_code == 422


HIDDEN = "/api/flow/open-ends/hidden"


def age(db_url, table: str, days: int) -> None:
    sql(db_url, f"UPDATE {table} SET created_at = now() - interval '{days} days'")


def test_alte_entwuerfe_und_abgelaufene_angebote(api, db_url):
    p = party(api)
    quote = ok(api.post(AN, json={"party_id": p["id"], "lines": LINES}), 201)
    order = ok(api.post(AU, json={"party_id": p["id"], "lines": LINES}), 201)
    since = TODAY - timedelta(days=60)
    for days, expected in (
        (7, {}),
        (9, {"angebote.draft": [quote["id"]], "auftraege.draft": [order["id"]]}),
    ):
        age(db_url, "angebote_quotes", days)
        age(db_url, "auftraege_orders", days)
        assert open_ends(api, since) == expected

    ok(api.post(f"{AN}/{quote['id']}/finalize"))
    ok(api.post(f"{AU}/{order['id']}/confirm"))
    for days, expected in ((7, {}), (8, {"angebote.undecided": [quote["id"]]})):
        sql(db_url, "ALTER TABLE angebote_quotes DISABLE TRIGGER USER")
        sql(
            db_url,
            f"UPDATE angebote_quotes SET valid_until = current_date - {days}, "
            "quote_date = current_date - 30",
        )
        sql(db_url, "ALTER TABLE angebote_quotes ENABLE TRIGGER USER")
        assert open_ends(api, since) == expected
    ok(api.post(f"{AN}/{quote['id']}/status", json={"status": "declined"}))
    assert open_ends(api, since) == {}


def test_passt_so(api, db_url):
    p = party(api)
    a, b = confirmed_order(api, p), confirmed_order(api, p)
    for o in (a, b):
        ok(api.post(f"{AU}/{o['id']}/status", json={"status": "done"}))
    rule = "auftraege.uninvoiced"
    body = {"rule": rule, "doc_id": a["id"], "reason": " Garantie "}
    for _ in range(2):  # doppelter Klick stört nicht
        assert api.post(HIDDEN, json=body).status_code == 204
    data = ok(api.get("/api/flow/open-ends", params={"since": str(TODAY)}))
    [group] = data["groups"]
    assert (group["total"], group["can_hide"], data["hidden"]) == (1, True, 1)
    assert [d["id"] for d in group["docs"]] == [b["id"]]
    assert flow(api, "auftraege.order", a)["hints"] == []
    assert len(flow(api, "auftraege.order", b)["hints"]) == 1
    [h] = ok(api.get(HIDDEN))
    assert (h["doc"]["id"], h["reason"], h["can_restore"]) == (a["id"], "Garantie", True)
    assert h["hidden_by"]
    log = sql(db_url, "SELECT summary FROM audit_log WHERE action = 'open_end.hidden'")
    assert len(log) == 1 and a["number"] in log[0][0] and "Garantie" in log[0][0]

    assert api.delete(f"{HIDDEN}/{rule}/{a['id']}").status_code == 204
    assert api.delete(f"{HIDDEN}/{rule}/{a['id']}").status_code == 404
    assert set(open_ends(api)[rule]) == {a["id"], b["id"]}

    # angenommenes Angebot: eigene Abfrage über das Modul Angebote
    quote = ok(api.post(AN, json={"party_id": p["id"], "lines": LINES}), 201)
    ok(api.post(f"{AN}/{quote['id']}/finalize"))
    ok(api.post(f"{AN}/{quote['id']}/status", json={"status": "accepted"}))
    body = {"rule": "auftraege.quote", "doc_id": quote["id"]}
    assert api.post(HIDDEN, json=body).status_code == 204
    assert "auftraege.quote" not in open_ends(api)
    # erledigt: verschwindet auch aus den Ausgeblendeten
    ok(api.post(f"{AU}/from-quote/{quote['id']}"), 201)
    assert ok(api.get(HIDDEN)) == []
    assert api.post(HIDDEN, json=body).status_code == 404
    assert api.post(HIDDEN, json=body | {"rule": "gibt.esnicht"}).status_code == 404

    # Modul aus: Regel und Ausgeblendetes verschwinden
    api.post(HIDDEN, json={"rule": rule, "doc_id": a["id"]})
    sql(db_url, "UPDATE tenant_modules SET active = false WHERE module_id = 'rechnungen'")
    assert open_ends(api) == {} and ok(api.get(HIDDEN)) == []


def test_passt_so_braucht_schreibrecht(api, anon, db_url, tenant_id):
    order = confirmed_order(api, party(api))
    ok(api.post(f"{AU}/{order['id']}/status", json={"status": "done"}))
    assert anon.get(HIDDEN).status_code == 401
    user = add_user(db_url, tenant_id, "leser@example.com")
    role = {"name": "Leser", "permissions": ["auftraege.read"]}
    role_id = ok(api.post("/api/access/roles", json=role), 201)["id"]
    ok(api.put(f"/api/access/users/{user}/roles", json={"role_ids": [role_id]}))
    login(anon, "leser@example.com")
    body = {"rule": "auftraege.uninvoiced", "doc_id": order["id"]}
    assert anon.post(HIDDEN, json=body).status_code == 403
    assert anon.post(HIDDEN, json=body | {"rule": "rechnungen.draft"}).status_code == 404
    data = ok(anon.get("/api/flow/open-ends", params={"since": str(TODAY)}))
    assert data["groups"][0]["can_hide"] is False
    ok_ = api.post(HIDDEN, json=body)
    assert ok_.status_code == 204 and ok(anon.get(HIDDEN))[0]["can_restore"] is False
    assert anon.delete(f"{HIDDEN}/{body['rule']}/{order['id']}").status_code == 403


def test_rechte(api, anon, db_url, tenant_id):
    order = confirmed_order(api, party(api))
    ok(api.post(f"{AU}/{order['id']}/status", json={"status": "done"}))
    url = f"/api/flow/auftraege.order/{order['id']}"
    assert anon.get(url).status_code == 401
    user = add_user(db_url, tenant_id, "nur-auftraege@example.com")
    role = {"name": "Nur Aufträge", "permissions": ["auftraege.read"]}
    role_id = ok(api.post("/api/access/roles", json=role), 201)["id"]
    ok(api.put(f"/api/access/users/{user}/roles", json={"role_ids": [role_id]}))
    login(anon, "nur-auftraege@example.com")
    data = flow(anon, "auftraege.order", order)
    # Angebote und Rechnungen fehlen ganz, ohne Schreibrecht keine Aktion
    assert [s["label"] for s in data["steps"]] == ["Auftrag", "Lieferschein"]
    assert all(s["action"] is None for s in data["steps"])
    inv = finalized(api, party(api))
    assert anon.get(f"/api/flow/rechnungen.invoice/{inv['id']}").status_code == 403
    assert list(open_ends(anon)) == ["auftraege.uninvoiced"]


def test_unbekannt(api):
    order = confirmed_order(api, party(api))
    assert api.get(f"/api/flow/quatsch.beleg/{order['id']}").status_code == 404
    assert api.get(f"/api/flow/rechnungen.invoice/{order['id']}").status_code == 404
