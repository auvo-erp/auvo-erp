"""Tests mit dem Plugin des Kerns: echte Testdatenbank, Mandant, angemeldeter Admin. Geladen
werden Artikel, Angebote, Aufträge und Rechnungen (Abhängigkeiten) und Bank."""

import pytest
from auvo_erp_angebote import AngeboteModul
from auvo_erp_artikel import ArtikelModul
from auvo_erp_auftraege import AuftraegeModul
from auvo_erp_rechnungen import RechnungenModul

from auvo_erp_bank import BankModul

pytest_plugins = ["auvo_erp.testing"]


@pytest.fixture
def module_candidates():
    return [
        ("artikel", lambda: ArtikelModul),
        ("angebote", lambda: AngeboteModul),
        ("auftraege", lambda: AuftraegeModul),
        ("rechnungen", lambda: RechnungenModul),
        ("bank", lambda: BankModul),
    ]
