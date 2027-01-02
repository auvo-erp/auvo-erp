"""Gemeinsame Version von Kern, Modulen und Metapaket setzen.

    python3 scripts/version.py            # aktuelle Version und Abweichungen zeigen
    python3 scripts/version.py 0.42.0     # überall setzen

Setzt `version` in allen pyproject.toml, `__version__` in den Paketen, die Version in
`frontend/package.json`, `deploy/docker/beispiel.env` und `compose.demo.yaml` und die
Abhängigkeiten der Pakete untereinander (`==<version>`), dazu die Kern-Version im Manifest der
Module (`core="==<version>"`). Danach `uv lock` ausführen und den Abschnitt in CHANGELOG.md
anlegen.
"""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEMVER = re.compile(r"^\d+\.\d+\.\d+$")
DOCKER_ENV = ROOT / "deploy" / "docker" / "beispiel.env"
DEMO = ROOT / "deploy" / "docker" / "compose.demo.yaml"
DEMO_VERSION = re.compile(r"(?<=AUVO_DEMO_VERSION:-)[0-9.]+")
OWN = re.compile(r'"(auvo-erp(?:-[a-z-]+)?)(?:[<>=!~][^"]*)?"')


def projects() -> list[Path]:
    return [ROOT / "pyproject.toml", ROOT / "backend" / "pyproject.toml"] + sorted(
        (ROOT / "modules").glob("*/pyproject.toml")
    )


def packages() -> list[Path]:
    return [ROOT / "backend" / "src" / "auvo_erp" / "__init__.py"] + sorted(
        (ROOT / "modules").glob("*/src/*/__init__.py")
    )


def current() -> dict[str, str]:
    found = {}
    for path in projects():
        m = re.search(r'^version = "([^"]+)"', path.read_text(), re.M)
        found[str(path.relative_to(ROOT))] = m.group(1) if m else "?"
    for path in packages():
        m = re.search(r'^__version__ = "([^"]+)"', path.read_text(), re.M)
        found[str(path.relative_to(ROOT))] = m.group(1) if m else "?"
    pkg = json.loads((ROOT / "frontend" / "package.json").read_text())
    found["frontend/package.json"] = pkg["version"]
    m = re.search(r"^AUVO_VERSION=(.+)$", DOCKER_ENV.read_text(), re.M)
    found[str(DOCKER_ENV.relative_to(ROOT))] = m.group(1) if m else "?"
    demo = set(DEMO_VERSION.findall(DEMO.read_text()))
    found[str(DEMO.relative_to(ROOT))] = ", ".join(sorted(demo)) or "?"
    return found


def set_version(new: str) -> None:
    for path in projects():
        text = path.read_text()
        text = re.sub(r'^version = "[^"]+"', f'version = "{new}"', text, count=1, flags=re.M)
        # eigene Pakete untereinander genau in dieser Version
        head, sep, rest = text.partition("dependencies = [")
        if sep:
            deps, close, tail = rest.partition("]")
            deps = OWN.sub(lambda m: f'"{m.group(1)}=={new}"', deps)
            text = head + sep + deps + close + tail
        path.write_text(text)
    for path in packages():
        text = path.read_text()
        text = re.sub(r'^__version__ = "[^"]+"', f'__version__ = "{new}"', text, flags=re.M)
        text = re.sub(r'(\bcore=)"[^"]*"', rf'\1"=={new}"', text)
        path.write_text(text)
    pkg_path = ROOT / "frontend" / "package.json"
    text = pkg_path.read_text()
    pkg_path.write_text(re.sub(r'("version":\s*)"[^"]+"', rf'\1"{new}"', text, count=1))
    text = DOCKER_ENV.read_text()
    DOCKER_ENV.write_text(re.sub(r"^AUVO_VERSION=.*$", f"AUVO_VERSION={new}", text, flags=re.M))
    DEMO.write_text(DEMO_VERSION.sub(new, DEMO.read_text()))


def main() -> None:
    if len(sys.argv) == 1:
        versions = current()
        for name, version in versions.items():
            print(f"{version:10} {name}")
        if len(set(versions.values())) > 1:
            sys.exit("Versionen weichen voneinander ab.")
        return
    new = sys.argv[1]
    if not SEMVER.match(new):
        sys.exit(f"Keine Version im Format X.Y.Z: {new}")
    set_version(new)
    print(f"Version {new} gesetzt. Jetzt `uv lock` und CHANGELOG.md.")


if __name__ == "__main__":
    main()
