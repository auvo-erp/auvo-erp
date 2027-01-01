"""Releases: Text aus dem Changelog und Wahl des Stands beim Update (deploy/production/lib.sh)."""

import importlib.util
import os
import subprocess
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("notes", ROOT / "scripts" / "release_notes.py")
notes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(notes)

CHANGELOG = """# Änderungen

Vorspann.

## 0.10.0 – Neues

Ein Absatz über
zwei Zeilen.

- Punkt eins
  geht weiter
- Punkt zwei

### Update

Nichts.

## 0.9.0 – Altes

- alt
"""


def test_text_aus_dem_changelog():
    title, text = notes.release("0.10.0", CHANGELOG)
    assert title == "0.10.0 – Neues"
    assert text.split("\n\n") == [
        "Ein Absatz über zwei Zeilen.",
        "- Punkt eins geht weiter\n- Punkt zwei",
        "### Update",
        "Nichts.",
    ]


def test_falscher_oder_leerer_abschnitt_bricht_ab():
    with pytest.raises(ValueError, match="erwartet wird Version 0.10"):
        notes.release("0.10.1", CHANGELOG)
    with pytest.raises(ValueError, match="leer"):
        notes.release("0.11.0", "# X\n\n## 0.11.0 – Leer\n\n## 0.10.0 – Neues\n\n- neu\n")


def test_changelog_passt_zur_version():
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    assert notes.release(version, (ROOT / "CHANGELOG.md").read_text())[1]


@pytest.fixture
def repo(tmp_path):
    """Klon mit Releases 0.9.0 und 0.10.0, main schon bei 0.11.0, ein Tag neben main."""
    who = {
        f"GIT_{r}_{k}": "t@example.com" for r in ("AUTHOR", "COMMITTER") for k in ("NAME", "EMAIL")
    }
    env = os.environ | who | {"GIT_CONFIG_GLOBAL": "/dev/null"}
    origin, src = tmp_path / "origin", tmp_path / "src"

    def git(*args, cwd=origin):
        subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True)

    def commit(version):
        (origin / "pyproject.toml").write_text(f'[project]\nversion = "{version}"\n')
        git("add", ".")
        git("commit", "-q", "-m", version)

    origin.mkdir()
    git("init", "-q", "-b", "main")
    commit("0.8.0")
    git("clone", "-q", str(origin), str(src))

    def run(script):
        code = (
            f'source "{ROOT}/deploy/production/lib.sh"; as_dev() {{ "$@"; }}; SRC="{src}"; {script}'
        )
        r = subprocess.run(
            ["bash", "-euo", "pipefail", "-c", code], env=env, capture_output=True, text=True
        )
        assert r.returncode == 0, r.stderr
        return r.stdout.split("\n")[:-1]

    return git, commit, run


def test_stand_fuer_das_update(repo):
    git, commit, run = repo
    show = 'echo "$REF $(version_at "$REF")"'
    assert run(f"resolve_ref; {show}")[-1] == "origin/main 0.8.0"  # noch kein Release
    for version in ("0.9.0", "0.10.0"):
        commit(version)
        git("tag", f"v{version}")
    git("switch", "-q", "-c", "versuch")
    commit("0.99.0")
    git("tag", "v0.99.0")
    git("switch", "-q", "main")
    commit("0.11.0")
    assert run(f"resolve_ref; {show}") == ["v0.10.0 0.10.0"]
    assert run(f"resolve_ref main; {show}") == ["origin/main 0.11.0"]
    assert run(f"resolve_ref v0.9.0; {show}") == ["v0.9.0 0.9.0"]


def test_versionsvergleich(repo):
    *_, run = repo
    check = 'newer "$1" "$2" && echo ja || echo nein'
    for a, b, expected in (
        ("0.100.0", "0.99.0", "ja"),
        ("0.99.0", "0.100.0", "nein"),
        ("0.101.0", "0.101.0", "nein"),
        ("1.0.0", "0.101.0", "ja"),
    ):
        assert run(f"set -- {a} {b}; {check}") == [expected]
