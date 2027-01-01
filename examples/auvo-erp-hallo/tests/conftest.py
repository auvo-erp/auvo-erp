"""Tests des Moduls mit dem Plugin des Kerns: echte Testdatenbank, Mandant, angemeldeter Admin."""

import pytest

from auvo_erp_hallo import HalloModul

pytest_plugins = ["auvo_erp.testing"]


@pytest.fixture
def module_candidates():
    """Diese Module laden `api` und `anon` (zusätzlich zum Kern)."""
    return [("hallo", lambda: HalloModul)]
