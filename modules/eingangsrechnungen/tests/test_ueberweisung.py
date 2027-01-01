"""Überweisung vorbereiten (GiroCode): Betrag mit Skonto und Gutschriften, IBAN aus Stamm oder
Beleg mit Warnung, Verwendungszweck, Vermerk, Sammelüberweisung je Lieferant, Rechte."""

from datetime import timedelta

from auvo_erp.testing import CSRF, add_user, assign_role, login, make_app
from fastapi.testclient import TestClient
from test_eingangsrechnungen import BASE, PDF, TODAY, booked, draft, pay, sql, supplier, upload

from auvo_erp_eingangsrechnungen import EingangsrechnungenModul

T = "/api/eingangsrechnungen/transfers"
IBAN = "DE89370400440532013000"
OTHER_IBAN = "DE02120300000000202051"


def account(api, p: dict, iban: str = IBAN, **values) -> dict:
    r = api.post(f"/api/parties/{p['id']}/bank-accounts", json={"iban": iban} | values)
    assert r.status_code == 201, r.text
    return r.json()


def items(*invoices, skonto: bool = True) -> dict:
    return {"items": [{"invoice_id": i["id"], "skonto": skonto} for i in invoices]}


def credit(api, p: dict, number: str = "GS-12", price: str = "5.00") -> dict:
    inv = draft(
        api,
        p,
        kind="credit_note",
        supplier_number=number,
        lines=[{"name": "Reklamation", "unit_price": price, "tax_rate": 19}],
    )
    assert upload(api, inv, PDF + number.encode()).status_code == 201
    return api.post(f"{BASE}/{inv['id']}/book").json()


def test_einzelne_rechnung_mit_stammkonto_und_vermerk(api):
    p = supplier(api)
    account(api, p, bic="COBADEFFXXX", holder="Textil Nord")
    inv = booked(api, p, payment_reference="KD 77 RE-4711")

    r = api.post(f"{T}/preview", json=items(inv))
    assert r.status_code == 200, r.text
    pv = r.json()
    assert (pv["recipient"], pv["iban"], pv["bic"]) == ("Textil Nord", IBAN, "COBADEFFXXX")
    assert pv["amount"] == "29.15"
    assert pv["reference"] == "KD 77 RE-4711"  # Zahlungsreferenz unverändert
    assert pv["errors"] == [] and pv["warnings"] == []

    r = api.post(T, json=items(inv))
    assert r.status_code == 201, r.text
    t = r.json()
    assert t["qr"].startswith("data:image/svg+xml")
    assert t["invoices"] == ["RE-4711"] and t["amount"] == "29.15"

    # Vermerk am Beleg und Warnung beim zweiten Mal; die Zahlung kommt erst von der Bank
    out = api.get(f"{BASE}/{inv['id']}").json()
    assert out["status"] == "open"
    assert [n["amount"] for n in out["transfers"]] == ["29.15"]
    assert out["transfers"][0]["created_by"]
    pv = api.post(f"{T}/preview", json=items(inv)).json()
    assert any("schon eine Überweisung vorbereitet" in w for w in pv["warnings"])

    assert api.get(f"{T}/{t['id']}").json()["qr"] == t["qr"]
    assert [x["id"] for x in api.get(T).json()] == [t["id"]]
    assert api.delete(f"{T}/{t['id']}").status_code == 204
    assert api.get(f"{BASE}/{inv['id']}").json()["transfers"] == []


def test_skonto_wird_abgezogen_solange_die_frist_laeuft(api):
    p = supplier(api)
    account(api, p)
    inv = booked(api, p, skonto_percent=2, skonto_days=10)
    pv = api.post(f"{T}/preview", json=items(inv)).json()
    assert (pv["amount"], pv["lines"][0]["skonto"]) == ("28.57", "0.58")
    assert pv["reference"] == "Rechnung RE-4711 abzgl. Skonto"
    pv = api.post(f"{T}/preview", json=items(inv, skonto=False)).json()
    assert (pv["amount"], pv["reference"]) == ("29.15", "Rechnung RE-4711")

    old = booked(
        api,
        p,
        PDF + b"alt",
        supplier_number="RE-1",
        invoice_date=str(TODAY - timedelta(days=20)),
        skonto_percent=2,
        skonto_days=10,
    )
    pv = api.post(f"{T}/preview", json=items(old)).json()
    assert pv["amount"] == "29.15" and pv["lines"][0]["skonto_possible"] is None


def test_sammelueberweisung_mit_gutschrift_und_teilzahlung(api):
    p = supplier(api)
    account(api, p)
    a = booked(api, p)
    b = booked(api, p, PDF + b"2", supplier_number="RE-4712")
    assert pay(api, b, "9.15").status_code == 201
    gs = credit(api, p)

    pv = api.post(f"{T}/preview", json=items(a, b, gs)).json()
    assert pv["errors"] == []
    assert [ln["amount"] for ln in pv["lines"]] == ["29.15", "20.00", "-5.95"]
    assert pv["amount"] == "43.20"
    assert pv["reference"] == "Rechnungen RE-4711, RE-4712 abzgl. Gutschrift GS-12"
    assert any("verrechnen" in w for w in pv["warnings"])
    t = api.post(T, json=items(a, b, gs)).json()
    assert t["invoices"] == ["RE-4711", "RE-4712", "GS-12"]

    # nur Gutschriften oder mehr Gutschrift als Rechnung: nicht überweisbar
    pv = api.post(f"{T}/preview", json=items(gs)).json()
    assert pv["errors"] and "Mindestens eine Rechnung" in pv["errors"][0]
    big = credit(api, p, "GS-13", "50.00")
    pv = api.post(f"{T}/preview", json=items(a, big)).json()
    assert pv["errors"] == ["Die Gutschriften sind höher als die Rechnungen"]
    r = api.post(T, json=items(a, big))
    assert r.status_code == 409 and "höher" in r.json()["detail"]


def test_offene_belege_nach_lieferant(api):
    p = supplier(api)
    account(api, p)
    q = supplier(api, company_name="Druckfarben Süd GmbH", email="info@farben-sued.example.com")
    a = booked(api, p, due_date=str(TODAY + timedelta(days=30)))
    booked(api, q, PDF + b"q", supplier_number="DS-1", due_date=str(TODAY + timedelta(days=3)))
    credit(api, p)
    booked(
        api,
        None,
        PDF + b"bon",
        supplier_name="Baumarkt",
        supplier_number="BON-1",
        due_date=str(TODAY + timedelta(days=60)),
    )
    draft(api, p, supplier_number="ENTWURF")  # Entwürfe nicht
    api.post(T, json=items(a))

    groups = api.get(f"{T}/open").json()
    assert [g["supplier"] for g in groups] == [
        "Druckfarben Süd GmbH",
        "Textil Großhandel Nord GmbH",
        "Baumarkt",
    ]
    nord = groups[1]
    assert nord["has_account"] and not groups[0]["has_account"]
    assert [i["supplier_number"] for i in nord["invoices"]] == ["RE-4711", "GS-12"]
    assert nord["total"] == "23.20"
    assert len(nord["invoices"][0]["prepared"]) == 1


def test_iban_vom_beleg_und_warnung_bei_abweichung(api):
    p = supplier(api)
    inv = booked(api, p, iban=OTHER_IBAN)
    pv = api.post(f"{T}/preview", json=items(inv)).json()
    assert pv["iban"] == OTHER_IBAN and pv["errors"] == []
    assert any("keine Bankverbindung hinterlegt" in w for w in pv["warnings"])

    account(api, p)
    pv = api.post(f"{T}/preview", json=items(inv)).json()
    assert pv["iban"] == IBAN
    assert any("weicht von der Bankverbindung des Lieferanten ab" in w for w in pv["warnings"])

    # mehrere Konten: Auswahl, fremdes Konto abgelehnt
    second = account(api, p, OTHER_IBAN)
    pv = api.post(f"{T}/preview", json=items(inv) | {"bank_account_id": second["id"]}).json()
    assert pv["iban"] == OTHER_IBAN and pv["warnings"] == [] and len(pv["accounts"]) == 2
    q = supplier(api, company_name="Andere GmbH", email="x@andere.example.com")
    foreign = account(api, q, "DE75512108001245126199")
    r = api.post(f"{T}/preview", json=items(inv) | {"bank_account_id": foreign["id"]})
    assert r.status_code == 409


def test_ohne_iban_und_ohne_lieferant(api):
    p = supplier(api)
    inv = booked(api, p)
    pv = api.post(f"{T}/preview", json=items(inv)).json()
    assert pv["errors"] == [
        "Keine IBAN: Bankverbindung beim Lieferanten oder IBAN am Beleg eintragen"
    ]
    assert api.post(T, json=items(inv)).status_code == 409

    bon = booked(api, None, PDF + b"bon", supplier_name="Baumarkt", iban=IBAN)
    pv = api.post(f"{T}/preview", json=items(bon)).json()
    assert (pv["recipient"], pv["iban"], pv["errors"]) == ("Baumarkt", IBAN, [])
    bon2 = booked(api, None, PDF + b"bon2", supplier_name="Baumarkt", supplier_number="B2")
    r = api.post(f"{T}/preview", json=items(bon, bon2))
    assert r.status_code == 409 and "Lieferanten aus dem Stamm" in r.json()["detail"]


def test_nur_offene_belege_eines_lieferanten(api):
    p = supplier(api)
    q = supplier(api, company_name="Andere GmbH", email="x@andere.example.com")
    a = booked(api, p)
    b = booked(api, q, PDF + b"q", supplier_number="X-1")
    r = api.post(f"{T}/preview", json=items(a, b))
    assert r.status_code == 409 and "einen Lieferanten" in r.json()["detail"]
    d = draft(api, p, supplier_number="ENTWURF")
    r = api.post(f"{T}/preview", json=items(d))
    assert r.status_code == 409 and "nicht offen" in r.json()["detail"]
    r = api.post(f"{T}/preview", json={"items": [{"invoice_id": a["id"]}] * 2})
    assert r.status_code == 409


def test_langer_verwendungszweck_wird_gekuerzt(api):
    p = supplier(api)
    account(api, p)
    invoices = [
        booked(api, p, PDF + str(n).encode(), supplier_number=f"RECHNUNG-2026-{n:06}")
        for n in range(8)
    ]
    pv = api.post(f"{T}/preview", json=items(*invoices)).json()
    assert len(pv["reference"]) == 140 and pv["reference"].endswith("…")
    assert any("gekürzt" in w for w in pv["warnings"])


def test_vorbereiten_braucht_recht_zahlen(db_url, tenant_id, api):
    p = supplier(api)
    account(api, p)
    inv = booked(api, p)
    user = add_user(db_url, tenant_id, "lesen@example.com", name="Lesen")
    sql(
        db_url,
        "WITH r AS (INSERT INTO roles (id, key, name, description, is_system) "
        "VALUES (gen_random_uuid(), 'lesen', 'Lesen', '', false) RETURNING id) "
        "INSERT INTO role_permissions (role_id, permission) "
        "SELECT r.id, 'eingangsrechnungen.read' FROM r",
    )
    assign_role(db_url, tenant_id, user, "lesen")
    candidates = [("eingangsrechnungen", lambda: EingangsrechnungenModul)]
    with TestClient(make_app(db_url, candidates), headers=CSRF) as c:
        login(c, "lesen@example.com")
        assert c.get(f"{T}/open").status_code == 200
        assert c.post(f"{T}/preview", json=items(inv)).status_code == 200
        assert c.post(T, json=items(inv)).status_code == 403


# ---------- SEPA-Datei (pain.001, seit 0.57) ----------

NS = {"p": "urn:iso:std:iso:20022:tech:xsd:pain.001.001.09"}
COMPANY = {
    "company_name": "Muster Werbetechnik",
    "street": "Musterweg 1",
    "postal_code": "12345",
    "city": "Musterstadt",
    "iban": "DE75512108001245126199",
    "bic": "SOGEDEFFXXX",
}


def test_sepa_datei_fuer_mehrere_lieferanten(api):
    from xml.etree import ElementTree as ET

    assert api.put("/api/company", json=COMPANY).status_code == 200
    p = supplier(api, company_name="Textil & Co. Großhandel")
    account(api, p, bic="COBADEFFXXX")
    q = supplier(api, company_name="Druckfarben Süd GmbH", email="info@farben-sued.example.com")
    account(api, q, OTHER_IBAN)
    a = booked(api, p, skonto_percent=2, skonto_days=10)
    b = booked(api, q, PDF + b"q", supplier_number="DS-1")
    day = TODAY + timedelta(days=2)
    body = {"transfers": [items(a), items(b)], "execution_date": str(day)}

    r = api.post(f"{T}/sepa", json=body)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/xml")
    assert "attachment" in r.headers["content-disposition"]
    doc = ET.fromstring(r.content)
    assert doc.findtext("p:CstmrCdtTrfInitn/p:GrpHdr/p:NbOfTxs", namespaces=NS) == "2"
    assert doc.findtext("p:CstmrCdtTrfInitn/p:GrpHdr/p:CtrlSum", namespaces=NS) == "57.72"
    pmt = doc.find("p:CstmrCdtTrfInitn/p:PmtInf", NS)
    assert pmt.findtext("p:BtchBookg", namespaces=NS) == "false"
    assert pmt.findtext("p:ReqdExctnDt/p:Dt", namespaces=NS) == str(day)
    assert pmt.findtext("p:Dbtr/p:Nm", namespaces=NS) == "Muster Werbetechnik"
    assert pmt.findtext("p:DbtrAcct/p:Id/p:IBAN", namespaces=NS) == COMPANY["iban"]
    txs = pmt.findall("p:CdtTrfTxInf", NS)
    got = [
        (
            t.findtext("p:Cdtr/p:Nm", namespaces=NS),
            t.findtext("p:CdtrAcct/p:Id/p:IBAN", namespaces=NS),
            t.findtext("p:Amt/p:InstdAmt", namespaces=NS),
            t.findtext("p:RmtInf/p:Ustrd", namespaces=NS),
            t.findtext("p:CdtrAgt/p:FinInstnId/p:BICFI", namespaces=NS),
        )
        for t in txs
    ]
    assert got == [
        ("Textil + Co. Großhandel", IBAN, "28.57", "Rechnung RE-4711 abzgl. Skonto", "COBADEFFXXX"),
        ("Druckfarben Süd GmbH", OTHER_IBAN, "29.15", "Rechnung DS-1", None),
    ]

    # Vermerke mit Nachrichten-ID; erneut herunterladen ergibt dieselbe Datei
    listed = api.get(T).json()
    assert len(listed) == 2 and len({t["sepa_msg_id"] for t in listed}) == 1
    assert listed[0]["execution_date"] == str(day)
    assert {t["id"].replace("-", "") for t in listed} == {
        t.findtext("p:PmtId/p:EndToEndId", namespaces=NS) for t in txs
    }
    again = api.get(f"{T}/sepa/{listed[0]['sepa_msg_id']}")
    assert again.status_code == 200 and again.content == r.content
    assert api.get(f"{T}/sepa/GIBT-ES-NICHT").status_code == 404


def test_sepa_datei_pruefungen(api):
    p = supplier(api)
    account(api, p)
    a = booked(api, p)
    r = api.post(f"{T}/sepa", json={"transfers": [items(a)]})
    assert r.status_code == 409 and "Firmendaten" in r.json()["detail"]
    assert api.put("/api/company", json=COMPANY).status_code == 200
    r = api.post(f"{T}/sepa", json={"transfers": [items(a), items(a)]})
    assert r.status_code == 409 and "mehreren" in r.json()["detail"]
    old = str(TODAY - timedelta(days=1))
    r = api.post(f"{T}/sepa", json={"transfers": [items(a)], "execution_date": old})
    assert r.status_code == 422
    q = supplier(api, company_name="Ohne Konto GmbH", email="x@ohne.example.com")
    b = booked(api, q, PDF + b"q", supplier_number="X-1")
    r = api.post(f"{T}/sepa", json={"transfers": [items(a), items(b)]})
    assert r.status_code == 409 and r.json()["detail"].startswith("Ohne Konto GmbH: Keine IBAN")
    assert api.get(T).json() == []  # nichts vermerkt


def test_sepa_zeichensatz():
    from auvo_erp_eingangsrechnungen.sepa import sepa_text

    assert sepa_text("Müller & Söhne – Café „Zur Post“ €", 70) == "Müller + Söhne - Cafe 'Zur Post'"
    assert sepa_text("a" * 200, 140) == "a" * 140


# ---------- IBAN beim Lieferanten (seit 0.58) ----------


def test_iban_vom_beleg_beim_lieferanten_speichern(api):
    p = supplier(api)
    inv = booked(api, p, iban=OTHER_IBAN)
    assert inv["iban_check"] == "missing"
    pv = api.post(f"{T}/preview", json=items(inv)).json()
    assert (pv["iban_source"], pv["iban_invoice_id"]) == ("invoice", inv["id"])

    r = api.post(f"{BASE}/{inv['id']}/iban-to-supplier")
    assert r.status_code == 200, r.text
    assert r.json()["iban_check"] == "match"
    party = api.get(f"/api/parties/{p['id']}").json()
    assert [b["iban"] for b in party["bank_accounts"]] == [OTHER_IBAN]
    pv = api.post(f"{T}/preview", json=items(inv)).json()
    assert (pv["iban_source"], pv["iban_invoice_id"], pv["warnings"]) == ("party", None, [])
    # zweimal schadet nicht
    assert api.post(f"{BASE}/{inv['id']}/iban-to-supplier").status_code == 200

    other = booked(api, p, PDF + b"x", supplier_number="RE-2", iban=IBAN)
    assert other["iban_check"] == "differs"
    assert booked(api, p, PDF + b"y", supplier_number="RE-3")["iban_check"] is None
    bon = booked(api, None, PDF + b"bon", supplier_name="Baumarkt", iban=IBAN)
    assert bon["iban_check"] is None
    r = api.post(f"{BASE}/{bon['id']}/iban-to-supplier")
    assert r.status_code == 409 and "kein Lieferant" in r.json()["detail"]


def test_iban_speichern_braucht_recht_kunden_bearbeiten(db_url, tenant_id, api):
    p = supplier(api)
    inv = booked(api, p, iban=IBAN)
    user = add_user(db_url, tenant_id, "einkauf@example.com", name="Einkauf")
    sql(
        db_url,
        "WITH r AS (INSERT INTO roles (id, key, name, description, is_system) "
        "VALUES (gen_random_uuid(), 'einkauf2', 'Einkauf', '', false) RETURNING id) "
        "INSERT INTO role_permissions (role_id, permission) "
        "SELECT r.id, p FROM r, unnest(ARRAY['eingangsrechnungen.read', "
        "'eingangsrechnungen.write', 'parties.read']) p",
    )
    assign_role(db_url, tenant_id, user, "einkauf2")
    candidates = [("eingangsrechnungen", lambda: EingangsrechnungenModul)]
    with TestClient(make_app(db_url, candidates), headers=CSRF) as c:
        login(c, "einkauf@example.com")
        assert c.post(f"{BASE}/{inv['id']}/iban-to-supplier").status_code == 403
