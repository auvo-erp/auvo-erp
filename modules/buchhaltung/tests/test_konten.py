"""Konten: Kontenrahmen, Anpassungen, eigene Konten, Schnittstelle, Rechte, Datenbank."""

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from auvo_erp import core_api
from auvo_erp.testing import CSRF, add_user, assign_role, login, make_app
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

import auvo_erp_buchhaltung.konten.models  # noqa: F401 – Tabellen in den Metadaten
from auvo_erp_buchhaltung.konten.chart import EUR_CODES, SKR03

BASE = "/api/buchhaltung/konten/accounts"


def test_kontenrahmen_vollstaendig():
    numbers = [a.number for a in SKR03]
    assert len(numbers) == len(set(numbers)) == 123
    assert all(a.eur_code in EUR_CODES and a.label for a in SKR03)
    by_number = {a.number: a for a in SKR03}
    assert by_number["3400"].eur_code == "A_WAREN"
    assert by_number["8400"].label == "Erlöse 19 % USt"


def test_migration_entspricht_dem_modell(db_url):
    engine = create_engine(db_url)
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), core_api.Base.metadata)
    engine.dispose()
    assert [d for d in diff if "bh_accounts" in repr(d)] == [], diff


def test_tabelle_mit_rls(db_url):
    engine = create_engine(db_url)
    with engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
                "WHERE relname = 'bh_accounts'"
            )
        ).one()
    engine.dispose()
    assert tuple(row) == (True, True)


def test_liste_suche_und_filter(api):
    items = api.get(BASE).json()
    assert len(items) == 123 and items[0]["number"] == "0027"
    shirt = api.get(BASE, params={"q": "wareneingang"}).json()
    assert [a["number"] for a in shirt] == ["3200", "3300", "3400"]
    assert api.get(BASE, params={"q": "84"}).json()[0]["number"] == "8400"
    private = api.get(BASE, params={"group": "private"}).json()
    assert {a["number"] for a in private} == {"1800", "1810", "1890"}
    codes = api.get("/api/buchhaltung/konten/eur-codes").json()
    assert len(codes) == 47 and codes[0]["group_label"] == "Betriebseinnahmen"


def test_standardkonto_anpassen_und_zuruecksetzen(api):
    r = api.patch(f"{BASE}/4980", json={"label": "Druckerzubehör", "eur_code": "A_ARBEITSM"})
    assert r.status_code == 200, r.text
    acc = r.json()
    assert (acc["label"], acc["eur_code"], acc["changed"]) == ("Druckerzubehör", "A_ARBEITSM", True)
    assert acc["standard_label"] == "Sonstiger Betriebsbedarf"
    assert [a["number"] for a in api.get(BASE, params={"changed": True}).json()] == ["4980"]
    # ausblenden: nicht mehr in der Liste, mit hidden=true schon
    api.patch(f"{BASE}/4980", json={"hidden": True})
    assert "4980" not in [a["number"] for a in api.get(BASE).json()]
    assert "4980" in [a["number"] for a in api.get(BASE, params={"hidden": True}).json()]
    # zurücksetzen
    assert api.delete(f"{BASE}/4980/changes").status_code == 204
    acc = next(a for a in api.get(BASE).json() if a["number"] == "4980")
    assert (acc["label"], acc["changed"], acc["hidden"]) == (
        "Sonstiger Betriebsbedarf",
        False,
        False,
    )
    # Werte wie im Kontenrahmen gelten nicht als Anpassung
    r = api.patch(f"{BASE}/4980", json={"label": "Sonstiger Betriebsbedarf"})
    assert r.json()["changed"] is False
    assert api.delete(f"{BASE}/4980/changes").status_code == 404


def test_eigene_konten(api):
    r = api.post(BASE, json={"number": "4981", "label": "Folien", "eur_code": "A_WAREN"})
    assert r.status_code == 201, r.text
    assert r.json()["own"] is True and r.json()["group"] == "expense"
    # doppelt, Kontenrahmen, ungültig
    assert (
        api.post(BASE, json={"number": "4981", "label": "X", "eur_code": "A_WAREN"}).status_code
        == 422
    )
    assert (
        api.post(BASE, json={"number": "3400", "label": "X", "eur_code": "A_WAREN"}).status_code
        == 422
    )
    r = api.post(BASE, json={"number": "49", "label": "X", "eur_code": "XYZ"})
    assert r.status_code == 422 and {e["loc"][-1] for e in r.json()["detail"]} == {
        "number",
        "eur_code",
    }
    # ändern, nicht leeren, ausblenden statt löschen
    assert api.patch(f"{BASE}/4981", json={"label": "Folien und Plotterzubehör"}).status_code == 200
    assert api.patch(f"{BASE}/4981", json={"eur_code": None}).status_code == 422
    assert api.patch(f"{BASE}/4981", json={"hidden": True}).json()["hidden"] is True
    assert api.delete(f"{BASE}/4981/changes").status_code == 404
    assert api.patch(f"{BASE}/9999", json={"hidden": True}).status_code == 404


def test_schnittstelle(api):
    api.post(BASE, json={"number": "4981", "label": "Folien", "eur_code": "A_WAREN"})
    assert api.get("/api/pruef/search", params={"q": "folie"}).json() == ["4981"]
    assert "8400" in api.get("/api/pruef/search", params={"group": "income"}).json()
    ok = api.get("/api/pruef/check", params={"number": "4981"}).json()
    assert ok == {"error": None, "eur_code": "A_WAREN", "purchase": "3400"}
    bad = api.get("/api/pruef/check", params={"number": "1234"}).json()
    assert bad["error"] == "Konto 1234 gibt es nicht"
    # ausgeblendet: gilt weiter, wird aber nicht mehr angeboten
    api.patch(f"{BASE}/4981", json={"hidden": True})
    assert api.get("/api/pruef/check", params={"number": "4981"}).json()["error"] is None
    assert api.get("/api/pruef/search", params={"q": "folie"}).json() == []


def test_einstellungen(api):
    r = api.put("/api/modules/buchhaltung/settings", json={"values": {"purchase": "4981x"}})
    assert r.status_code == 422
    r = api.put("/api/modules/buchhaltung/settings", json={"values": {"purchase": "3200"}})
    assert r.status_code == 200, r.text
    assert api.get("/api/pruef/check", params={"number": "3200"}).json()["purchase"] == "3200"


def test_rechte(api, anon, db_url, tenant_id, module_candidates):
    assert anon.get(BASE).status_code == 401
    leser = add_user(db_url, tenant_id, "leser@example.com")
    assign_role(db_url, tenant_id, leser, "readonly")
    with TestClient(make_app(db_url, module_candidates), headers=CSRF) as c:
        login(c, "leser@example.com")
        assert c.get(BASE).status_code == 200
        assert c.patch(f"{BASE}/4980", json={"hidden": True}).status_code == 403
        assert (
            c.post(BASE, json={"number": "4981", "label": "X", "eur_code": "A_WAREN"}).status_code
            == 403
        )
    menu = [m for m in api.get("/api/menu").json() if m["module"] == "buchhaltung"]
    # seit 0.2: „EÜR“ als Hauptpunkt, „Konten“ als Unterpunkt
    assert [(m["label"], m["path"], m["parent"]) for m in menu] == [
        ("EÜR", "/buchhaltung", None),
        ("Voranmeldung", "/buchhaltung/voranmeldung", "/buchhaltung"),
        ("Anlagenverzeichnis", "/buchhaltung/anlagen", "/buchhaltung"),
        ("Fahrten", "/buchhaltung/fahrten", "/buchhaltung"),
        ("Jahresabschluss", "/buchhaltung/jahresabschluss", "/buchhaltung"),
        ("Ausfüllhilfe ELSTER", "/buchhaltung/ausfuellhilfe", "/buchhaltung"),
        ("Konten", "/buchhaltung/konten", "/buchhaltung"),
    ]
