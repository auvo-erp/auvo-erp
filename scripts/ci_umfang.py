"""Umfang der Backend-Prüfung in der CI: nur testen, was eine Änderung betreffen kann.

    python3 scripts/ci_umfang.py <basis>     # Stand vor der Änderung, z. B. origin/main
    python3 scripts/ci_umfang.py --alles     # voller Lauf (CI von Hand gestartet)

Ausgabe im Format von GITHUB_OUTPUT: `umfang` (`alles`, `module` oder `nichts`) und `module`
(Ordner unter modules/, durch Leerzeichen getrennt).

- Nur Oberfläche oder Doku geändert: nichts, der Frontend-Lauf prüft unabhängig davon.
- Nur Module geändert: diese und jedes Modul, das sie im Code oder in seinen Tests verwendet.
- Alles andere (Kern, Bibliotheken, CI, Skripte, Unbekanntes): alles.

Eine reine Erhöhung der gemeinsamen Version zählt nicht als Änderung.
"""

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION = re.compile(r'^version = "([^"]+)"', re.M)


def all_modules(root: Path = ROOT) -> list[str]:
    return sorted(p.parent.name for p in (root / "modules").glob("*/pyproject.toml"))


def users(root: Path = ROOT) -> dict[str, set[str]]:
    """Je Modul die Module, die es verwenden (Import oder Name in src oder tests)."""
    names = all_modules(root)
    texts = {
        m: "\n".join(
            f.read_text()
            for part in ("src", "tests")
            for f in sorted((root / "modules" / m / part).rglob("*.py"))
        )
        for m in names
    }
    return {
        m: {
            other
            for other in names
            if other != m and re.search(rf"\bauvo_erp_{m.replace('-', '_')}\b", texts[other])
        }
        for m in names
    }


def is_backend(path: str) -> bool:
    """Kann die Datei die Tests des Backends beeinflussen?"""
    if path.endswith(".md") or path.startswith(("docs/", "frontend/")):
        return False
    return not re.match(r"modules/[^/]+/src/[^/]+/frontend/", path)


def scope(paths: list[str], root: Path = ROOT) -> tuple[str, list[str]]:
    names = all_modules(root)
    changed = set()
    for path in filter(is_backend, paths):
        found = re.match(r"modules/([^/]+)/", path)
        if not found or found[1] not in names:
            return "alles", names
        changed.add(found[1])
    if not changed:
        return "nichts", []
    used_by = users(root)
    return "module", sorted(changed.union(*(used_by[m] for m in changed)))


def only_version(old: str | None, new: str | None, before: str, after: str) -> bool:
    """Unterscheiden sich beide Stände nur in der gemeinsamen Version?"""
    return None not in (old, new) and old.replace(before, after) == new


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout


def show(ref: str, path: str) -> str | None:
    r = subprocess.run(["git", "show", f"{ref}:{path}"], cwd=ROOT, capture_output=True)
    return r.stdout.decode(errors="replace") if r.returncode == 0 else None


def changed_paths(base: str) -> list[str]:
    # ohne Erkennung von Umbenennungen: alter und neuer Pfad zählen beide
    paths = git("diff", "--name-only", "--no-renames", "-z", base, "HEAD").split("\0")
    before, after = (VERSION.search(show(r, "pyproject.toml") or "") for r in (base, "HEAD"))
    if not before or not after:
        return [p for p in paths if p]
    return [
        p
        for p in paths
        if p and not only_version(show(base, p), show("HEAD", p), before[1], after[1])
    ]


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    if sys.argv[1] == "--alles":
        kind, modules = "alles", all_modules()
    else:
        paths = changed_paths(sys.argv[1])
        kind, modules = scope(paths)
        print("Geändert:", *(paths or ["nichts außer der Version"]), sep="\n  ", file=sys.stderr)
    print(f"umfang={kind}\nmodule={' '.join(modules)}")


if __name__ == "__main__":
    main()
