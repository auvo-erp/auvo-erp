"""Tests für den Kundenstamm gegen eine echte PostgreSQL-Datenbank."""

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine

from auvo_erp.db import Base
from auvo_erp.models import load_all_models
from auvo_erp.modules.registry import discover

FIRMA = {
    "kind": "company",
    "company_name": "Brandt Logistik GmbH",
    "legal_form": "GmbH",
    "email": "info@brandt-logistik.de",
    "vat_id": "de 123 456 789",
    "invoice_format": "zugferd",
    "contacts": [
        {"first_name": "Olaf", "last_name": "Peters", "position": "Fuhrpark"},
        {"first_name": "Jana", "last_name": "Brandt", "is_primary": True},
    ],
    "addresses": [
        {"kind": "billing", "street": "Am Hafen 12", "postal_code": "20457", "city": "Hamburg"},
        {"kind": "shipping", "street": "Lagerweg 3", "postal_code": "21107", "city": "Hamburg"},
    ],
}


def create(api, **overrides):
    body = {**FIRMA, **overrides}
    r = api.post("/api/parties", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_migration_entspricht_dem_modell(db_url):
    load_all_models()
    # Tabellen installierter Module (Präfix "<id>_") prüft jedes Modul in seinen eigenen Tests
    prefixes = tuple(f"{name}_" for name, _ in discover())

    def core_only(obj, name, type_, reflected, compare_to) -> bool:
        table = name if type_ == "table" else getattr(getattr(obj, "table", None), "name", "")
        return not (table or "").startswith(prefixes)

    engine = create_engine(db_url)
    with engine.connect() as conn:
        context = MigrationContext.configure(conn, opts={"include_object": core_only})
        diff = compare_metadata(context, Base.metadata)
    engine.dispose()
    assert diff == [], diff


def test_firma_anlegen(api):
    p = create(api)
    assert p["number"].isdigit() and int(p["number"]) >= 10001
    assert p["display_name"] == "Brandt Logistik GmbH"
    assert p["vat_id"] == "DE123456789"
    primary = [c for c in p["contacts"] if c["is_primary"]]
    assert [c["last_name"] for c in primary] == ["Brandt"]
    assert p["contacts"][0]["last_name"] == "Brandt"  # Hauptansprechpartner zuerst
    assert all(a["is_default"] for a in p["addresses"])  # je Art die erste


def test_privatperson_braucht_nachnamen(api):
    r = api.post("/api/parties", json={"kind": "person", "first_name": "Anna"})
    assert r.status_code == 422
    r = api.post(
        "/api/parties", json={"kind": "person", "first_name": "Anna", "last_name": "Meier"}
    )
    assert r.status_code == 201
    assert r.json()["display_name"] == "Anna Meier"
    assert r.json()["invoice_format"] == "standard"  # wie in den Rechnungseinstellungen


def test_ungueltige_ust_id_und_plz(api):
    assert api.post("/api/parties", json={**FIRMA, "vat_id": "DE12345"}).status_code == 422
    bad = {**FIRMA, "addresses": [{"street": "X 1", "postal_code": "123", "city": "Y"}]}
    assert api.post("/api/parties", json=bad).status_code == 422
    # Ausland: andere Postleitzahlformate sind erlaubt
    ok = {
        **FIRMA,
        "addresses": [
            {"street": "Rue 1", "postal_code": "L-1234", "city": "Luxemburg", "country": "LU"}
        ],
    }
    assert api.post("/api/parties", json=ok).status_code == 201


def test_eigene_nummer_und_doppelte_nummer(api):
    p = create(api, number="K-4711")
    assert p["number"] == "K-4711"
    r = api.post("/api/parties", json={**FIRMA, "number": "K-4711"})
    assert r.status_code == 409


def test_lieferanten_aus_eigenem_nummernkreis(api):
    kunde = create(api)
    lieferant = create(api, company_name="Folien AG", is_customer=False, is_supplier=True)
    beides = create(api, company_name="Werbe KG", is_supplier=True)
    assert kunde["number"] == "10001"
    assert (lieferant["number"], beides["number"]) == ("100001", "100002")
    assert create(api, company_name="Zweiter Kunde")["number"] == "10002"
    # Rollenwechsel ändert die Nummer nicht
    r = api.patch(f"/api/parties/{kunde['id']}", json={"is_supplier": True})
    assert r.status_code == 200 and r.json()["number"] == "10001"
    ranges = {x["key"]: x["label"] for x in api.get("/api/number-ranges").json()}
    assert ranges["supplier"] == "Lieferantennummern"


def test_suche_filter_und_seiten(api):
    create(api)
    create(
        api,
        company_name="Alpen Outdoor GmbH",
        email="info@alpen-outdoor.de",
        contacts=[{"last_name": "Maier"}],
        addresses=[{"street": "Bergstr. 1", "postal_code": "80331", "city": "München"}],
        is_supplier=True,
    )
    create(
        api,
        kind="person",
        company_name=None,
        first_name="Lea",
        last_name="Hansen",
        email=None,
        vat_id=None,
        contacts=[],
        addresses=[],
        is_customer=False,
        is_prospect=True,
    )

    def names(**params):
        r = api.get("/api/parties", params=params)
        assert r.status_code == 200, r.text
        return [i["display_name"] for i in r.json()["items"]]

    assert names() == ["Alpen Outdoor GmbH", "Brandt Logistik GmbH", "Lea Hansen"]
    assert names(q="münchen") == ["Alpen Outdoor GmbH"]  # Ort, ohne Groß/Klein
    assert names(q="peters") == ["Brandt Logistik GmbH"]  # Ansprechpartner
    assert names(role="supplier") == ["Alpen Outdoor GmbH"]
    assert names(role="prospect") == ["Lea Hansen"]
    assert names(sort="-name")[0] == "Lea Hansen"

    page = api.get("/api/parties", params={"limit": 2, "offset": 2}).json()
    assert page["total"] == 3 and len(page["items"]) == 1

    items = api.get("/api/parties", params={"q": "brandt"}).json()["items"]
    assert [i["display_name"] for i in items] == ["Brandt Logistik GmbH"]
    item = items[0]
    assert item["city"] == "Hamburg"
    assert item["primary_contact"] == "Jana Brandt"


def test_kundenliste_ohne_reine_lieferanten(api):
    """Kundenliste: Kunden, Interessenten und Partner ohne Rolle; reine Lieferanten nicht."""
    create(api)  # Kunde
    create(api, company_name="Folien Nord GmbH", is_customer=False, is_supplier=True)
    create(api, company_name="Beides GmbH", is_supplier=True)
    create(api, company_name="Ohne Rolle GmbH", is_customer=False)

    def names(**params):
        r = api.get("/api/parties", params=params)
        assert r.status_code == 200, r.text
        return [i["display_name"] for i in r.json()["items"]]

    customers = ["Beides GmbH", "Brandt Logistik GmbH", "Ohne Rolle GmbH"]
    assert names(no_pure_suppliers=True) == customers
    assert names(role="supplier") == ["Beides GmbH", "Folien Nord GmbH"]


def test_bearbeiten_und_archivieren(api):
    p = create(api)
    r = api.patch(f"/api/parties/{p['id']}", json={"company_name": "Brandt Logistik AG"})
    assert r.json()["display_name"] == "Brandt Logistik AG"

    # Wechsel zu Privatperson ohne Nachnamen ist nicht erlaubt
    r = api.patch(f"/api/parties/{p['id']}", json={"kind": "person"})
    assert r.status_code == 422

    r = api.patch(f"/api/parties/{p['id']}", json={"archived": True})
    assert r.json()["archived_at"] is not None
    assert api.get("/api/parties").json()["total"] == 0
    assert api.get("/api/parties", params={"archived": True}).json()["total"] == 1


def test_hauptansprechpartner_bleibt_eindeutig(api):
    p = create(api)
    pid = p["id"]
    r = api.post(f"/api/parties/{pid}/contacts", json={"last_name": "Neu", "is_primary": True})
    assert r.status_code == 201
    contacts = api.get(f"/api/parties/{pid}").json()["contacts"]
    assert [c["last_name"] for c in contacts if c["is_primary"]] == ["Neu"]

    # Hauptansprechpartner löschen → ein anderer übernimmt
    neu = next(c for c in contacts if c["last_name"] == "Neu")
    assert api.delete(f"/api/parties/{pid}/contacts/{neu['id']}").status_code == 204
    contacts = api.get(f"/api/parties/{pid}").json()["contacts"]
    assert sum(c["is_primary"] for c in contacts) == 1


def test_standardadresse_je_art(api):
    p = create(api)
    pid = p["id"]
    r = api.post(
        f"/api/parties/{pid}/addresses",
        json={
            "kind": "billing",
            "street": "Neue Str. 5",
            "postal_code": "20095",
            "city": "Hamburg",
            "is_default": True,
        },
    )
    assert r.status_code == 201
    billing = [
        a for a in api.get(f"/api/parties/{pid}").json()["addresses"] if a["kind"] == "billing"
    ]
    assert [a["street"] for a in billing if a["is_default"]] == ["Neue Str. 5"]

    r = api.patch(f"/api/parties/{pid}/addresses/{billing[0]['id']}", json={"postal_code": "12"})
    assert r.status_code == 422


def test_unbekannte_partei(api):
    r = api.get("/api/parties/00000000-0000-0000-0000-000000000000")
    assert r.status_code == 404
    assert r.json()["detail"] == "Kunde nicht gefunden"


def test_skonto_beim_kunden(api):
    # Satz und Frist nur gemeinsam, Frist kürzer als das Zahlungsziel
    r = api.post("/api/parties", json={**FIRMA, "skonto_percent": "2"})
    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"] == ["body", "skonto_days"]
    r = api.post(
        "/api/parties",
        json={**FIRMA, "payment_terms_days": 14, "skonto_percent": "2", "skonto_days": 14},
    )
    assert r.status_code == 422
    assert "kürzer sein als das Zahlungsziel (14 Tage)" in r.json()["detail"][0]["msg"]
    assert (
        api.post("/api/parties", json={**FIRMA, "skonto_percent": "100", "skonto_days": 5})
    ).status_code == 422

    p = create(api, payment_terms_days=30, skonto_percent="2.5", skonto_days=10)
    assert (p["skonto_percent"], p["skonto_days"]) == ("2.50", 10)
    # Zahlungsziel verkürzen, ohne die Frist anzupassen: abgelehnt
    r = api.patch(f"/api/parties/{p['id']}", json={"payment_terms_days": 7})
    assert r.status_code == 422
    r = api.patch(f"/api/parties/{p['id']}", json={"skonto_percent": None, "skonto_days": None})
    assert r.status_code == 200
    assert r.json()["skonto_percent"] is None
