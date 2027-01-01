"""Kern 0.22: Bankverbindungen der Kunden, Briefe aus der Kundenakte und Briefvorlagen."""

import asyncio
import datetime
import uuid

from conftest import CSRF, add_tenant, add_user, assign_role, login, make_app
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from test_import_schnittstelle import run

from auvo_erp import core_api
from auvo_erp.db import make_engine, make_sessionmaker
from auvo_erp.letters import service as letter_service

PW = "Ein-sicheres-Passwort-42"
IBAN = "DE02120300000000202051"  # Beispiel-IBAN mit gültiger Prüfziffer
IBAN2 = "DE02500105170137075030"

FIRMA = {
    "kind": "company",
    "company_name": "Brandt Logistik GmbH",
    "contacts": [
        {"salutation": "Frau", "first_name": "Jana", "last_name": "Brandt", "is_primary": True}
    ],
    "addresses": [
        {"kind": "billing", "street": "Hafenstr. 3", "postal_code": "20457", "city": "Hamburg"}
    ],
}


def new_party(api, **extra) -> dict:
    r = api.post("/api/parties", json=FIRMA | extra)
    assert r.status_code == 201, r.text
    return r.json()


# ---------- Bankverbindungen ----------


def test_bankverbindungen_anlegen_aendern_loeschen(api):
    p = new_party(api)
    assert p["bank_accounts"] == []
    url = f"/api/parties/{p['id']}/bank-accounts"

    r = api.post(url, json={"iban": "de02 1203 0000 0000 2020 51", "bic": "byladem1001"})
    assert r.status_code == 201, r.text
    acc = r.json()
    assert acc["iban"] == IBAN and acc["bic"] == "BYLADEM1001" and acc["holder"] is None

    # gleiche IBAN beim selben Kunden: Konflikt; ungültige IBAN/BIC: Fehler am Feld
    assert api.post(url, json={"iban": IBAN}).status_code == 409
    r = api.post(url, json={"iban": "DE00120300000000202051", "bic": "XX"})
    assert r.status_code == 422
    locs = {tuple(e["loc"]) for e in r.json()["detail"]}
    assert ("body", "iban") in locs and ("body", "bic") in locs

    r = api.patch(f"{url}/{acc['id']}", json={"holder": "Brandt Logistik", "note": "Hausbank"})
    assert r.status_code == 200 and r.json()["holder"] == "Brandt Logistik"
    assert api.patch(f"{url}/{acc['id']}", json={"iban": "DE00"}).status_code == 422

    party = api.get(f"/api/parties/{p['id']}").json()
    assert [b["iban"] for b in party["bank_accounts"]] == [IBAN]

    # Verlauf in der Akte
    actions = [
        e["action"]
        for e in api.get(f"/api/audit?entity_type=party&entity_id={p['id']}").json()["items"]
    ]
    assert "bank_account.created" in actions and "bank_account.updated" in actions

    assert api.delete(f"{url}/{acc['id']}").status_code == 204
    assert api.get(f"/api/parties/{p['id']}").json()["bank_accounts"] == []
    other = new_party(api, company_name="Andere GmbH")
    assert api.delete(f"/api/parties/{other['id']}/bank-accounts/{acc['id']}").status_code == 404


def test_bankverbindung_gleich_beim_anlegen(api):
    bank = {"iban": "de02 1203 0000 0000 2020 51", "bic": "byladem1001", "holder": "Brandt"}
    p = new_party(api, bank_accounts=[bank, {"iban": IBAN}])  # gleiche IBAN nur einmal
    assert [(b["iban"], b["bic"], b["holder"]) for b in p["bank_accounts"]] == [
        (IBAN, "BYLADEM1001", "Brandt")
    ]
    r = api.post("/api/parties", json=FIRMA | {"bank_accounts": [{"iban": "DE00"}]})
    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"] == ["body", "bank_accounts", 0, "iban"]


def test_bankverbindungen_fuer_module(api, db_url, tenant_id):
    a = new_party(api)
    b = new_party(api, company_name="Zweite GmbH")
    api.post(f"/api/parties/{a['id']}/bank-accounts", json={"iban": IBAN})

    async def lookup(session):
        hits = await core_api.parties_by_iban(session, "DE02 1203 0000 0000 2020 51")
        info = await core_api.get_party(session, uuid.UUID(a["id"]))
        return [h.id for h in hits], info.bank_accounts

    ids, accounts = run(db_url, tenant_id, lookup)
    assert ids == [uuid.UUID(a["id"])] and accounts[0].iban == IBAN

    async def add(session):
        first = await core_api.add_party_bank_account(
            session, uuid.UUID(b["id"]), IBAN, holder="Zweite GmbH"
        )
        again = await core_api.add_party_bank_account(session, uuid.UUID(b["id"]), IBAN)
        return first[1], again[1]

    assert run(db_url, tenant_id, add) == (True, False)
    assert len(run(db_url, tenant_id, lambda s: core_api.parties_by_iban(s, IBAN))) == 2

    async def bad(session):
        try:
            await core_api.add_party_bank_account(session, uuid.UUID(b["id"]), "DE00")
        except ValueError as exc:
            return str(exc)

    assert "IBAN" in run(db_url, tenant_id, bad, commit=False)


def test_import_uebernimmt_bankverbindungen(api, db_url, tenant_id):
    data = {k: v for k, v in FIRMA.items() if k != "contacts"}

    async def first(session):
        return await core_api.import_party(
            session,
            dolibarr_id=5,
            data=data,
            bank_accounts=[{"iban": IBAN, "bic": "BYLADEM1001"}, {"iban": "DE00 kaputt"}],
        )

    res = run(db_url, tenant_id, first)
    assert res.created and len(res.warnings) == 1 and "Bankverbindung 2" in res.warnings[0]

    async def second(session):
        return await core_api.import_party(
            session,
            dolibarr_id=5,
            data=data,
            bank_accounts=[{"iban": IBAN, "holder": "Brandt"}, {"iban": IBAN2}],
        )

    res = run(db_url, tenant_id, second)
    assert res.changed == ["Bankverbindungen"] and res.warnings == []
    party = api.get(f"/api/parties/{res.party_id}").json()
    accounts = {b["iban"]: b for b in party["bank_accounts"]}
    assert set(accounts) == {IBAN, IBAN2}
    assert accounts[IBAN]["bic"] == "BYLADEM1001" and accounts[IBAN]["holder"] == "Brandt"


# ---------- Briefvorlagen ----------


def test_briefvorlagen(api):
    r = api.post(
        "/api/letter-templates",
        json={
            "name": "Termin",
            "subject": "Ihr Termin",
            "body": "{{ anrede }}, Ihr Termin bei {{ tenant_name }}.",
        },
    )
    assert r.status_code == 201, r.text
    tpl = r.json()
    assert (
        api.post(
            "/api/letter-templates", json={"name": "Termin", "subject": "x", "body": "y"}
        ).status_code
        == 409
    )
    r = api.post(
        "/api/letter-templates", json={"name": "Kaputt", "subject": "x", "body": "{{ gibtsnicht }"}
    )
    assert r.status_code == 422 and r.json()["detail"][0]["loc"] == ["body", "body"]

    r = api.post(
        "/api/letter-templates/preview", json={"subject": "Für {{ firma }}", "body": "{{ anrede }}"}
    )
    assert r.status_code == 200 and r.json()["subject"] == "Für Muster GmbH"
    assert "kundennummer" in api.get("/api/letter-templates/variables").json()

    r = api.put(f"/api/letter-templates/{tpl['id']}", json={**tpl, "subject": "Terminbestätigung"})
    assert r.status_code == 200 and r.json()["subject"] == "Terminbestätigung"
    assert api.post(f"/api/letter-templates/{tpl['id']}/archive").json()["archived_at"]
    assert api.get("/api/letter-templates").json() == []
    assert len(api.get("/api/letter-templates?archived=true").json()) == 1

    # Mit Kundendaten füllen (archivierte Vorlage nicht mehr)
    p = new_party(api)
    url = f"/api/parties/{p['id']}/letters/render"
    assert api.post(url, json={"template_id": tpl["id"]}).status_code == 404
    api.post(f"/api/letter-templates/{tpl['id']}/archive?restore=true")
    r = api.post(url, json={"template_id": tpl["id"], "contact_id": p["contacts"][0]["id"]})
    assert r.status_code == 200, r.text
    assert r.json()["body"].startswith("Sehr geehrte Frau Brandt, Ihr Termin bei Test-Mandant")


# ---------- Briefe ----------


def test_brief_erzeugen_ablegen_und_herunterladen(api):
    p = new_party(api)
    contact = p["contacts"][0]["id"]
    body = {
        "contact_id": contact,
        "letter_date": "2026-12-07",
        "subject": "Preisänderung   2027",
        "body": "die Preise ändern sich.\n\nZweiter Absatz.",
    }
    r = api.post(f"/api/parties/{p['id']}/letters/preview", json=body)
    assert r.status_code == 200, r.text
    assert (
        r.content.startswith(b"%PDF-") and r.headers["content-type"] == "application/octet-stream"
    )
    assert api.get(f"/api/parties/{p['id']}/letters").json() == []  # Vorschau legt nichts ab

    r = api.post(f"/api/parties/{p['id']}/letters", json=body)
    assert r.status_code == 201, r.text
    letter = r.json()
    assert letter["subject"] == "Preisänderung 2027" and letter["contact_name"] == "Jana Brandt"
    assert letter["filename"] == "Brief 2026-12-07 Preisänderung 2027.pdf" and letter["author"]

    items = api.get(f"/api/parties/{p['id']}/letters").json()
    assert [i["id"] for i in items] == [letter["id"]]
    r = api.get(f"/api/parties/{p['id']}/letters/{letter['id']}/pdf")
    assert r.status_code == 200 and r.content.startswith(b"%PDF-")
    assert (
        "attachment" in r.headers["content-disposition"]
        and r.headers["x-content-type-options"] == "nosniff"
    )

    # nur im eigenen Kunden; Ansprechpartner eines anderen Kunden abgelehnt
    other = new_party(api, company_name="Andere GmbH")
    assert api.get(f"/api/parties/{other['id']}/letters/{letter['id']}/pdf").status_code == 404
    assert api.post(f"/api/parties/{other['id']}/letters", json=body).status_code == 422

    actions = [
        e["action"]
        for e in api.get(f"/api/audit?entity_type=party&entity_id={p['id']}").json()["items"]
    ]
    assert "party.letter_created" in actions

    # Briefe sind unveränderbar: keine Route zum Ändern oder Löschen
    url = f"/api/parties/{p['id']}/letters/{letter['id']}"
    assert api.patch(url, json={}).status_code in (404, 405)
    assert api.delete(url).status_code in (404, 405)


def test_briefe_rechte(api, db_url, tenant_id):
    p = new_party(api)
    tpl = api.post("/api/letter-templates", json={"name": "T", "subject": "S", "body": "B"}).json()
    body = {"letter_date": "2026-12-07", "subject": "S", "body": "B"}

    uid = add_user(db_url, tenant_id, "lesen@example.com", password=PW)
    assign_role(db_url, tenant_id, uid, "production")  # nur parties.read
    with TestClient(make_app(db_url), headers=CSRF) as c:
        login(c, "lesen@example.com", PW)
        assert c.get(f"/api/parties/{p['id']}/letters").status_code == 200
        assert c.post(f"/api/parties/{p['id']}/letters", json=body).status_code == 403
        assert c.get("/api/letter-templates").status_code == 403

    uid = add_user(db_url, tenant_id, "buero@example.com", password=PW)
    assign_role(db_url, tenant_id, uid, "office")  # parties.* inkl. parties.letter
    with TestClient(make_app(db_url), headers=CSRF) as c:
        login(c, "buero@example.com", PW)
        assert c.get("/api/letter-templates").status_code == 200
        r = c.post(f"/api/parties/{p['id']}/letters/render", json={"template_id": tpl["id"]})
        assert r.status_code == 200
        assert (
            c.post(
                "/api/letter-templates", json={"name": "X", "subject": "S", "body": "B"}
            ).status_code
            == 403
        )
        assert (
            c.post(f"/api/parties/{p['id']}/bank-accounts", json={"iban": IBAN}).status_code == 201
        )


def test_briefe_aufraeumen_nach_frist(api, db_url, tenant_id):
    p = new_party(api)
    for subject in ("Alt", "Neu"):
        r = api.post(
            f"/api/parties/{p['id']}/letters",
            json={"letter_date": "2026-12-07", "subject": subject, "body": "Text"},
        )
        assert r.status_code == 201, r.text

    engine = create_engine(db_url)

    def query(sql: str):
        with engine.begin() as conn:
            conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})
            result = conn.execute(text(sql))
            return result.all() if result.returns_rows else None

    # Brief aus dem Jahr vor 6 Jahren: Frist endet erst am Ende dieses Jahres + 6
    year = datetime.date.today().year
    query(f"UPDATE letters SET created_at = make_date({year - 6}, 12, 31) WHERE subject = 'Neu'")
    query(f"UPDATE letters SET created_at = make_date({year - 7}, 12, 31) WHERE subject = 'Alt'")

    async def go() -> int:
        e = make_engine(db_url)
        try:
            return await letter_service.purge(make_sessionmaker(e), years=6)
        finally:
            await e.dispose()

    assert asyncio.run(go()) == 1
    assert [r[0] for r in query("SELECT subject FROM letters")] == ["Neu"]
    assert query("SELECT count(*) FROM files WHERE purpose = 'letter'")[0][0] == 1
    engine.dispose()


def test_benutzernamen_fuer_module(db_url, tenant_id, admin_id):
    """core_api.user_names: nur Benutzer des aktuellen Mandanten (seit 0.39)."""
    lea = add_user(db_url, tenant_id, "lea@example.com", name="Lea Hansen")
    other = add_tenant(db_url, "Zweite", "zweite")
    fremd = add_user(db_url, other, "fremd@example.com", name="Fremd")

    ids = [uuid.UUID(lea), uuid.UUID(fremd), uuid.uuid4()]
    names = run(db_url, tenant_id, lambda s: core_api.user_names(s, ids))
    assert names == {uuid.UUID(lea): "Lea Hansen"}
    assert run(db_url, tenant_id, lambda s: core_api.user_names(s, [])) == {}
