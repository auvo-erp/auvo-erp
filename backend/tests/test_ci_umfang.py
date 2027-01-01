"""Auswahl der Tests in der CI (scripts/ci_umfang.py)."""

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("ci_umfang", ROOT / "scripts" / "ci_umfang.py")
ci = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ci)

BANK = "modules/bank/src/auvo_erp_bank"


@pytest.mark.parametrize(
    ("paths", "expected"),
    [
        ([], "nichts"),
        (["frontend/package.json", "docs/module.md", "modules/bank/README.md"], "nichts"),
        ([f"{BANK}/frontend/api.ts"], "nichts"),
        ([f"{BANK}/service.py"], "module"),
        (["modules/bank/tests/test_bank.py", "CHANGELOG.md"], "module"),
        ([f"{BANK}/service.py", "backend/src/auvo_erp/db.py"], "alles"),
        (["uv.lock"], "alles"),
        ([".github/workflows/ci.yml"], "alles"),
        (["modules/geloescht/src/auvo_erp_geloescht/api.py"], "alles"),
        (["unbekannt.txt"], "alles"),
    ],
)
def test_umfang(paths, expected):
    assert ci.scope(paths)[0] == expected


def test_module_samt_denen_die_sie_verwenden():
    _, modules = ci.scope([f"{BANK}/service.py"])
    assert {"bank", "buchhaltung"} <= set(modules) and "portal" not in modules
    _, modules = ci.scope(["modules/rechnungen/src/auvo_erp_rechnungen/public.py"])
    assert {"rechnungen", "bank", "dolibarr-import"} <= set(modules)
    assert ci.scope(["backend/src/auvo_erp/db.py"])[1] == ci.all_modules()


def test_reine_versionserhoehung_zaehlt_nicht():
    old = 'version = "0.9.0"\ndependencies = ["auvo-erp-core==0.9.0", "fastapi>=0.1"]'
    new = old.replace("0.9.0", "0.10.0")
    assert ci.only_version(old, new, "0.9.0", "0.10.0")
    assert not ci.only_version(old, new.replace("fastapi>=0.1", "fastapi>=0.2"), "0.9.0", "0.10.0")
    assert not ci.only_version(None, new, "0.9.0", "0.10.0")
