"""Datenschutz-Center (0.70): Anfragen, Auskunft, Löschung, Sperre, Schwärzen im Protokoll."""

import io
import json
import uuid
import zipfile
from datetime import date

import pytest
from conftest import CSRF, add_tenant, add_user, assign_role, login, make_app
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from test_import_schnittstelle import run

from auvo_erp import core_api
from auvo_erp.privacy import service, sources
from auvo_erp.privacy.models import PrivacyErasure

PW = "Ein-sicheres-Passwort-42"
FIRMA = {
    "kind": "company",
    "company_name": "Geheimrat Werke GmbH",
    "email": "info@geheimrat.example.com",
    "phone": "0611 445566",
    "notes": "mag keine Anrufe",
    "tags": ["VIP"],
    "contacts": [
        {
            "first_name": "Jana",
            "last_name": "Brandt",
            "email": "jana@geheimrat.example.com",
            "is_primary": True,
        },
        {"first_name": "Uwe", "last_name": "Zander"},
    ],
    "addresses": [
        {"kind": "billing", "street": "Hafenstr. 3", "postal_code": "20457", "city": "Hamburg"}
    ],
    "bank_accounts": [{"iban": "DE02120300000000202051"}],
}


def new_party(api, **extra) -> dict:
    r = api.post("/api/parties", json=FIRMA | extra)
    assert r.status_code == 201, r.text
    return r.json()


def sql(db_url, tenant, statement, **params):
    engine = create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant)})
        result = conn.execute(text(statement), params)
        rows = result.all() if result.returns_rows else []
    engine.dispose()
    return rows


def audit_text(db_url, tenant) -> str:
    rows = sql(db_url, tenant, "SELECT summary, changes::text FROM audit_log")
    return "\n".join(f"{s} {c}" for s, c in rows)


def letter(api, party) -> dict:
    r = api.post(
        f"/api/parties/{party['id']}/letters",
        json={"letter_date": "2026-03-02", "subject": "Geheimsache", "body": "Lieber Kunde"},
    )
    assert r.status_code == 201, r.text
    return r.json()


def preview(api, party, **params) -> dict:
    r = api.get(f"/api/privacy/parties/{party['id']}/erasure", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def erase(api, party, **extra):
    p = preview(api, party, **{k: v for k, v in extra.items() if k == "keep_offers"})
    body = {"fingerprint": p["fingerprint"], "number": party["number"]} | extra
    return api.post(f"/api/privacy/parties/{party['id']}/erasure", json=body)


@pytest.fixture
def retained():
    """Beispiel eines Moduls mit einem Beleg, der aufbewahrt werden muss."""

    async def collect(session, party_id):
        return [
            core_api.PrivacyItem(
                uuid.uuid5(party_id, "beleg"), "Rechnung R1", date(2026, 5, 1), "document"
            )
        ]

    source = sources.PrivacySource("test.belege", "Belege", collect)

    def activate():
        sources.register_source(source)

    yield activate
    sources.SOURCES.pop("test.belege", None)


# ---------- Fristen ----------


def test_antwortfrist_ein_monat():
    assert service.one_month_after(date(2026, 3, 10)) == date(2026, 4, 10)
    assert service.one_month_after(date(2026, 1, 31)) == date(2026, 2, 28)
    assert service.one_month_after(date(2026, 12, 15)) == date(2027, 1, 15)


def item(retention, day=date(2020, 6, 1), **extra):
    return core_api.PrivacyItem(uuid.uuid4(), "x", day, retention, **extra)


@pytest.mark.parametrize(
    ("items", "keep_offers", "today", "expected"),
    [
        # Beleg 2020: 8 Jahre ab Jahresende, also bis 31.12.2028
        ([item("document")], True, date(2028, 12, 31), [date(2028, 12, 31)]),
        ([item("document")], True, date(2029, 1, 1), [None]),
        # mit einem späteren Beleg verkettet: Frist ab dort
        (
            [item("document", counts_from=date(2022, 1, 1))],
            True,
            date(2029, 1, 1),
            [date(2030, 12, 31)],
        ),
        ([item("letter")], True, date(2026, 12, 31), [date(2026, 12, 31)]),
        ([item("letter")], True, date(2027, 1, 1), [None]),
        # Schriftwechsel ohne Geschäft: frei; neben einem Beleg: Geschäftsbrief
        ([item("correspondence")], True, date(2021, 1, 1), [None]),
        (
            [item("correspondence"), item("document")],
            True,
            date(2021, 1, 1),
            [date(2026, 12, 31), date(2028, 12, 31)],
        ),
        # Angebot ohne Auftrag: entscheidet, wer löscht, samt Schriftwechsel dazu
        (
            [item("offer"), item("correspondence")],
            True,
            date(2021, 1, 1),
            [date(2026, 12, 31), date(2026, 12, 31)],
        ),
        ([item("offer"), item("correspondence")], False, date(2021, 1, 1), [None, None]),
        ([item("none"), item("document")], True, date(2021, 1, 1), [None, date(2028, 12, 31)]),
    ],
)
def test_aufbewahrung(items, keep_offers, today, expected):
    source = sources.PrivacySource("t", "T", None)
    [(_, decisions)] = service.decide(
        [(source, items)], service.Years(), keep_offers=keep_offers, today=today
    )
    assert [d.until if d.keep else None for d in decisions] == expected


# ---------- Anfragen und Einstellungen ----------


def test_anfragen(api):
    p = new_party(api)
    r = api.post(
        "/api/privacy/requests",
        json={"kind": "access", "party_id": p["id"], "received_on": "2026-01-31"},
    )
    assert r.status_code == 201, r.text
    row = r.json()
    assert row["due_on"] == "2026-02-28" and row["party_name"] == "Geheimrat Werke GmbH"
    assert api.get("/api/menu/counts").json()["/system/datenschutz"] == 1

    url = f"/api/privacy/requests/{row['id']}"
    assert api.patch(url, json={"due_on": "2026-01-01"}).status_code == 422
    r = api.patch(url, json={"done": True, "result": "per Post beantwortet"})
    assert r.json()["done_on"] == date.today().isoformat()
    assert api.get("/api/menu/counts").json()["/system/datenschutz"] == 0
    assert api.patch(url, json={"done": False}).json()["done_on"] is None

    # ohne Kunde muss dastehen, wer gefragt hat
    body = {"kind": "erasure", "received_on": "2026-01-31"}
    assert api.post("/api/privacy/requests", json=body).status_code == 422
    assert api.post("/api/privacy/requests", json=body | {"requester": "Anruf"}).status_code == 201
    assert api.delete(url).status_code == 204
    assert len(api.get("/api/privacy/requests").json()) == 1


def test_einstellungen(api):
    conf = api.get("/api/privacy/settings").json()
    assert conf["saved"] is False and any("Netzlaufwerk" in p for p in conf["places"])
    body = {"recipients": "Steuerbüro", "authority": "Behörde", "places": ["NAS", "NAS"]}
    r = api.put("/api/privacy/settings", json=body)
    years = {"document_years": 8, "letter_years": 6, "contact_years": 3, "register_notes": None}
    assert r.json() == body | years | {"places": ["NAS"], "saved": True}
    assert api.put("/api/privacy/settings", json=body | {"places": [""]}).status_code == 422
    # Fristen: nicht unter das gesetzliche Minimum, sonst bleibt der Rest stehen
    for short in ({"document_years": 7}, {"letter_years": 5}, {"contact_years": 0}):
        assert api.put("/api/privacy/settings", json=body | short).status_code == 422
    assert api.put("/api/privacy/settings", json=body | {"letter_years": 10}).status_code == 200
    assert api.put("/api/privacy/settings", json=body).json()["letter_years"] == 10
    periods = {p["label"]: p["text"] for p in api.get("/api/privacy/periods").json()}
    assert periods["Gesendete E-Mails und Briefe"] == "10 Jahre"


def test_rechte(db_url, tenant_id, api):
    p = new_party(api)
    uid = add_user(db_url, tenant_id, "lesen@example.com", password=PW)
    assign_role(db_url, tenant_id, uid, "readonly")
    with TestClient(make_app(db_url), headers=CSRF) as other:
        login(other, "lesen@example.com", PW)
        assert other.get(f"/api/parties/{p['id']}").status_code == 200
        for url in (
            "requests",
            "settings",
            "locked",
            "erasures",
            "cleanup",
            "register/odt",
            f"parties/{p['id']}/access",
        ):
            assert other.get(f"/api/privacy/{url}").status_code == 403, url


# ---------- Auskunft ----------


def test_auskunft(api, monkeypatch):
    seen = {}

    async def fake_pdf(_settings, odt):
        seen["text"] = zipfile.ZipFile(io.BytesIO(odt)).read("content.xml").decode()
        return b"%PDF-auskunft"

    monkeypatch.setattr("auvo_erp.documents.service.odt_to_pdf", fake_pdf)
    p = new_party(api)
    letter(api, p)
    data = api.get(f"/api/privacy/parties/{p['id']}/access").json()
    assert [s["label"] for s in data["sections"]] == ["Stammdaten", "Briefe"]
    entries = {i["title"]: i for s in data["sections"] for i in s["items"]}
    assert entries["Ansprechpartner Jana Brandt"]["fields"]["E-Mail"].startswith("jana@")
    assert entries["Kontaktdaten, Notizen und eigene Felder"]["fields"]["Notizen"] == FIRMA["notes"]
    assert entries["Brief „Geheimsache“"]["content"] == "Lieber Kunde"
    keys = [i["key"] for i in entries.values()]
    assert len(set(keys)) == len(keys)

    # Notizen abwählen: dann fehlen sie überall, die Stammdaten bleiben
    exclude = [entries["Kontaktdaten, Notizen und eigene Felder"]["key"]]
    r = api.post(f"/api/privacy/parties/{p['id']}/access/pdf", json={"exclude": exclude})
    assert r.status_code == 200 and r.content == b"%PDF-auskunft"
    assert "Jana" in seen["text"] and "Aufsichtsbehörde" in seen["text"]
    assert FIRMA["notes"] not in seen["text"] and "Geheimrat Werke GmbH" in seen["text"]

    r = api.post(f"/api/privacy/parties/{p['id']}/access/zip", json={})
    archive = zipfile.ZipFile(io.BytesIO(r.content))
    names = archive.namelist()
    assert names[0] == "Auskunft.pdf" and "daten.json" in names
    content = json.loads(archive.read("daten.json"))
    [brief] = [b for b in content["bereiche"] if b["bereich"] == "Briefe"]
    assert brief["eintraege"][0]["inhalt"] == "Lieber Kunde"
    assert brief["eintraege"][0]["dateien"][0] in names


# ---------- Löschen ----------


def test_kunde_loeschen(api, db_url, tenant_id):
    p = new_party(api)
    other = new_party(
        api, company_name="Bleibt GmbH", contacts=[], addresses=[], phone=None, bank_accounts=[]
    )
    letter(api, p)
    api.patch(f"/api/parties/{p['id']}", json={"phone": "0611 778899"})
    api.post(
        "/api/privacy/requests",
        json={
            "kind": "erasure",
            "party_id": p["id"],
            "requester": "Jana Brandt",
            "received_on": "2026-01-02",
        },
    )
    assert "Geheimrat" in audit_text(db_url, tenant_id)

    plan = preview(api, p)
    assert plan["result"] == "delete" and plan["locked_until"] is None
    assert all(not i["keep"] for s in plan["sections"] for i in s["items"])
    # falsche Nummer oder veraltete Vorschau: nichts passiert
    url = f"/api/privacy/parties/{p['id']}/erasure"
    good = {"fingerprint": plan["fingerprint"], "number": p["number"]}
    assert api.post(url, json=good | {"number": "1"}).status_code == 422
    letter(api, p)
    assert api.post(url, json=good).status_code == 409

    r = erase(api, p)
    assert r.status_code == 200, r.text
    assert r.json()["kind"] == "deleted" and r.json()["counts"]["Briefe"] == 2
    assert api.get(f"/api/parties/{p['id']}").status_code == 404

    log = audit_text(db_url, tenant_id)
    for word in ("Geheimrat", "Brandt", "Geheimsache", "778899", "445566", "Hafenstr", "DE0212"):
        assert word not in log, word
    assert f"Kunde {p['number']} gelöscht (Datenschutz)" in log
    assert "Bleibt GmbH" in log  # andere Kunden unberührt
    assert api.get(f"/api/parties/{other['id']}").status_code == 200
    for table in ("letters", "files", "contacts", "addresses", "party_bank_accounts"):
        extra = "" if table in ("letters", "files") else f" WHERE party_id = '{p['id']}'"
        [(n,)] = sql(db_url, tenant_id, f"SELECT count(*) FROM {table}{extra}")
        assert n == 0, table
    [request] = api.get("/api/privacy/requests").json()
    assert request["party_id"] is None and request["requester"] is None

    # Löschliste: ohne Namen, nur die Orte lassen sich abhaken
    [entry] = api.get("/api/privacy/erasures").json()
    assert "Geheimrat" not in json.dumps(entry)
    place = next(iter(entry["places"]))
    r = api.patch(
        f"/api/privacy/erasures/{entry['id']}", json={"places": {place: True, "Fremd": True}}
    )
    assert r.json()["places"][place] is True and "Fremd" not in r.json()["places"]
    with pytest.raises(DBAPIError, match="unveränderbar"):
        sql(db_url, tenant_id, "UPDATE privacy_erasures SET party_number = 'x'")
    with pytest.raises(DBAPIError, match="unveränderbar"):
        sql(db_url, tenant_id, "DELETE FROM privacy_erasures")


def test_sperren_statt_loeschen(api, db_url, tenant_id, retained):
    retained()
    p = new_party(api)
    api.patch(f"/api/parties/{p['id']}", json={"phone": "0611 778899", "vat_id": "DE136695976"})
    plan = preview(api, p)
    assert plan["result"] == "lock" and plan["locked_until"] == "2034-12-31"
    kept = {i["title"] for s in plan["sections"] for i in s["items"] if i["keep"]}
    assert kept == {f"Stammdaten {p['number']}", "Rechnungsadresse", "Rechnung R1"}
    assert erase(api, p).json()["kind"] == "locked"

    data = api.get(f"/api/parties/{p['id']}").json()
    assert data["locked_until"] == "2034-12-31" and data["archived_at"]
    assert data["company_name"] == FIRMA["company_name"] and data["addresses"]
    assert data["contacts"] == data["bank_accounts"] == data["tags"] == []
    assert data["email"] is data["phone"] is data["notes"] is None

    log = audit_text(db_url, tenant_id)
    for word in ("Brandt", "Zander", "778899", "445566", "mag keine", "DE0212", "VIP"):
        assert word not in log, word
    assert "Geheimrat" in log and "DE136695976" in log  # gehört zu den Belegen

    # nichts Neues, keine Änderung, kein Wiederherstellen
    url = f"/api/parties/{p['id']}"
    assert api.patch(url, json={"archived": False}).status_code == 409
    assert api.post(f"{url}/contacts", json={"last_name": "Neu"}).status_code == 409
    body = {"letter_date": "2026-03-02", "subject": "X", "body": "Y"}
    assert api.post(f"{url}/letters", json=body).status_code == 409
    assert api.get("/api/parties").json()["total"] == 0
    assert api.get("/api/parties?archived=true").json()["items"][0]["locked"] is True
    assert api.get("/api/privacy/locked").json()[0]["number"] == p["number"]

    # ohne eigenes Recht unsichtbar
    uid = add_user(db_url, tenant_id, "lesen@example.com", password=PW)
    assign_role(db_url, tenant_id, uid, "readonly")
    with TestClient(make_app(db_url), headers=CSRF) as other:
        login(other, "lesen@example.com", PW)
        assert other.get(url).status_code == 403
        assert other.get(f"{url}/letters").status_code == 403
        assert other.get("/api/parties?archived=true").json()["total"] == 0

    # Anfragen dazu gehen weiter, Entsperren macht ihn wieder nutzbar
    r = api.post(
        "/api/privacy/requests",
        json={"kind": "access", "party_id": p["id"], "received_on": "2026-01-02"},
    )
    assert r.status_code == 201
    assert api.post(f"/api/privacy/parties/{p['id']}/unlock").status_code == 204
    assert api.post(f"/api/privacy/parties/{p['id']}/unlock").status_code == 409
    assert api.patch(url, json={"phone": "0611 1"}).status_code == 200


def test_module_sehen_gesperrte_nur_mit_nummer(db_url, tenant_id, api, retained):
    """core_api: Name nur mit Recht, und kein Modul kann etwas Neues zu ihm speichern."""
    retained()
    p = new_party(api)
    assert erase(api, p).status_code == 200
    pid = uuid.UUID(p["id"])

    async def look(session):
        async def names(permissions):
            session.info["permissions"] = permissions
            info = await core_api.get_party(session, pid)
            return (await core_api.party_names(session, [pid]))[pid], info

        name, info = await names(frozenset({"parties.read"}))
        assert name == info.display_name == f"Gesperrt ({p['number']})"
        assert info.addresses == () and info.company_name is None
        name, info = await names(frozenset({"*"}))
        assert name == info.display_name == FIRMA["company_name"] and info.addresses
        with pytest.raises(core_api.PartyLocked):
            await core_api.add_party_bank_account(session, pid, "DE02500105170137075030")
        await session.rollback()

    run(db_url, tenant_id, look)


def test_offene_vorgaenge_verhindern_loeschung(api, retained):
    async def collect(session, party_id):
        return [core_api.PrivacyItem(party_id, "Auftrag A1", blocker="läuft noch")]

    sources.register_source(sources.PrivacySource("test.belege", "Aufträge", collect))
    p = new_party(api)
    assert preview(api, p)["blockers"] == ["Auftrag A1: läuft noch"]
    r = erase(api, p)
    assert r.status_code == 409 and "läuft noch" in r.json()["detail"]
    assert api.get(f"/api/parties/{p['id']}").json()["notes"] == FIRMA["notes"]


def test_ansprechpartner_loeschen(api, db_url, tenant_id):
    p = new_party(api)
    jana, uwe = p["contacts"]
    url = f"/api/parties/{p['id']}/contacts/{jana['id']}"
    # früherer Name steht noch im Protokoll
    api.patch(url, json={"last_name": "Brandt-Meyer"})
    base = f"/api/privacy/parties/{p['id']}/contacts"
    assert api.get(f"{base}/{jana['id']}/erasure").json()["name"] == "Jana Brandt-Meyer"
    assert api.post(f"{base}/{uuid.uuid4()}/erasure").status_code == 404
    assert api.post(f"{base}/{jana['id']}/erasure").json()["kind"] == "contact"

    data = api.get(f"/api/parties/{p['id']}").json()
    assert [(c["last_name"], c["is_primary"]) for c in data["contacts"]] == [("Zander", True)]
    log = audit_text(db_url, tenant_id)
    assert "Jana" not in log and "Brandt" not in log and "jana@" not in log
    assert "Uwe" in log and "Geheimrat" in log
    assert uwe["id"] == data["contacts"][0]["id"]


def test_loeschliste_nach_sicherung_pruefen(api, retained):
    p, q = new_party(api), new_party(api, company_name="Zweite GmbH")
    entries = [
        {"kind": "deleted", "party_id": p["id"], "party_number": p["number"]},
        {"kind": "locked", "party_id": p["id"], "party_number": p["number"]},
        {"kind": "deleted", "party_id": str(uuid.uuid4()), "party_number": "7"},
        {
            "kind": "contact",
            "party_id": q["id"],
            "contact_id": q["contacts"][0]["id"],
            "party_number": q["number"],
        },
    ]
    r = api.post("/api/privacy/erasures/check", json={"erasures": entries})
    assert r.status_code == 200, r.text
    assert sorted((e["kind"], e["party_number"]) for e in r.json()) == [
        ("contact", q["number"]),
        ("deleted", p["number"]),
    ]


def test_import_legt_geloeschte_nicht_wieder_an(db_url, tenant_id, api, retained):
    data = {"kind": "company", "company_name": "Altsystem GmbH"}

    async def load(session):
        result = await core_api.import_party(session, dolibarr_id=4711, data=data)
        await session.commit()
        return str(result.party_id)

    party = api.get(f"/api/parties/{run(db_url, tenant_id, load)}").json()
    assert erase(api, party).json()["kind"] == "deleted"
    with pytest.raises(core_api.ImportRejected, match="gelöscht"):
        run(db_url, tenant_id, load)


def test_schwaerzen_nur_mit_loeschung(db_url, tenant_id, api):
    """Die Datenbank lässt das Protokoll nur in der Transaktion einer Löschung ändern."""
    p = new_party(api)
    other = add_tenant(db_url, "Fremd", "fremd")
    call = "SELECT auvo_audit_redact(:e, (SELECT array_agg(id) FROM audit_log), NULL)"
    with pytest.raises(DBAPIError, match="Löschliste"):
        sql(db_url, tenant_id, call, e=str(uuid.uuid4()))
    # Eintrag aus einer früheren Transaktion zählt nicht
    old = uuid.uuid4()
    insert = (
        "INSERT INTO privacy_erasures (id, kind, party_id, party_number) "
        "VALUES (:e, 'deleted', :p, '1')"
    )
    sql(db_url, tenant_id, insert, e=str(old), p=p["id"])
    with pytest.raises(DBAPIError, match="Löschliste"):
        sql(db_url, tenant_id, call, e=str(old))
    with pytest.raises(DBAPIError, match="Löschliste"):
        sql(db_url, other, call, e=str(old))

    async def foreign_ids(session):
        """Einträge eines anderen Mandanten bleiben, auch mit gültiger Löschung."""
        [(entry,)] = sql(db_url, tenant_id, "SELECT id FROM audit_log LIMIT 1")
        row = PrivacyErasure(kind="deleted", party_id=uuid.uuid4(), party_number="2")
        session.add(row)
        await session.flush()
        return await session.scalar(
            text("SELECT auvo_audit_redact(:e, ARRAY[CAST(:i AS uuid)], NULL)"),
            {"e": row.id, "i": str(entry)},
        )

    assert run(db_url, other, foreign_ids) == 0
    # ein UPDATE von Hand trifft keine Zeile
    sql(db_url, tenant_id, "UPDATE audit_log SET summary = 'x'")
    assert "x" not in {r[0] for r in sql(db_url, tenant_id, "SELECT summary FROM audit_log")}


# ---------- Aufräumen, Werbesperre, Verzeichnis (0.71) ----------


def test_kontakte_ohne_auftrag(db_url, tenant_id, api):
    old = new_party(api, company_name="Alt GmbH")
    fresh = new_party(api, company_name="Neu GmbH")
    supplier = new_party(api, company_name="Lieferant GmbH", is_supplier=True)
    wrote = new_party(api, company_name="Schrieb GmbH")
    letter(api, wrote)
    assert api.get("/api/privacy/cleanup").json() == []
    for p in (old, supplier, wrote):
        sql(
            db_url,
            tenant_id,
            "UPDATE parties SET created_at = now() - interval '3 years 1 day' WHERE id = :p",
            p=p["id"],
        )
    [found] = api.get("/api/privacy/cleanup").json()
    assert (found["kind"], found["party_id"]) == ("contact", old["id"])
    # aus Dolibarr übernommen: das Anlagedatum ist nur der Tag des Imports
    sql(db_url, tenant_id, "UPDATE parties SET dolibarr_id = 7 WHERE id = :p", p=fresh["id"])
    days = {s["party_id"]: s["last_day"] for s in api.get("/api/privacy/cleanup").json()}
    assert days.keys() == {old["id"], fresh["id"]} and days[fresh["id"]] is None
    sql(db_url, tenant_id, "UPDATE parties SET dolibarr_id = NULL WHERE id = :p", p=fresh["id"])

    item = {k: found[k] for k in ("kind", "party_id", "fingerprint")}
    body = {
        "items": [
            item | {"party_id": fresh["id"]},  # nicht vorgeschlagen
            item | {"party_id": str(uuid.uuid4())},
            item,
        ]
    }
    r = api.post("/api/privacy/cleanup", json=body).json()
    assert r["done"] == 1 and len(r["failed"]) == 2
    assert api.get(f"/api/parties/{old['id']}").status_code == 404
    assert api.get(f"/api/parties/{fresh['id']}").status_code == 200
    assert api.get("/api/privacy/erasures").json()[0]["party_number"] == old["number"]


def test_angebot_ohne_auftrag_nur_auf_wunsch(db_url, tenant_id, api, retained):
    """Belege, die noch aufzuheben sind, schützen den Kontakt."""
    p = new_party(api)
    retained()
    sql(db_url, tenant_id, "UPDATE parties SET created_at = now() - interval '5 years'")
    assert api.get("/api/privacy/cleanup").json() == []
    assert api.get("/api/privacy/cleanup?keep_offers=false").json() == []
    assert api.get(f"/api/parties/{p['id']}").status_code == 200


def test_verkettete_belege():
    a, b, c, d = (uuid.uuid4() for _ in range(4))
    days = {a: date(2015, 1, 1), b: date(2017, 1, 1), c: date(2016, 1, 1), d: date(2014, 1, 1)}
    linked = core_api.linked_days(days, [(a, b), (b, c), (d, None), (d, uuid.uuid4())])
    assert linked == dict.fromkeys((a, b, c), date(2017, 1, 1)) | {d: date(2014, 1, 1)}


def test_werbesperre(api):
    p = new_party(api)
    assert p["no_marketing"] is False
    r = api.patch(f"/api/parties/{p['id']}", json={"no_marketing": True})
    assert r.json()["no_marketing"] is True
    assert api.get("/api/parties").json()["items"][0]["no_marketing"] is True


def test_verarbeitungsverzeichnis(api):
    body = {"recipients": "Steuerbüro.", "authority": "Behörde", "places": []}
    api.put("/api/privacy/settings", json=body | {"register_notes": "Tresor im Büro"})
    r = api.get("/api/privacy/register/odt")
    assert r.status_code == 200, r.text
    content = zipfile.ZipFile(io.BytesIO(r.content)).read("content.xml").decode()
    for word in ("Kunden, Interessenten und Lieferanten", "Benutzerkonten", "Tresor im Büro"):
        assert word in content or word.upper() in content, word
    assert "3 Jahre nach dem letzten Kontakt" in content and "{" not in content
    assert "freundlichen" not in content
