"""Preisregeln ohne Datenbank."""

from decimal import Decimal as D

import pytest

from auvo_erp_artikel.pricing import Surcharge, tier_price, unit_price, with_surcharges
from auvo_erp_artikel.schemas import normalize_ean

TIERS = [(D("10"), D("18")), (D("50"), D("15.5"))]


def test_aufpreise_euro_und_prozent_auf_grundpreis():
    s = [Surcharge("amount", D("2")), Surcharge("percent", D("10"))]
    assert with_surcharges(D("20"), s) == D("24.0000")  # 20 + 2 + 10 % von 20
    assert with_surcharges(D("19.99"), [Surcharge("percent", D("10"))]) == D("21.9890")
    # Abschläge, aber nie unter 0
    assert with_surcharges(D("5"), [Surcharge("amount", D("-8"))]) == D("0.0000")


@pytest.mark.parametrize(
    ("qty", "expected"), [("1", "20"), ("9.999", "20"), ("10", "18"), ("49", "18"), ("50", "15.5")]
)
def test_staffel(qty, expected):
    assert tier_price(D("20"), TIERS, D(qty)) == D(expected)
    # Reihenfolge der Staffeln egal
    assert tier_price(D("20"), list(reversed(TIERS)), D(qty)) == D(expected)


def test_variante_rechnet_aufpreis_auf_staffelpreis():
    s = [Surcharge("percent", D("10"))]
    assert unit_price(base_price=D("20"), tiers=TIERS, qty=D("1"), surcharges=s) == D("22.0000")
    assert unit_price(base_price=D("20"), tiers=TIERS, qty=D("50"), surcharges=s) == D("17.0500")


def test_preis_von_hand_sinkt_um_den_staffelbetrag():
    args = {"base_price": D("20"), "tiers": TIERS, "manual_price": D("25")}
    assert unit_price(qty=D("1"), **args) == D("25.0000")
    assert unit_price(qty=D("10"), **args) == D("23.0000")


@pytest.mark.parametrize("ean", ["4006381333931", "96385074", "036000291452", " 4006381333931 "])
def test_ean_gueltig(ean):
    assert normalize_ean(ean) == ean.strip()


@pytest.mark.parametrize("ean", ["4006381333932", "123", "40063813339A1"])
def test_ean_ungueltig(ean):
    with pytest.raises(ValueError):
        normalize_ean(ean)


def test_ean_leer():
    assert normalize_ean("  ") is None and normalize_ean(None) is None
