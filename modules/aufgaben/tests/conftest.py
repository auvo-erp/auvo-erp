"""Tests mit dem Plugin des Kerns: Aufgaben mit den optionalen Modulen für Bezüge."""

import pytest
from auvo_erp_angebote import AngeboteModul
from auvo_erp_artikel import ArtikelModul
from auvo_erp_posteingang import PosteingangModul

from auvo_erp_aufgaben import AufgabenModul

pytest_plugins = ["auvo_erp.testing"]


@pytest.fixture
def module_candidates():
    return [
        ("artikel", lambda: ArtikelModul),
        ("angebote", lambda: AngeboteModul),
        ("posteingang", lambda: PosteingangModul),
        ("aufgaben", lambda: AufgabenModul),
    ]
