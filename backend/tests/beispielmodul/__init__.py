"""Modul nur für Tests: eigene Tabelle mit Migration (Zweig "beispiel")."""

from pathlib import Path

from auvo_erp.modules import AuvoModule, ModuleManifest


class BeispielModul(AuvoModule):
    manifest = ModuleManifest(id="beispiel", name="Beispiel", version="0.1.0")
    migrations = Path(__file__).parent / "migrations"


def candidate():
    return ("beispiel", lambda: BeispielModul)
