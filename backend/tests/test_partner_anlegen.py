"""Kern 0.30: Partner zu erkannten Angaben finden und neu anlegen (z. B. Lieferant einer
eingelesenen Rechnung)."""

import uuid

import pytest
from test_import_schnittstelle import run

from auvo_erp import core_api

IBAN = "DE02120300000000202051"


def new_party(api, **extra) -> dict:
    data = {
        "kind": "company",
        "company_name": "Papier Müller GmbH",
        "is_customer": False,
        "is_supplier": True,
    }
    r = api.post("/api/parties", json={**data, **extra})
    assert r.status_code == 201, r.text
    return r.json()


def find(db_url, tenant_id, **kw):
    async def go(session):
        return [(m.party.id, m.by) for m in await core_api.find_parties(session, **kw)]

    return run(db_url, tenant_id, go, commit=False)


def test_partner_finden_nach_reihenfolge(api, db_url, tenant_id):
    a = new_party(api, vat_id="DE123456789", tax_number="12/345/67890")
    b = new_party(api, company_name="Druckerei Schmidt", tax_number="2234567890")
    api.post(f"/api/parties/{b['id']}/bank-accounts", json={"iban": IBAN})
    archived = new_party(api, company_name="Alt GmbH", vat_id="DE999999999")
    api.patch(f"/api/parties/{archived['id']}", json={"archived": True})
    ida, idb = uuid.UUID(a["id"]), uuid.UUID(b["id"])

    # USt-IdNr. geht vor, Schreibweise egal
    assert find(db_url, tenant_id, vat_id="de 123 456 789", iban=IBAN) == [(ida, "vat_id")]
    # Steuernummer: nur Ziffern zählen
    assert find(db_url, tenant_id, tax_number="12345 67890") == [(ida, "tax_number")]
    # unbekannte USt-IdNr. → weiter mit IBAN
    assert find(db_url, tenant_id, vat_id="DE111111111", iban="DE02 1203 0000 0000 2020 51") == [
        (idb, "iban")
    ]
    # Name genau, ohne Groß-/Kleinschreibung, Leerzeichen bereinigt
    assert find(db_url, tenant_id, name="  druckerei   SCHMIDT ") == [(idb, "name")]
    assert find(db_url, tenant_id, name="Druckerei") == []
    # Rolle: Kunde gesucht, beide sind nur Lieferanten
    assert find(db_url, tenant_id, vat_id="DE123456789", role="customer") == []
    # archiviert zählt nicht, ungültige Angaben werden übergangen
    assert find(db_url, tenant_id, vat_id="DE999999999") == []
    assert find(db_url, tenant_id, vat_id="XX", iban="DE00", tax_number="12") == []
    assert find(db_url, tenant_id) == []

    # Zwei Partner mit gleichem Namen: beide, der Aufrufer fragt nach
    c = new_party(api, company_name="Druckerei Schmidt")
    hits = find(db_url, tenant_id, name="Druckerei Schmidt")
    assert {h[0] for h in hits} == {idb, uuid.UUID(c["id"])}


def test_partner_finden_nach_mail_domain(api, db_url, tenant_id):
    """Seit 0.54: Domain der Mailadressen nach IBAN, vor dem Namen."""
    a = new_party(api, company_name="Folien Meyer KG", email="info@folien-meyer.example")
    b = new_party(api, company_name="Druck Süd", invoice_email="RE@Druck-Sued.example")
    c = new_party(api, company_name="Textil Nord")
    r = api.post(
        f"/api/parties/{c['id']}/contacts", json={"last_name": "Kurz", "email": "k@textil.example"}
    )
    assert r.status_code == 201, r.text
    new_party(api, company_name="Privat", email="jemand@gmx.de")
    ida, idb, idc = (uuid.UUID(x["id"]) for x in (a, b, c))

    assert find(db_url, tenant_id, emails=["Anna <buchhaltung@folien-meyer.example>"]) == [
        (ida, "email")
    ]
    assert find(db_url, tenant_id, emails=["x@druck-sued.example"]) == [(idb, "email")]
    assert find(db_url, tenant_id, emails=["rechnung@textil.example"]) == [(idc, "email")]
    # nur genau die Domain, keine Subdomain oder ähnliche Domain
    assert find(db_url, tenant_id, emails=["a@sub.textil.example", "a@xtextil.example"]) == []
    # Freemailer zählen nicht, die nächste Adresse schon
    assert find(db_url, tenant_id, emails=["jemand@gmx.de", "a@textil.example"]) == [(idc, "email")]
    # Name nach der Domain, IBAN davor
    assert find(db_url, tenant_id, emails=["a@textil.example"], name="Druck Süd") == [
        (idc, "email")
    ]
    assert core_api.mail_domain("Name <A@Example.COM>") == "example.com"
    assert core_api.mail_domain("kein mail") is None


def test_partner_neu_anlegen(api, db_url, tenant_id):
    async def create(session):
        return await core_api.create_party(
            session,
            data={
                "kind": "company",
                "company_name": "Folien Meyer KG",
                "is_supplier": True,
                "vat_id": "DE 123456789",
                "email": "rechnung@example.com",
                "addresses": [
                    {"kind": "billing", "street": "Weg 2", "postal_code": "54321", "city": "Ort"}
                ],
            },
            contacts=[{"first_name": "Max", "last_name": "Meyer"}],
            bank_accounts=[{"iban": IBAN}, {"iban": "DE00"}],
        )

    res = run(db_url, tenant_id, create)
    assert res.created and res.changed == []
    assert res.warnings and "Bankverbindung 2" in res.warnings[0]
    party = api.get(f"/api/parties/{res.party_id}").json()
    # Lieferant: Nummer aus dem Kreis „supplier“ (ab 100001)
    assert party["number"] == "100001" and party["vat_id"] == "DE123456789"
    assert party["contacts"][0]["is_primary"] and party["addresses"][0]["city"] == "Ort"
    assert [b["iban"] for b in party["bank_accounts"]] == [IBAN]
    # Zweiter Aufruf legt neu an (Dubletten prüft der Aufrufer mit find_parties)
    again = run(db_url, tenant_id, create)
    assert again.party_id != res.party_id
    assert len(find(db_url, tenant_id, vat_id="DE123456789")) == 2

    # Audit-Log wie bei jeder Änderung
    log = api.get("/api/audit", params={"entity_id": str(res.party_id)}).json()
    assert any(e["action"].endswith(".created") for e in log["items"])

    # Prüfregeln mit deutschen Gründen
    async def bad(session):
        with pytest.raises(core_api.ImportRejected) as exc:
            await core_api.create_party(
                session, data={"kind": "company", "company_name": "", "vat_id": "DE1"}
            )
        return exc.value.messages

    messages = run(db_url, tenant_id, bad, commit=False)
    assert any("USt-IdNr." in m for m in messages)


def test_partner_nach_email(api, db_url, tenant_id):
    """Seit 0.46: Partner über E-Mail finden (Partei, Rechnungsadresse, Ansprechpartner)."""
    p = new_party(api, email="zentrale@example.com", invoice_email="rechnung@example.com")
    contact = api.post(
        f"/api/parties/{p['id']}/contacts",
        json={"first_name": "Anna", "last_name": "Muster", "email": "anna@example.com"},
    ).json()
    archived = new_party(api, company_name="Alt GmbH", email="alt@example.com")
    api.patch(f"/api/parties/{archived['id']}", json={"archived": True})
    pid, cid = uuid.UUID(p["id"]), uuid.UUID(contact["id"])

    def by_email(addr):
        async def go(session):
            return [
                (m.party.id, m.contact_id, m.by)
                for m in await core_api.party_by_email(session, addr)
            ]

        return run(db_url, tenant_id, go, commit=False)

    assert by_email("ZENTRALE@example.com") == [(pid, None, "party_email")]
    assert by_email("rechnung@example.com") == [(pid, None, "invoice_email")]
    assert by_email("anna@example.com") == [(pid, cid, "contact_email")]
    assert by_email("alt@example.com") == []  # archiviert zählt nicht
    assert by_email("niemand@example.com") == []
    assert by_email("kein-pattern") == []
