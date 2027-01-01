"""Bank 0.2: Kunden über ihre Bankverbindungen erkennen, IBAN beim Kunden speichern, alte
IBAN-Regeln mit Kunde in den Kundenstamm übernehmen."""

import uuid

from auvo_erp.testing import CSRF, add_user, assign_role, login, make_app
from camtdata import KUNDE_IBAN, PRIVAT_IBAN, Tx, camt053
from fastapi.testclient import TestClient
from test_bank import (  # noqa: F401 – company: Firmendaten für jede Prüfung
    FIRMA,
    TODAY,
    account,
    company,
    invoice,
    open_lines,
    party,
    sql,
    upload,
)

ZWEITE_IBAN = "DE89370400440532013000"  # gültig; hier nur als Gegenkonto genutzt


def add_bank_account(api, p: dict, iban: str = KUNDE_IBAN) -> None:
    r = api.post(f"/api/parties/{p['id']}/bank-accounts", json={"iban": iban})
    assert r.status_code == 201, r.text


def test_kunde_ueber_bankverbindung_erkannt(api):
    p = party(api)
    inv = invoice(api, p)
    add_bank_account(api, p)
    account(api, iban="DE02500105170137075030")
    # anderer Name, keine Rechnungsnummer: nur das Konto verrät den Kunden
    upload(api, camt053([Tx("119.00", TODAY, name="M. Firma", text="Danke")], iban=PRIVAT_IBAN))
    [line] = open_lines(api)
    s = line["suggestion"]
    assert s["reasons"] == ["iban"] and s["party_id"] == p["id"]
    assert s["preselected"] == [inv["id"]] and s["shared_iban"] is False


def test_gemeinsames_konto_und_archivierte_kunden(api):
    a = party(api)
    b = party(api, FIRMA | {"company_name": "Schwesterfirma GmbH"})
    archived = party(api, FIRMA | {"company_name": "Alte Firma GmbH"})
    inv_a, inv_b = invoice(api, a), invoice(api, b, gross="238.00")
    for p in (a, b, archived):
        add_bank_account(api, p)
    r = api.patch(f"/api/parties/{archived['id']}", json={"archived": True})
    assert r.status_code == 200, r.text
    account(api, iban=PRIVAT_IBAN)
    upload(api, camt053([Tx("119.00", TODAY, name="Konzern", text="Zahlung")], iban=PRIVAT_IBAN))
    [line] = open_lines(api)
    s = line["suggestion"]
    assert s["shared_iban"] is True and s["reasons"] == ["iban_shared"]
    assert s["party_id"] is None and s["preselected"] == []
    assert {c["id"] for c in s["invoices"]} == {inv_a["id"], inv_b["id"]}


def test_lernen_nur_mit_recht_auf_kunden(api, db_url, tenant_id):
    p = party(api)
    inv = invoice(api, p)
    account(api, iban=PRIVAT_IBAN)
    upload(api, camt053([Tx("119.00", TODAY, text=f"RE {inv['number']}")], iban=PRIVAT_IBAN))
    [line] = open_lines(api)
    body = {"allocations": [{"invoice_id": inv["id"], "amount": "119.00"}], "learn": True}

    user = add_user(db_url, tenant_id, "bank@example.com", password="Ein-sicheres-Passwort-42")
    sql(
        db_url,
        "INSERT INTO role_permissions (role_id, permission) "
        "SELECT id, p FROM roles, unnest(ARRAY['bank.read', 'bank.import', 'rechnungen.read']) p "
        "WHERE key = 'production'",
    )
    assign_role(db_url, tenant_id, user, "production")  # Kunden nur lesen
    with TestClient(make_app(db_url, _candidates()), headers=CSRF) as c:
        login(c, "bank@example.com", "Ein-sicheres-Passwort-42")
        r = c.post(f"/api/bank/lines/{line['id']}/invoices", json=body)
        assert r.status_code == 200, r.text
        assert c.post("/api/bank/rules/migrate").status_code == 403
    # bezahlt, aber nichts beim Kunden gespeichert
    assert api.get(f"/api/parties/{p['id']}").json()["bank_accounts"] == []


def test_alte_regeln_in_den_kundenstamm(api, db_url):
    p = party(api)
    other = party(api, FIRMA | {"company_name": "Andere GmbH"})
    add_bank_account(api, other, ZWEITE_IBAN)  # schon vorhanden: nur Regel löschen
    for pattern, party_id, cls, note in [
        (KUNDE_IBAN, p["id"], "business", "gelernt"),
        (ZWEITE_IBAN, other["id"], "business", None),
        (PRIVAT_IBAN, None, "private", None),
        ("DE00123456789", p["id"], "business", None),  # ungültig: bleibt stehen
    ]:
        sql(
            db_url,
            "INSERT INTO bank_rules (id, kind, pattern, classification, party_id, note) "
            "VALUES (:id, 'iban', :pattern, :cls, :party, :note)",
            {"id": uuid.uuid4(), "pattern": pattern, "cls": cls, "party": party_id, "note": note},
        )
    sql(
        db_url,
        "INSERT INTO bank_rules (id, kind, pattern, classification, party_id) "
        "VALUES (:id, 'text', 'Fahrzeugfolie', 'business', :party)",
        {"id": uuid.uuid4(), "party": p["id"]},
    )

    r = api.post("/api/bank/rules/migrate")
    assert r.status_code == 200, r.text
    assert r.json()["moved"] == 2
    [(iban, reason)] = r.json()["failed"]
    assert iban.startswith("DE00") and reason
    [ba] = api.get(f"/api/parties/{p['id']}").json()["bank_accounts"]
    assert (ba["iban"], ba["note"]) == (KUNDE_IBAN, "gelernt")
    assert len(api.get(f"/api/parties/{other['id']}").json()["bank_accounts"]) == 1
    left = sorted((x["kind"], x["classification"]) for x in api.get("/api/bank/rules").json())
    assert left == [("iban", "business"), ("iban", "private"), ("text", "business")]
    # wiederholbar
    assert api.post("/api/bank/rules/migrate").json()["moved"] == 0
    events = [e["action"] for e in api.get("/api/audit").json()["items"]]
    assert "bank.rules_migrated" in events


def test_neue_iban_regel_ohne_kunde(api):
    p = party(api)
    r = api.post(
        "/api/bank/rules",
        json={
            "kind": "iban",
            "pattern": KUNDE_IBAN,
            "classification": "business",
            "party_id": p["id"],
        },
    )
    assert r.status_code == 422 and "Kundenakte" in r.json()["detail"][0]["msg"]
    r = api.post(
        "/api/bank/rules",
        json={
            "kind": "text",
            "pattern": "Folie",
            "classification": "business",
            "party_id": p["id"],
        },
    )
    assert r.status_code == 201


def _candidates():
    from auvo_erp_angebote import AngeboteModul
    from auvo_erp_artikel import ArtikelModul
    from auvo_erp_auftraege import AuftraegeModul
    from auvo_erp_rechnungen import RechnungenModul

    from auvo_erp_bank import BankModul

    return [
        ("artikel", lambda: ArtikelModul),
        ("angebote", lambda: AngeboteModul),
        ("auftraege", lambda: AuftraegeModul),
        ("rechnungen", lambda: RechnungenModul),
        ("bank", lambda: BankModul),
    ]
