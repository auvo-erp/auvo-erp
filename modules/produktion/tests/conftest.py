"""Tests mit dem Plugin des Kerns: Artikel, Lager und Produktion als Kandidaten."""

import pytest
from auvo_erp_artikel import ArtikelModul
from auvo_erp_lager import LagerModul

from auvo_erp_produktion import ProduktionModul

pytest_plugins = ["auvo_erp.testing"]


@pytest.fixture
def module_candidates():
    return [
        ("artikel", lambda: ArtikelModul),
        ("lager", lambda: LagerModul),
        ("produktion", lambda: ProduktionModul),
    ]
