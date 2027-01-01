"""Modul nur für Tests: ersetzt das Beispielmodul und übernimmt seine Tabelle (seit 0.36)."""

from pathlib import Path

from auvo_erp.modules import AuvoModule, ModuleManifest


class ErsatzModul(AuvoModule):
    manifest = ModuleManifest(
        id="ersatz",
        name="Ersatz",
        version="0.1.0",
        replaces=["beispiel"],
        replace_permissions={"beispiel": "ersatz.notizen"},
        replace_keys={"beispiel.notiz": "ersatz.notizen"},
        replace_settings={"beispiel.gruss": "notiz_gruss"},
        replace_paths={"/beispiel": "/ersatz/notizen"},
    )
    migrations = Path(__file__).parent / "migrations"


def candidate():
    return ("ersatz", lambda: ErsatzModul)
