"""Titel und Text des Releases zur aktuellen Version aus CHANGELOG.md.

    python3 scripts/release_notes.py version   # 0.101.0
    python3 scripts/release_notes.py titel     # 0.101.0 – Releases
    python3 scripts/release_notes.py text      # Abschnitt der Version

Bricht ab, wenn der oberste Eintrag im Changelog nicht zur Version passt oder leer ist.
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Zeilen, die einen neuen Block beginnen: Überschrift, Aufzählung, Tabelle, Zitat, Code
BLOCK = re.compile(r"\s*(#|[-*+] |\d+\. |\||>|```)")


def unwrap(text: str) -> str:
    """Umbrochene Absätze zusammenfügen: GitHub zeigt in Releases jeden Umbruch an."""
    lines: list[str] = []
    code = False
    for line in text.splitlines():
        joins = lines and lines[-1].strip() and not re.match(r"\s*(#|\||```)", lines[-1])
        if not code and line.strip() and joins and not BLOCK.match(line):
            lines[-1] += " " + line.strip()
        else:
            lines.append(line)
        if line.lstrip().startswith("```"):
            code = not code
    return "\n".join(lines)


def release(version: str, changelog: str) -> tuple[str, str]:
    parts = re.split(r"^## (.+)$", changelog, maxsplit=2, flags=re.M)
    title = parts[1].strip() if len(parts) > 1 else ""
    if title.split(" ")[0] != version:
        raise ValueError(f"CHANGELOG.md beginnt mit „{title}“, erwartet wird Version {version}")
    text = unwrap(parts[2].strip())
    if not text:
        raise ValueError(f"CHANGELOG.md: Der Abschnitt zu {version} ist leer")
    return title, text


def main() -> None:
    project = (ROOT / "pyproject.toml").read_text()
    version = re.search(r'^version = "([^"]+)"', project, re.M)[1]
    if len(sys.argv) != 2 or sys.argv[1] not in ("version", "titel", "text"):
        sys.exit(__doc__)
    try:
        title, text = release(version, (ROOT / "CHANGELOG.md").read_text())
    except ValueError as exc:
        sys.exit(f"Fehler: {exc}")
    print({"version": version, "titel": title, "text": text}[sys.argv[1]])


if __name__ == "__main__":
    main()
