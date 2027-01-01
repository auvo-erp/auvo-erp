"""Belege ohne Umsatzsteuer (seit 0.96): Rechenregeln, Pflichttext, Pflichtangaben und das
Kennzeichen § 13b beim Geschäftspartner."""

from dataclasses import dataclass, replace
from decimal import Decimal as D
from types import SimpleNamespace

import pytest
from conftest import CSRF, login, make_app
from fastapi.testclient import TestClient

from auvo_erp import core_api
from auvo_erp.documents.lines import LineInput, compute_totals, line_values, net_price

OWN = "DE123456789"


@dataclass
class Address:
    country: str = "AT"


@dataclass
class Party:
    kind: str = "company"
    vat_id: str | None = "ATU12345678"
    country: str = "AT"

    def address(self, kind: str = "billing") -> Address:
        return Address(self.country)


def item(qty, price, rate="19", service=False, kind="item", discount="0") -> LineInput:
    return LineInput(kind, D(qty), D(price), D(discount), D(rate), is_service=service)


def test_nettopreis():
    assert net_price(D("119.00"), D(19)) == D("100.00")
    assert net_price(D("23.79"), D(19)) == D("19.99")
    assert net_price(D("0.1190"), D(19)) == D("0.1000")
    assert net_price(D("50"), D(0)) == D("50")


def test_kunde_zahlt_den_nettopreis():
    lines = [item("2", "119.00"), item("1", "10.70", rate="7"), item("1", "59.50", service=True)]
    t = compute_totals(lines, D("10"), small_business=False, tax_case="eu")
    assert t.lines_gross == D("260.00")
    assert t.total_gross == t.total_net == D("234.00") and t.total_vat == 0
    groups = {g.is_service: (g.rate, g.gross, g.vat) for g in t.vat_groups}
    assert groups == {False: (0, D("189.00"), 0), True: (0, D("45.00"), 0)}
    # § 13b und steuerfrei: keine Trennung nach Ware und Leistung
    t = compute_totals(lines, small_business=False, tax_case="reverse")
    assert [(g.is_service, g.gross) for g in t.vat_groups] == [(False, D("260.00"))]


def test_kleinunternehmer_ohne_steuerfall():
    lines = [item("1", "119.00")]
    t = compute_totals(lines, small_business=True, tax_case="eu")
    assert t.total_gross == D("119.00")
    assert t == compute_totals(lines, small_business=True)


def test_zeilen_fuer_vorlagen_netto():
    line = SimpleNamespace(
        **vars(item("2", "119.00")), name="Shirt", description=None, unit="C62", item_number=None
    )
    values, rows = line_values([line], D(0), small_business=False, tax_case="reverse")
    shown = f"{values} {rows}"
    assert "119" not in shown and "238" not in shown and "200,00" in shown
    assert rows["vats"] == []


def test_hinweis():
    goods, service, text = item("1", "1"), item("1", "1", service=True), LineInput("text")

    def note(case, lines, reason=None):
        return core_api.tax_case_note(case, lines, reason, "ATU12345678", OWN)

    assert note(None, [goods]) == ""
    eu = note("eu", [goods, text])
    assert "innergemeinschaftliche Lieferung" in eu and "Leistungsempfänger" not in eu
    assert "ATU12345678" in eu and OWN in eu
    both = note("eu", [goods, service]).splitlines()
    assert both[0].startswith("Waren: ") and both[1].startswith("Leistungen: ")
    assert "Steuerschuldnerschaft des Leistungsempfängers" in both[1]
    assert note("reverse", [goods, service]).count("§ 13b UStG") == 1
    assert note("exempt", [goods], "Steuerfrei nach § 4 Nr. 21 UStG").startswith("Steuerfrei nach")
    assert OWN not in note("export", [goods])


@pytest.mark.parametrize(
    ("case", "changes", "own", "expected"),
    [
        ("eu", {}, OWN, None),
        ("eu", {}, None, "Eigene USt-IdNr. fehlt"),
        ("eu", {"vat_id": None}, OWN, "USt-IdNr. des Kunden fehlt"),
        ("eu", {"vat_id": "DE123456789"}, OWN, "gehört nicht zu einem anderen EU-Land"),
        ("eu", {"country": "DE"}, OWN, "liegt in Deutschland"),
        ("export", {"country": "CH", "vat_id": None}, None, None),
        ("export", {}, OWN, "nicht außerhalb der EU"),
        ("reverse", {"country": "DE", "vat_id": None}, None, None),
        ("reverse", {"kind": "person"}, OWN, "nur für Unternehmen"),
        ("exempt", {}, OWN, "Grund der Steuerbefreiung fehlt"),
    ],
)
def test_pflichtangaben(case, changes, own, expected):
    errors = core_api.tax_case_errors(
        case, [item("1", "1")], None, replace(Party(), **changes), own
    )
    assert (errors == []) if expected is None else any(expected in e for e in errors)


def test_kennzeichen_beim_partner(db_url, admin_id):
    with TestClient(make_app(db_url), headers=CSRF) as api:
        login(api)
        data = {"kind": "company", "company_name": "Beispiel Bau GmbH"}
        p = api.post("/api/parties", json=data).json()
        assert p["reverse_charge"] is False
        r = api.patch(f"/api/parties/{p['id']}", json={"reverse_charge": True})
        assert r.status_code == 200 and r.json()["reverse_charge"] is True
