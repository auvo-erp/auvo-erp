"""Kontierung der Positionen (0.5): Vorbelegung aus Artikel, gelernter Bezeichnung, Lieferant und
Standardkonto, Pflicht beim Buchen, danach änderbar mit Audit-Log, Filter „nicht kontiert“.

Braucht die Module Konten und Artikel; ohne sie werden die Tests übersprungen."""

import psycopg
import pytest
from sqlalchemy import exc

pytest.importorskip("auvo_erp_buchhaltung")
pytest.importorskip("auvo_erp_artikel")

from auvo_erp_artikel import ArtikelModul  # noqa: E402
from auvo_erp_buchhaltung import BuchhaltungModul  # noqa: E402
from conftest import PruefModul  # noqa: E402
from test_artikelzuordnung import book, draft, item, line  # noqa: E402
from test_eingangsrechnungen import BASE, PDF, sql, supplier, upload  # noqa: E402

from auvo_erp_eingangsrechnungen import EingangsrechnungenModul  # noqa: E402


@pytest.fixture
def module_candidates():
    return [
        ("artikel", lambda: ArtikelModul),
        ("buchhaltung", lambda: BuchhaltungModul),
        ("eingangsrechnungen", lambda: EingangsrechnungenModul),
        ("pruef", lambda: PruefModul),
    ]


def accounts(inv: dict) -> list[tuple]:
    return [(ln["account"], ln["account_source"]) for ln in inv["lines"]]


def test_vorbelegung_und_lernen(api):
    p = supplier(api)
    folie = item(api, "Flexfolie", purchase_account="3200")
    inv = draft(
        api, p, [line("Flexfolie weiß", item_id=folie["id"]), line("Porto 01.12.2026", "6.90")]
    )
    assert inv["accounts_enabled"] is True
    assert accounts(inv) == [("3200", "item"), ("3400", "default")]
    assert inv["lines"][1]["account_label"] == "Wareneingang 19 % Vorsteuer"

    # von Hand: Porto auf 4910; bleibt beim Speichern, lernt beim Buchen
    lines = inv["lines"]
    lines[1] = lines[1] | {"account": "4910", "account_source": None}
    booked = book(api, inv, lines)
    assert accounts(booked) == [("3200", "item"), ("4910", "manual")]

    # nächster Beleg: Bezeichnung gelernt, Unbekanntes vom Lieferanten (häufigstes Konto)
    nxt = draft(api, p, [line("Porto 03.12.2026", "60.00"), line("Neu")])
    assert accounts(nxt) == [("4910", "learned"), ("4910", "supplier")]
    # anderer Lieferant: Standard
    other = supplier(api, company_name="Andere GmbH")
    assert accounts(draft(api, other, [line("Porto")])) == [("3400", "default")]

    # vorbelegte Konten folgen dem Artikel, wenn er später gewählt wird
    r = api.patch(
        f"{BASE}/{nxt['id']}",
        json={"lines": [nxt["lines"][0], nxt["lines"][1] | {"item_id": folie["id"]}]},
    )
    assert accounts(r.json()) == [("4910", "learned"), ("3200", "item")]


def test_pflicht_und_pruefung(api):
    p = supplier(api)
    inv = draft(api, p, [line("Shirt")])
    r = api.patch(f"{BASE}/{inv['id']}", json={"lines": [line("Shirt", account="1234")]})
    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"] == ["body", "lines", 0, "account"]
    assert r.json()["detail"][0]["msg"] == "Konto 1234 gibt es nicht"
    # vorbelegt: nur die Belegdatei fehlt noch
    assert inv["errors"] == ["Belegdatei fehlt (ohne Beleg keine Buchung)"]


def test_pflicht_beim_buchen(api, db_url):
    p = supplier(api)
    inv = draft(api, p, [line("Shirt"), line("Porto")])
    # Konto an der API vorbei entfernen (z. B. Beleg aus der Zeit vor dem Modul Buchhaltung)
    sql(db_url, "UPDATE ei_lines SET account = NULL, account_source = NULL WHERE position = 2")
    assert upload(api, inv, PDF + b"x").status_code == 201
    got = api.get(f"{BASE}/{inv['id']}").json()
    assert "Konto fehlt in Position 2" in got["errors"]
    # Speichern belegt wieder vor
    r = api.patch(f"{BASE}/{inv['id']}", json={"lines": got["lines"]})
    assert accounts(r.json())[1] == ("3400", "default")
    assert api.post(f"{BASE}/{inv['id']}/book").status_code == 200


def test_nach_dem_buchen_aenderbar(api, db_url):
    p = supplier(api)
    inv = book(api, draft(api, p, [line("Shirt"), line("Porto")]))
    url = f"{BASE}/{inv['id']}/accounts"
    r = api.put(url, json={"lines": [{"position": 2, "account": "4910"}]})
    assert r.status_code == 200, r.text
    assert accounts(r.json()) == [("3400", "default"), ("4910", "manual")]
    # Prüfung
    r = api.put(url, json={"lines": [{"position": 1, "account": "1234"}]})
    assert r.status_code == 422 and r.json()["detail"][0]["loc"] == ["body", "lines", 0, "account"]
    assert api.put(url, json={"lines": [{"position": 9, "account": "4910"}]}).status_code == 422
    assert api.put(url, json={"lines": [{"position": 1, "account": ""}]}).status_code == 422
    # Audit-Log am Beleg
    log = api.get("/api/audit", params={"entity_type": "eingangsrechnungen.invoice"}).json()
    entries = log["items"] if isinstance(log, dict) else log
    assert any("Position 2: 3400 → 4910" in e["summary"] for e in entries)
    # gelernt: nächster Beleg nimmt 4910 für Porto
    assert accounts(draft(api, p, [line("Porto")])) == [("4910", "learned")]

    # an der API vorbei: Konto ja, Betrag weiterhin nicht
    sql(db_url, "UPDATE ei_lines SET account = '4980' WHERE position = 1")
    with pytest.raises(exc.DBAPIError) as caught:
        sql(db_url, "UPDATE ei_lines SET amount = 1, account = '4980' WHERE position = 1")
    assert isinstance(caught.value.orig, psycopg.errors.RaiseException)

    # Entwürfe und stornierte Belege nicht über diese Route
    d = draft(api, p, [line("X")])
    r = api.put(f"{BASE}/{d['id']}/accounts", json={"lines": [{"position": 1, "account": "4910"}]})
    assert r.status_code == 409
    api.post(f"{BASE}/{inv['id']}/cancel", json={"reason": "Doppelt erfasst"})
    assert api.put(url, json={"lines": [{"position": 1, "account": "4910"}]}).status_code == 409


def test_filter_nicht_kontiert_und_suche(api, db_url):
    p = supplier(api)
    inv = book(api, draft(api, p, [line("Shirt")]))
    book(api, draft(api, p, [line("Hose")]))
    assert api.get(BASE, params={"status": "unassigned"}).json()["total"] == 0
    sql(db_url, f"UPDATE ei_lines SET account = NULL WHERE invoice_id = '{inv['id']}'")
    got = api.get(BASE, params={"status": "unassigned"}).json()
    assert [i["id"] for i in got["items"]] == [inv["id"]]
    hits = api.get("/api/eingangsrechnungen/accounts", params={"q": "porto"}).json()
    assert hits == [{"number": "4910", "label": "Porto", "group": "expense"}]


def test_ohne_modul_konten(api):
    """Konten abgeschaltet: keine Vorbelegung, keine Pflicht, Konten werden abgelehnt."""
    assert api.post("/api/modules/buchhaltung/deactivate", json={}).status_code == 200
    p = supplier(api)
    inv = draft(api, p, [line("Shirt")])
    assert inv["accounts_enabled"] is False and accounts(inv) == [(None, None)]
    r = api.patch(f"{BASE}/{inv['id']}", json={"lines": [line("Shirt", account="3400")]})
    assert (
        r.status_code == 422 and r.json()["detail"][0]["msg"] == "Modul Buchhaltung ist nicht aktiv"
    )
    assert book(api, inv)["status"] == "open"
    assert api.get("/api/eingangsrechnungen/accounts").json() == []


def test_zahlungen_anteilig_nach_konten_fuer_die_euer(api):
    """0.6: cash_payments verteilt Zahlungen auf Konto und Steuersatz der Positionen."""
    from test_eingangsrechnungen import TODAY, pay

    p = supplier(api)
    # 10 × 4,00 € (19 %) auf 3400 und 10 × 3,00 € (7 %) auf 4910: 40 + 7,60 + 30 + 2,10 = 79,70 €
    inv = book(
        api,
        draft(api, p, [line("Shirt"), line("Porto", "3.00", tax_rate=7, account="4910")]),
    )
    assert inv["total_gross"] == "79.70"
    assert pay(api, inv, "79.70").status_code in (200, 201)
    # halbe Zahlung einer zweiten Rechnung, dazu ein Skonto (bewegt kein Geld)
    half = book(api, draft(api, p, [line("Shirt")]))
    assert pay(api, half, "20.00").status_code in (200, 201)
    assert pay(api, half, "1.00", method="skonto").status_code in (200, 201)

    r = api.get("/api/pruef/cash", params={"date_from": str(TODAY), "date_to": str(TODAY)})
    assert r.status_code == 200, r.text
    # gleicher Tag: Reihenfolge nach ID ist zufällig, deshalb nach Betrag (79,70 vor 20,00)
    full, part = sorted(r.json(), key=lambda c: -float(c["amount"]))
    assert full["amount"] == "79.70"
    assert full["parts"] == [["3400", "19.00", "40.00", "7.60"], ["4910", "7.00", "30.00", "2.10"]]
    assert part["parts"] == [["3400", "19.00", "16.81", "3.19"]]


def test_einfuhrumsatzsteuer_ist_in_der_euer_vorsteuer(api):
    """0.97: Die Position ist selbst die Steuer, das Netto bleibt null."""
    from test_eingangsrechnungen import TODAY, pay

    lines = [
        line("Verzollung", "3.00", tax_rate=0, account="3400", tax_case="none"),
        line("EUSt", "5.70", tax_rate=0, account="3400", tax_case="import"),
        line("Lizenz", "10.00", tax_rate=0, account="4910", tax_case="eu_service"),
    ]
    inv = book(api, draft(api, supplier(api), lines))
    assert inv["total_gross"] == "187.00"
    assert pay(api, inv, "187.00").status_code in (200, 201)
    r = api.get("/api/pruef/cash", params={"date_from": str(TODAY), "date_to": str(TODAY)})
    [cash] = r.json()
    assert sorted(cash["parts"]) == [
        ["3400", "0.00", "30.00", "57.00"],
        ["4910", "0.00", "100.00", "0.00"],
    ]


def test_kleinbeleg_bekommt_konto_der_kategorie(api):
    from test_kleinbelege import ROOT, saved

    data = api.get(f"{ROOT}/receipts/options").json()
    by_key = {c["key"]: c for c in data["categories"]}
    assert by_key["porto"]["account"] == "4910" and by_key["material"]["account"]
    assert all(c["account"] for c in data["categories"])
    inv = saved(api, category="porto", supplier="Post")
    assert accounts(inv) == [("4910", "manual")] and inv["errors"] == []

    # beim Prüfen geändertes Konto bestimmt den nächsten Vorschlag
    line = {k: inv["lines"][0][k] for k in ("name", "unit_price", "tax_rate")}
    r = api.patch(f"{BASE}/{inv['id']}", json={"lines": [line | {"account": "4930"}]})
    assert r.status_code == 200, r.text
    [hint] = api.get(f"{ROOT}/receipts/options").json()["suppliers"]
    assert hint == {"name": "Post", "category": "buero"}
