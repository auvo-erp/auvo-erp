"""Buchhaltung 0.67: Fahrtenliste mit Kilometerpauschale. Alle Daten erfunden."""

from datetime import date, timedelta

import pytest
from conftest import COMPANY
from test_eur import EUR, TODAY, YEAR, check, line, purchase, report, values

URL = "/api/buchhaltung/fahrten"
PARTY = {"kind": "company", "company_name": "Muster Werbung GmbH", "is_customer": True}


def trip(api, status: int = 201, confirm: bool = False, **data) -> dict:
    body = {
        "day": str(TODAY),
        "destination": "Beispielstadt",
        "purpose": "Auslieferung",
        "distance": "12.3",
    } | data
    r = api.post(URL, json=body, params={"confirm_closed": confirm})
    assert r.status_code == status, r.text
    return r.json()


def listed(api, year: int = YEAR) -> dict:
    r = api.get(URL, params={"year": year})
    assert r.status_code == 200, r.text
    return r.json()


def test_kilometer_und_betrag(api):
    t = trip(api)
    assert (t["km"], t["amount"], t["round_trip"]) == ("24.6", "7.38", True)
    one = trip(api, distance="0.1", round_trip=False)
    assert (one["km"], one["amount"]) == ("0.1", "0.03")
    data = listed(api)
    assert (data["km"], data["amount"], data["rate"], data["closed"]) == (
        "24.7",
        "7.41",
        "0.30",
        False,
    )
    assert len(data["trips"]) == 2

    r = api.put(f"{URL}/{t['id']}", json={k: t[k] for k in ("day", "destination", "purpose")}
                | {"distance": "50", "round_trip": False})  # fmt: skip
    assert r.status_code == 200 and r.json()["amount"] == "15.00"
    assert api.delete(f"{URL}/{one['id']}").status_code == 204
    assert listed(api)["amount"] == "15.00"
    assert api.delete(f"{URL}/{one['id']}").status_code == 404


@pytest.mark.parametrize(
    "bad",
    [
        {"day": str(TODAY + timedelta(days=3))},
        {"destination": "  "},
        {"purpose": ""},
        {"distance": "0"},
        {"distance": "1.25"},
        {"party_id": "11111111-1111-1111-1111-111111111111"},
    ],
)
def test_ungueltige_angaben(api, bad):
    detail = trip(api, 422, **bad)["detail"]
    assert detail[0]["loc"][1] == next(iter(bad))
    assert listed(api)["trips"] == []


def test_ziele_mit_letzten_angaben(api):
    p = api.post("/api/parties", json=PARTY).json()
    old = str(TODAY - timedelta(days=1))
    trip(api, destination="Großhandel", day=old, distance="5", purpose="alt")
    trip(api, destination="großhandel", purpose="Ware holen", party_id=p["id"])
    trip(api, destination="Post")
    first, second = api.get(f"{URL}/ziele").json()
    assert (first["count"], first["purpose"], first["distance"]) == (2, "Ware holen", "12.3")
    assert first["party_name"] == "Muster Werbung GmbH" and second["destination"] == "Post"
    [row] = [t for t in listed(api)["trips"] if t["party_id"]]
    assert row["party_name"] == "Muster Werbung GmbH"


def test_eur_zeile_72(api):
    trip(api, distance="100")
    trip(api, day=str(date(YEAR - 1, 12, 31)), distance="1")
    rep = report(api)
    assert values(rep)[72] == "60.00" and rep["profit"] == "-60.00"
    assert check(rep, "C1")["ok"] and check(rep, "C14")["ok"]
    [flow] = api.get(f"{EUR}/flows", params={"year": YEAR, "line": 72}).json()
    assert (flow["source_label"], flow["date"]) == ("Fahrtenliste", str(TODAY))
    assert flow["text"] == "Auslieferung, 200.0 km".replace(".", ",")
    # auch im Zwischenstand und in der Ausfüllhilfe
    part = report(api, date_from=str(TODAY), date_to=str(TODAY))
    assert values(part)[72] == "60.00"
    help_ = api.get(f"{EUR}/ausfuellhilfe", params={"year": YEAR}).json()
    lines = [ln for s in help_["sections"] for ln in s["lines"] if ln["number"] == 72]
    assert [ln["value"] for ln in lines] == ["60,00"]
    assert YEAR - 1 in api.get(f"{EUR}/years").json()["years"]


def test_hinweis_bei_autokosten(api):
    purchase(api, [line("Tanken", "50.00", "4530")])
    assert check(report(api), "C14")["ok"]
    trip(api)
    c = check(report(api), "C14")
    assert not c["ok"] and c["level"] == "warning" and "abgegolten" in c["items"][0]


def test_abgeschlossenes_jahr_nur_mit_bestaetigung(api):
    assert api.put("/api/company", json=COMPANY).status_code == 200
    t = trip(api)
    r = api.post(f"{EUR}/closings", json={"year": YEAR, "confirm_preliminary": True})
    assert r.status_code == 201, r.text
    assert listed(api)["closed"] is True
    assert "abgeschlossen" in trip(api, 409)["detail"]
    assert api.delete(f"{URL}/{t['id']}").status_code == 409
    # auch das Verschieben aus dem abgeschlossenen Jahr
    body = {k: t[k] for k in ("destination", "purpose", "distance", "round_trip")}
    r = api.put(f"{URL}/{t['id']}", json=body | {"day": str(date(YEAR - 1, 6, 1))})
    assert r.status_code == 409
    trip(api, confirm=True)
    assert any("Zeile 72" in d for d in report(api)["deviations"])


def test_csv_und_pdf(api):
    assert api.put("/api/company", json=COMPANY).status_code == 200
    trip(api, destination="=1+1")
    r = api.get(f"{URL}/liste.csv", params={"year": YEAR})
    rows = r.content.decode("utf-8-sig").splitlines()
    assert "'=1+1" in rows[1] and rows[1].endswith("12,3;ja;24,6;7,38")
    r = api.get(f"{URL}/liste.pdf", params={"year": YEAR})
    assert r.status_code == 200, r.text
    assert r.content.startswith(b"%PDF-")
