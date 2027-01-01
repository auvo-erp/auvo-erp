"""Eingangsrechnungen 0.2: Herkunft, erkannte Lieferantendaten, „Als Lieferant anlegen“."""

import pytest
from auvo_erp.testing import CSRF, add_user, assign_role, login, make_app
from fastapi.testclient import TestClient
from sqlalchemy import exc
from test_eingangsrechnungen import BASE, sql, supplier

ERKANNT = {
    "name": "Folien Meyer KG",
    "street": "Hafenstr. 7",
    "postal_code": "20457",
    "city": "Hamburg",
    "vat_id": "DE 123 456 789",
    "iban": "DE02 1203 0000 0000 2020 51",
    "email": "buchhaltung@folien-meyer.example.com",
    "contact_name": "Anna Meyer",
}


def import_draft(api, file: str = "%PDF-1.4 Import 1", **supplier_values) -> dict:
    body = {"gross": "119.00", "file": file, "supplier": ERKANNT | supplier_values}
    r = api.post("/api/pruef/draft", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def test_entwurf_mit_herkunft_und_erkannten_daten(api, db_url):
    d = import_draft(api)
    assert d["party_id"] is None  # nicht im Stamm
    inv = api.get(f"{BASE}/{d['id']}").json()
    assert (inv["source"], inv["source_ref"]) == ("pruef", "mail-1")
    assert inv["supplier_name"] == "Folien Meyer KG"  # Name laut Beleg übernommen
    assert inv["supplier_data"]["contact_name"] == "Anna Meyer"
    assert inv["supplier_data"]["bic"] is None and inv["supplier_matches"] == []
    assert sql(db_url, "SELECT supplier_data->>'name' FROM ei_invoices")[0][0] == "Folien Meyer KG"


def test_lieferant_anlegen_und_zuordnen(api, db_url):
    d = import_draft(api)
    r = api.post(f"{BASE}/{d['id']}/create-supplier", json={})
    assert r.status_code == 200, r.text
    inv = r.json()
    assert inv["party_id"] and inv["supplier"] == "Folien Meyer KG"
    assert inv["supplier_matches"] == []

    party = api.get(f"/api/parties/{inv['party_id']}").json()
    assert party["is_supplier"] and not party["is_customer"]
    assert party["number"] == "100001"  # Lieferantennummer
    assert party["vat_id"] == "DE123456789"
    assert party["addresses"][0]["city"] == "Hamburg"
    assert [b["iban"] for b in party["bank_accounts"]] == ["DE02120300000000202051"]
    assert (party["contacts"][0]["first_name"], party["contacts"][0]["last_name"]) == (
        "Anna",
        "Meyer",
    )

    # zweimal geht nicht
    again = api.post(f"{BASE}/{d['id']}/create-supplier", json={})
    assert again.status_code == 409

    # nächster Import desselben Lieferanten: automatisch zugeordnet (USt-IdNr.)
    d2 = import_draft(api, file="%PDF-1.4 Import 2", name="Folien Meyer")
    assert d2["party_id"] == inv["party_id"]

    # nach dem Buchen schützt der GoBD-Trigger auch Herkunft und erkannte Daten
    api.patch(f"{BASE}/{d['id']}", json={"supplier_number": "FM-1"})
    r = api.post(f"{BASE}/{d['id']}/book")
    assert r.status_code == 200, r.text
    with pytest.raises(exc.DBAPIError):
        sql(db_url, "UPDATE ei_invoices SET supplier_data = NULL, source = NULL")


def test_vorhandener_partner_wird_vorgeschlagen(api):
    a = supplier(api, company_name="Folien Meyer KG")
    b = supplier(api, company_name="Folien Meyer KG", email="zweite@example.com")
    d = import_draft(api, vat_id=None, iban=None)
    assert d["party_id"] is None  # Name nicht eindeutig
    inv = api.get(f"{BASE}/{d['id']}").json()
    assert {m["id"] for m in inv["supplier_matches"]} == {a["id"], b["id"]}
    assert {m["by"] for m in inv["supplier_matches"]} == {"name"}

    r = api.post(f"{BASE}/{d['id']}/create-supplier", json={})
    assert r.status_code == 409 and "zuordnen" in r.json()["detail"]
    # trotzdem neu anlegen
    r = api.post(f"{BASE}/{d['id']}/create-supplier", json={"force": True})
    assert r.status_code == 200 and r.json()["party_id"] not in (a["id"], b["id"])

    # eindeutiger Name: sofort zugeordnet
    c = supplier(api, company_name="Druckhaus Süd GmbH")
    d2 = import_draft(
        api,
        file="%PDF-1.4 Import 2",
        name="Druckhaus Süd GmbH",
        vat_id=None,
        iban=None,
        email=None,  # sonst entscheidet die Domain (seit 0.54) vor dem Namen
    )
    assert d2["party_id"] == c["id"]


def test_ungueltige_angaben_und_rechte(api, db_url, tenant_id, module_candidates):
    d = import_draft(api, vat_id="DE1", postal_code="123")
    r = api.post(f"{BASE}/{d['id']}/create-supplier", json={})
    assert r.status_code == 422 and "USt-IdNr." in r.json()["detail"]

    # Entwurf von Hand ohne erkannte Daten
    manual = api.post(BASE, json={"supplier_name": "Kiosk"}).json()
    assert manual["source"] is None and manual["supplier_data"] is None
    r = api.post(f"{BASE}/{manual['id']}/create-supplier", json={})
    assert r.status_code == 409

    # Recht für Kunden fehlt: 403 mit Hinweis
    user = add_user(db_url, tenant_id, "einkauf@example.com", name="Einkauf")
    sql(
        db_url,
        "WITH r AS (INSERT INTO roles (id, key, name, description, is_system) "
        "VALUES (gen_random_uuid(), 'einkauf', 'Einkauf', '', false) RETURNING id) "
        "INSERT INTO role_permissions (role_id, permission) "
        "SELECT r.id, p FROM r, unnest(ARRAY['eingangsrechnungen.read', "
        "'eingangsrechnungen.write']) p",
    )
    assign_role(db_url, tenant_id, user, "einkauf")
    d2 = import_draft(api, file="%PDF-1.4 Import 2", vat_id=None)
    with TestClient(make_app(db_url, module_candidates), headers=CSRF) as c:
        login(c, "einkauf@example.com")
        r = c.post(f"{BASE}/{d2['id']}/create-supplier", json={})
        assert r.status_code == 403 and "Kunden anlegen" in r.json()["detail"]


def test_erkannte_daten_bearbeitet_anlegen(api, db_url):
    """Seit 0.53: Angaben aus dem Formular statt der erkannten Daten."""
    d = import_draft(api, contact_name=None)
    edited = ERKANNT | {
        "name": "  Folien Meyer GmbH & Co. KG ",
        "city": "Hamburg-Altona",
        "contact_name": "",
        "phone": "040 123456",
    }
    r = api.post(f"{BASE}/{d['id']}/create-supplier", json={"supplier": edited})
    assert r.status_code == 200, r.text
    inv = r.json()
    party = api.get(f"/api/parties/{inv['party_id']}").json()
    assert party["company_name"] == "Folien Meyer GmbH & Co. KG"
    assert party["addresses"][0]["city"] == "Hamburg-Altona"
    assert party["phone"] == "040 123456" and party["contacts"] == []
    # erkannte Daten bleiben als Herkunft unverändert
    assert inv["supplier_data"]["name"] == "Folien Meyer KG"
    assert inv["supplier_data"]["city"] == "Hamburg"


def test_lieferant_ohne_erkannte_daten_eingeben(api):
    """Seit 0.53: Import ohne erkannten Lieferanten und Entwurf von Hand."""
    manual = api.post(BASE, json={"supplier_name": "Kiosk"}).json()
    assert manual["supplier_data"] is None
    # ohne Angaben geht es weiterhin nicht
    assert api.post(f"{BASE}/{manual['id']}/create-supplier", json={}).status_code == 409

    # Anschrift nur teilweise: nicht still weglassen
    partial = {"name": "Kiosk am Markt", "street": "Markt 1"}
    r = api.post(f"{BASE}/{manual['id']}/create-supplier", json={"supplier": partial})
    assert r.status_code == 422 and "Anschrift unvollständig" in r.json()["detail"]
    # Name fehlt
    r = api.post(f"{BASE}/{manual['id']}/create-supplier", json={"supplier": {"name": " "}})
    assert r.status_code == 422
    # ungültige USt-IdNr. meldet der Kundenstamm
    bad = {"name": "Kiosk am Markt", "vat_id": "DE1"}
    r = api.post(f"{BASE}/{manual['id']}/create-supplier", json={"supplier": bad})
    assert r.status_code == 422 and "USt-IdNr." in r.json()["detail"]

    full = {
        "name": "Kiosk am Markt",
        "street": "Markt 1",
        "postal_code": "20095",
        "city": "Hamburg",
        "iban": "DE02 1203 0000 0000 2020 51",
        "contact_name": "Jan Kurz",
    }
    r = api.post(f"{BASE}/{manual['id']}/create-supplier", json={"supplier": full})
    assert r.status_code == 200, r.text
    party = api.get(f"/api/parties/{r.json()['party_id']}").json()
    assert party["is_supplier"] and party["addresses"][0]["postal_code"] == "20095"
    assert [b["iban"] for b in party["bank_accounts"]] == ["DE02120300000000202051"]
    assert party["contacts"][0]["last_name"] == "Kurz"

    # gleiche IBAN bei einem weiteren Beleg: Treffer melden, mit force trotzdem anlegen
    other = api.post(BASE, json={"supplier_name": "Kiosk"}).json()
    again = {"name": "Kiosk Nord", "iban": "DE02120300000000202051"}
    r = api.post(f"{BASE}/{other['id']}/create-supplier", json={"supplier": again})
    assert r.status_code == 409 and "Kiosk am Markt" in r.json()["detail"]
    r = api.post(f"{BASE}/{other['id']}/create-supplier", json={"supplier": again, "force": True})
    assert r.status_code == 200, r.text


def test_zuordnung_ueber_mail_domain(api):
    """Seit 0.54: ohne USt-IdNr. und IBAN entscheidet die Domain der Mailadresse."""
    from auvo_erp_eingangsrechnungen.intake.service import sender_address

    p = supplier(api, company_name="Folien Meyer KG", email="info@folien-meyer.example.com")
    d = import_draft(api, vat_id=None, iban=None, name="Folien Meyer")
    assert d["party_id"] == p["id"]  # buchhaltung@… wie info@…

    # Freemailer: die Domain sagt nichts, kein Partner
    d2 = import_draft(
        api, file="%PDF-1.4 Import 2", vat_id=None, iban=None, name="Kiosk", email="kiosk@gmx.de"
    )
    assert d2["party_id"] is None

    own = frozenset({"@auvo.example"})
    assert sender_address("Folien Meyer <rechnung@folien-meyer.example.com>", own) == (
        "rechnung@folien-meyer.example.com"
    )
    assert sender_address("Ich <ich@AUVO.example>", own) is None  # weitergeleitet
    assert sender_address(None, own) is None


def test_schnittstelle_dubletten(api):
    import hashlib

    from test_eingangsrechnungen import draft, supplier

    d = import_draft(api, file="%PDF-1.4 Dublette")
    sha = hashlib.sha256(b"%PDF-1.4 Dublette").hexdigest()
    assert api.get(f"/api/pruef/by-file/{sha}").json()["id"] == d["id"]
    assert api.get(f"/api/pruef/by-file/{'0' * 64}").json()["id"] is None

    p = supplier(api, company_name="Papier AG")
    other = supplier(api, company_name="Andere AG")
    inv = draft(api, p, supplier_number="re 4711")  # 25,00 + Steuer = 29,15
    q = {"number": "RE4711"}
    assert api.get("/api/pruef/find", params=q).json() == [inv["id"]]
    assert api.get("/api/pruef/find", params=q | {"gross": "29.15"}).json() == [inv["id"]]
    assert api.get("/api/pruef/find", params=q | {"gross": "29.16"}).json() == []
    assert api.get("/api/pruef/find", params=q | {"party_id": p["id"]}).json() == [inv["id"]]
    assert api.get("/api/pruef/find", params=q | {"party_id": other["id"]}).json() == []
    # storniert zählt nicht: Entwurf löschen
    api.delete(f"{BASE}/{inv['id']}")
    assert api.get("/api/pruef/find", params=q).json() == []
