"""Jahresabschluss-Check: offene Punkte, Rechner für Telefon und Räume, Kleinunternehmer-Grenze."""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
from auvo_erp.testing import CSRF, add_user, assign_role, login, make_app
from fastapi.testclient import TestClient
from pydantic import ValidationError
from test_eur import ER, EUR, SETTINGS, TODAY, YEAR, line, purchase, report, sale, values

from auvo_erp_buchhaltung.jahr import rechner, service

JAHR = "/api/buchhaltung/jahr"
COSTS = [{"name": "Miete", "amount": "9000.00"}, {"name": "Strom", "amount": "1000.00"}]


def ok(r, code=200):
    assert r.status_code == code, r.text
    return r.json()


def overview(api, year=YEAR) -> dict:
    return ok(api.get(f"{JAHR}/{year}"))


def item(data: dict, id: str) -> dict | None:
    return next((i for s in data["sections"] for i in s["items"] if i["id"] == id), None)


# ---------- Rechnen ----------


def test_abgabefrist():
    assert service.deadline(2024) is None
    assert service.deadline(2025) == date(2026, 7, 31)  # Freitag
    assert service.deadline(2026) == date(2027, 8, 2)  # Samstag → Montag
    assert service.deadline(2032) == date(2033, 8, 1)  # Sonntag → Montag


def test_telefon_anteil():
    data = rechner.PhoneIn(
        contracts=[
            {"name": "Handy", "monthly": "29.99", "percent": 50},
            {"name": "Internet", "monthly": "40", "months": 6, "percent": 33},
        ]
    )
    [v] = rechner.phone(data)
    assert (v.code, v.amount) == ("A_TELEKOM", Decimal("259.14"))  # 179,94 + 79,20
    assert "Handy: 12 × 29,99 € × 50 %" in v.note


def rooms(**values) -> dict[str, Decimal]:
    return {v.code: v.amount for v in rechner.rooms(rechner.RoomsIn(**values))}


def test_raeume():
    base = {"costs": COSTS, "total_area": "100"}
    assert rooms(**base, workshop_area="20", office="yearly") == {
        "A_RAUM": Decimal("2000.00"),
        "A_ARBZI": Decimal("1260.00"),
    }
    assert rooms(
        **base, workshop_area="20", workshop_months=6, office="costs", office_area="12.5"
    ) == {
        "A_RAUM": Decimal("1000.00"),
        "A_ARBZI": Decimal("1250.00"),
    }
    assert rooms(office="yearly", office_months=5) == {"A_ARBZI": Decimal("525.00")}
    assert rooms(office="daily", office_days=100) == {"A_HOMEOFFICE": Decimal("600.00")}
    assert rooms(office="daily", office_days=250) == {"A_HOMEOFFICE": Decimal("1260.00")}


@pytest.mark.parametrize(
    "values",
    [
        {},
        {"workshop_area": "20", "total_area": "100"},  # ohne Kosten
        {"workshop_area": "20", "costs": COSTS},  # ohne Gesamtfläche
        {"office": "costs", "costs": COSTS, "total_area": "100"},
        {"office": "daily"},
        {
            "costs": COSTS,
            "total_area": "100",
            "workshop_area": "60",
            "office": "costs",
            "office_area": "50",
        },
    ],
)
def test_raeume_unvollstaendig(values):
    with pytest.raises(ValidationError):
        rechner.RoomsIn(**values)


# ---------- Übersicht ----------


def test_belege_und_bank(api, company, fake_bank):
    data = overview(api)
    assert item(data, "eingang_entwuerfe")["state"] == "ok"
    assert item(data, "auszuege")["state"] == "ok"
    before = data["open"]
    fake_bank.unsettled = 3
    fake_bank.coverage = [
        # Ende des Vorjahres: liegt an jedem Tag des Jahres zurück, auch am 1. Januar
        SimpleNamespace(name="Hausbank", covered_until=date(YEAR - 1, 12, 31), months=frozenset()),
        SimpleNamespace(name="Karte", covered_until=None, months=frozenset()),
    ]
    ok(api.post(ER, json={"lines": [line("Folie", "10", "3400")]}), 201)
    purchase(api, [line("Folie", "10", "3400")], pay=False)
    data = overview(api)
    assert item(data, "bank")["title"] == "3 Bankbuchungen sind offen oder ohne Konto"
    assert item(data, "eingang_entwuerfe")["title"].startswith("1 Eingangsrechnung")
    assert item(data, "auszuege")["details"] == [
        f"Hausbank: bis 31.12.{YEAR - 1}",
        "Karte: noch kein Auszug eingelesen",
    ]
    assert item(data, "unbezahlt")["state"] == "hint"
    assert item(data, "unbezahlt")["details"][0].startswith("Lieferanten: 1 aus")
    assert item(data, "C4") is None  # steht schon bei der Bank
    assert data["open"] >= before + 2


def test_vergangenes_jahr_ohne_auszug_ist_offen(api, company, fake_bank):
    fake_bank.coverage = [
        SimpleNamespace(
            name="Hausbank", covered_until=date(YEAR - 1, 11, 30), months=frozenset({1, 2, 11})
        )
    ]
    data = overview(api, YEAR - 1)
    assert data["ended"] is True
    assert item(data, "auszuege")["state"] == "open"
    assert item(data, "monate")["details"][0] == (
        "Hausbank: Mär, Apr, Mai, Jun, Jul, Aug, Sep, Okt"
    )


def test_zahlungen_um_den_jahreswechsel(api, company, fake_bank):
    fake_bank.bookings = [("-500.00", "4210", None)]
    fake_bank.day = date(YEAR, 12, 28)
    assert "gehört es zu" in item(overview(api), "zehn_tage")["details"][0]
    assert item(overview(api), "zehn_tage")["state"] == "hint"
    # im Folgejahr taucht dieselbe Zahlung auch auf, im Jahr davor nicht
    assert f"zu {YEAR + 1}?" in item(overview(api, YEAR + 1), "zehn_tage")["details"][0]
    assert item(overview(api, YEAR - 1), "zehn_tage")["state"] == "ok"
    data = ok(api.put(f"{JAHR}/{YEAR}/punkte/zehn_tage", json={"done": True}))
    assert item(data, "zehn_tage")["state"] == "ok"
    fake_bank.day = date(YEAR, 12, 21)
    assert item(overview(api, YEAR + 1), "zehn_tage")["state"] == "ok"


def test_abhaken(api, company):
    assert item(overview(api), "fahrten")["state"] == "open"
    data = ok(api.put(f"{JAHR}/{YEAR}/punkte/fahrten", json={"done": True}))
    assert (item(data, "fahrten")["state"], item(data, "fahrten")["done"]) == ("ok", True)
    assert item(overview(api, YEAR - 1), "fahrten")["done"] is False
    data = ok(api.put(f"{JAHR}/{YEAR}/punkte/fahrten", json={"done": False}))
    assert item(data, "fahrten")["state"] == "open"
    assert api.put(f"{JAHR}/{YEAR}/punkte/quatsch", json={"done": True}).status_code == 422


def test_rechner_schreiben_jahreswerte(api, company):
    phone = {"contracts": [{"name": "Handy", "monthly": "30", "months": 12, "percent": 50}]}
    data = ok(api.put(f"{JAHR}/{YEAR}/telefon", json=phone))
    assert item(data, "telefon")["done"] is True and data["phone"]["contracts"][0]["percent"] == 50
    phone["contracts"][0]["percent"] = 60  # ersetzt, nicht addiert
    ok(api.put(f"{JAHR}/{YEAR}/telefon", json=phone))
    body = {"costs": COSTS, "total_area": "100", "workshop_area": "20", "office": "yearly"}
    data = ok(api.put(f"{JAHR}/{YEAR}/raeume", json=body))
    assert data["rooms"]["office"] == "yearly"
    found = values(report(api))
    assert (found[40], found[44], found[66]) == ("2000.00", "216.00", "1260.00/0.00")
    # Wechsel zur Tagespauschale nimmt die Jahrespauschale heraus
    ok(api.put(f"{JAHR}/{YEAR}/raeume", json={"office": "daily", "office_days": 10}))
    found = values(report(api))
    assert found[67] == "60.00" and 40 not in found and 66 not in found
    data = ok(api.delete(f"{JAHR}/{YEAR}/raeume"))
    assert data["rooms"] is None and item(data, "raeume")["state"] == "open"
    ok(api.delete(f"{JAHR}/{YEAR}/telefon"))
    assert ok(api.get(f"{EUR}/manual", params={"year": YEAR})) == []


def test_von_hand_eingetragenes_bleibt(api, company):
    own = {"year": YEAR, "code": "A_TELEKOM", "amount": "10.00"}
    ok(api.post(f"{EUR}/manual", json=own), 201)
    phone = {"contracts": [{"name": "Handy", "monthly": "30", "percent": 50}]}
    ok(api.put(f"{JAHR}/{YEAR}/telefon", json=phone))
    ok(api.delete(f"{JAHR}/{YEAR}/telefon"))
    assert values(report(api))[44] == "10.00"


# ---------- Kleinunternehmer ----------


def small_business(api, years: str) -> None:
    ok(api.put("/api/company", json=ok(api.get("/api/company")) | {"small_business": True}))
    ok(api.put(SETTINGS, json={"values": {"small_business_years": years}}))


def test_kleinunternehmer_grenze(api, company):
    small_business(api, str(YEAR))
    sale(api, gross="25000.00")
    ku = item(overview(api), "ku")
    assert "25.000,00 €" in ku["details"][0]
    assert any(f"fehlt {YEAR + 1}" in d for d in ku["details"])
    small_business(api, f"{YEAR}, {YEAR + 1}")
    ku = item(overview(api), "ku")
    assert ku["title"] == f"Kleinunternehmer {YEAR + 1}"
    sale(api, gross="0.01")  # ein Cent darüber
    ku = item(overview(api), "ku")
    assert (ku["state"], ku["title"]) == ("open", f"Ab 1.1.{YEAR + 1} mit Umsatzsteuer")


def test_rechte(api, company, db_url, tenant_id, module_candidates):
    user = add_user(db_url, tenant_id, "leser@example.com")
    with TestClient(make_app(db_url, module_candidates), headers=CSRF) as c:
        login(c, "leser@example.com")
        assert c.get(f"{JAHR}/{YEAR}").status_code == 403
        assign_role(db_url, tenant_id, user, "readonly")
        assert c.get(f"{JAHR}/{YEAR}").status_code == 200
        assert c.put(f"{JAHR}/{YEAR}/punkte/fahrten", json={"done": True}).status_code == 403
        assert c.put(f"{JAHR}/{YEAR}/telefon", json={}).status_code == 403
        assert c.delete(f"{JAHR}/{YEAR}/raeume").status_code == 403
    assert TODAY.year == YEAR
