"""Tests mit dem Plugin des Kerns: Artikel, Angebote, Aufträge, Lager und Shop."""

import pytest
from auvo_erp_angebote import AngeboteModul
from auvo_erp_artikel import ArtikelModul
from auvo_erp_auftraege import AuftraegeModul
from auvo_erp_lager import LagerModul

from auvo_erp_shop import ShopModul

pytest_plugins = ["auvo_erp.testing"]


@pytest.fixture
def module_candidates():
    return [
        ("artikel", lambda: ArtikelModul),
        ("angebote", lambda: AngeboteModul),
        ("auftraege", lambda: AuftraegeModul),
        ("lager", lambda: LagerModul),
        ("shop", lambda: ShopModul),
    ]
