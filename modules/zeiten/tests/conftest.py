"""Tests mit dem Plugin des Kerns: Zeiten mit den optionalen Modulen Aufträge, Bestellungen."""

import pytest
from auvo_erp_angebote import AngeboteModul
from auvo_erp_artikel import ArtikelModul
from auvo_erp_auftraege import AuftraegeModul
from auvo_erp_bestellungen import BestellungenModul

from auvo_erp_zeiten import ZeitenModul

pytest_plugins = ["auvo_erp.testing"]


@pytest.fixture
def module_candidates():
    return [
        ("artikel", lambda: ArtikelModul),
        ("angebote", lambda: AngeboteModul),
        ("auftraege", lambda: AuftraegeModul),
        ("bestellungen", lambda: BestellungenModul),
        ("zeiten", lambda: ZeitenModul),
    ]
