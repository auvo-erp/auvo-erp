"""Zusammenfassende Meldung (seit 0.98): Zeiträume, Fristen, Zeilen, Abgabe, Berichtigung."""

import uuid
from datetime import date
from decimal import Decimal

from test_ustva import COMPANY_FIELDS, YEAR, ok, setup, untaxed

from auvo_erp_buchhaltung.ustva import ec
from auvo_erp_buchhaltung.ustva.periods import Period

URL = "/api/buchhaltung/ustva/ec"


def item(day: date, net, kind="L", vat_id="ATU12345678") -> ec.Item:
    return ec.Item(day, vat_id, kind, Decimal(net), uuid.uuid4(), "R-1", "Wiener Beispiel")


def numbers(data: ec.EcData) -> list[int]:
    return [p.number for p in data.periods]


def test_vierteljahr_und_monat():
    assert numbers(ec.EcData(2027, False, [item(date(2027, 2, 1), 50_000)])) == [41, 42, 43, 44]
    # Leistungen zählen nicht zur Grenze
    big = [item(date(2027, 2, 1), 90_000, "S")]
    assert numbers(ec.EcData(2027, False, big)) == [41, 42, 43, 44]
    # über der Grenze: dieses Vierteljahr und die vier danach
    over = [item(date(2026, 5, 1), "50000.01")]
    assert numbers(ec.EcData(2026, False, over)) == [41, *range(4, 13)]
    assert numbers(ec.EcData(2027, False, over)) == [*range(1, 7), 43, 44]


def test_monat_leistungen_und_frist():
    data = ec.EcData(
        2027,
        False,
        [
            item(date(2027, 1, 10), 1000),
            item(date(2027, 1, 12), "200.50", "S"),
            item(date(2027, 2, 10), 60_000),
        ],
    )
    january, february, march = (Period(2027, n) for n in (1, 2, 3))
    assert ec.snapshot(ec.rows(data, january)) == {"ATU12345678 L": "1000"}
    assert ec.snapshot(ec.rows(data, march)) == {"ATU12345678 S": "201"}
    # Grenze im Februar überschritten: Januar mit dem Februar, bis 25. März
    assert data.due(january) == data.due(february) == date(2027, 3, 25)
    assert data.due(march) == date(2027, 4, 26)  # der 25. ist ein Sonntag
    april = Period(2027, 4)
    data.items.append(item(date(2027, 4, 1), 10))
    assert data.due(april) == date(2027, 5, 25)


def test_zeilen():
    q = Period(2027, 41)
    day = date(2027, 1, 5)
    data = ec.EcData(2027, False, [item(day, "100.40"), item(day, "-100.40"), item(day, 5, "S")])
    assert ec.snapshot(ec.rows(data, q)) == {"ATU12345678 S": "5"}
    data.items.append(item(day, 10, vat_id=""))
    assert ec.checks(ec.rows(data, q))[0].items == ("Wiener Beispiel: keine",)


def test_abgabe_und_berichtigung(api, company):
    current = ok(api.get("/api/company"))
    fields = {k: v for k, v in current.items() if k in COMPANY_FIELDS}
    ok(api.put("/api/company", json=fields | {"vat_id": "DE123456789"}))
    setup(api)
    assert ok(api.get(f"{URL}/years/{YEAR}")) == []
    inv = untaxed(api, "eu", date(YEAR, 2, 10), "AT")
    assert inv["tax_case"] == "eu"
    first = ok(api.get(f"{URL}/years/{YEAR}"))[0]
    assert (first["number"], first["state"], first["total"]) == (41, "overdue", 150)
    detail = ok(api.get(f"{URL}/periods/{YEAR}/41"))
    assert [(r["vat_id"], r["kind"], r["amount"]) for r in detail["rows"]] == [
        ("ATU12345678", "L", 100),
        ("ATU12345678", "S", 50),
    ]
    assert detail["rows"][0]["items"][0]["ref"] == inv["number"]
    assert detail["rows"][0]["party_name"]
    # andere USt-IdNr. beim Kunden ändert die Rechnung nicht mehr
    api.patch(f"/api/parties/{inv['party_id']}", json={"vat_id": "ATU87654321"})
    assert ok(api.get(f"{URL}/periods/{YEAR}/41"))["rows"][0]["vat_id"] == "ATU12345678"

    body = {"year": YEAR, "period": 41, "filed_on": str(date(YEAR, 4, 20)), "note": " "}
    later = str(date(YEAR, 7, 1))
    early = body | {"filed_on": str(date(YEAR, 3, 31))}
    assert api.post(f"{URL}/filings", json=early).status_code == 422
    assert (
        api.post(f"{URL}/filings", json=body | {"period": 42, "filed_on": later}).status_code == 409
    )
    assert api.post(f"{URL}/filings", json=body | {"period": 1}).status_code == 404
    assert not ok(api.post(f"{URL}/filings", json=body), 201)["corrected"]
    assert api.post(f"{URL}/filings", json=body).status_code == 409
    assert ok(api.get(f"{URL}/periods/{YEAR}/41"))["period"]["state"] == "filed"
    # neue Rechnung: Leistung im März, Ware ohne Rechnung erst Ende April
    untaxed(api, "eu", date(YEAR, 3, 1), "AT")
    detail = ok(api.get(f"{URL}/periods/{YEAR}/41"))
    assert detail["period"]["state"] == "changed" and len(detail["deviations"]) == 1
    due = ok(api.get("/api/buchhaltung/ustva/due"))["ec"]
    assert [(d["year"], d["number"], d["state"]) for d in due] == [
        (YEAR, 41, "changed"),
        (YEAR, 42, "overdue"),
    ]
    assert ok(api.post(f"{URL}/filings", json=body), 201)["corrected"]


def test_kleinunternehmer_meldet_nicht(api, company):
    setup(api)
    data = ec.EcData(YEAR, True)
    assert all(s.state == "none" for s in ec.states(data, date.today()))
