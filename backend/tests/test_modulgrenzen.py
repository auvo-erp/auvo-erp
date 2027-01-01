"""Module im Repository nutzen den Kern und andere Module nur über ihre Schnittstellen.

Seit Kern und Module in einem Repository liegen (0.41), erzwingt diesen Test, was vorher die
getrennten Repositories sichergestellt haben (siehe docs/entwicklung.md, „Architekturregeln“):

- vom Kern nur `auvo_erp.core_api` und `auvo_erp.modules`, in Migrationen zusätzlich
  `auvo_erp.migration_utils`;
- von anderen Modulen nur deren `public` (`from auvo_erp_artikel import public` bzw.
  `auvo_erp_artikel.public`).

Tests der Module (`modules/*/tests`) sind ausgenommen, sie dürfen `auvo_erp.testing` nutzen.
"""

import ast
from pathlib import Path

import pytest

MODULES = Path(__file__).resolve().parents[2] / "modules"
CORE_ALLOWED = {"auvo_erp.core_api", "auvo_erp.modules"}
CORE_ALLOWED_IN_MIGRATIONS = CORE_ALLOWED | {"auvo_erp.migration_utils"}


def _sources() -> list[Path]:
    return sorted(MODULES.glob("*/src/*/**/*.py"))


def _violations(path: Path, root: Path = MODULES) -> list[str]:
    package = path.relative_to(root).parts[2]
    in_migrations = "migrations" in path.parts
    allowed_core = CORE_ALLOWED_IN_MIGRATIONS if in_migrations else CORE_ALLOWED
    found = []

    def check(module: str, names: list[str], line: int) -> None:
        top = module.split(".")[0]
        if top == package or not top.startswith("auvo_erp"):
            return
        if top == "auvo_erp":
            targets = [f"{module}.{n}" for n in names] if module == "auvo_erp" else [module]
            for target in targets:
                if not any(target == a or target.startswith(a + ".") for a in allowed_core):
                    found.append(f"{path.relative_to(root)}:{line}: {target}")
            return
        # anderes Modul: nur dessen public
        targets = [f"{module}.{n}" for n in names] if module == top else [module]
        for target in targets:
            if target.split(".")[1:2] != ["public"]:
                found.append(f"{path.relative_to(root)}:{line}: {target}")

    for node in ast.walk(ast.parse(path.read_text(), str(path))):
        if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            check(node.module, [a.name for a in node.names], node.lineno)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("auvo_erp") and alias.name.split(".")[0] != package:
                    check(alias.name, [], node.lineno)
    return found


def test_module_gefunden():
    assert len(list(MODULES.glob("*/pyproject.toml"))) >= 9
    assert _sources()


@pytest.mark.parametrize("path", _sources(), ids=lambda p: str(p.relative_to(MODULES)))
def test_nur_schnittstellen(path):
    assert _violations(path) == []


def test_pruefung_erkennt_verstoesse(tmp_path):
    """Die Prüfung selbst: Kern-Interna und fremde Modulteile werden gemeldet."""
    fake = tmp_path / "beispiel" / "src" / "auvo_erp_beispiel"
    (fake / "migrations").mkdir(parents=True)
    bad = fake / "service.py"
    bad.write_text(
        "from auvo_erp import core_api\n"
        "from auvo_erp.parties.models import Party\n"
        "from auvo_erp_artikel import public\n"
        "from auvo_erp_artikel.models import Item\n"
        "import auvo_erp.migration_utils\n"
    )
    migration = fake / "migrations" / "b001.py"
    migration.write_text("from auvo_erp.migration_utils import enable_rls\n")
    assert [v.split(": ")[1] for v in _violations(bad, tmp_path)] == [
        "auvo_erp.parties.models",
        "auvo_erp_artikel.models",
        "auvo_erp.migration_utils",
    ]
    assert _violations(migration, tmp_path) == []
