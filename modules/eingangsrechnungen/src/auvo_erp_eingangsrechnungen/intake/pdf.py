"""PDF in einem eigenen, begrenzten Prozess lesen (siehe `pdfreader.py`)."""

import base64
import json
import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

READER = Path(__file__).with_name("pdfreader.py")
TIMEOUT = 20  # Sekunden je Datei
# Mehr gleichzeitig würde den Speicher des Servers belasten
_slots = threading.BoundedSemaphore(2)


class PdfError(Exception):
    """PDF nicht lesbar (Meldung auf Deutsch)."""


@dataclass
class PdfContent:
    xml: bytes | None = None
    text: str | None = None  # None: nicht verlangt oder nicht lesbar
    error: str | None = None

    def need_text(self) -> str:
        if self.text is None:
            raise PdfError(self.error or "PDF nicht lesbar")
        return self.text


def read_pdf(data: bytes, max_pages: int = 0) -> PdfContent:
    """Eingebettetes XML und, bei `max_pages` > 0, den Text der ersten Seiten lesen. Wirft nie;
    was bis zu einem Abbruch gelesen war (z. B. das XML), bleibt erhalten."""
    out = PdfContent()
    with _slots:
        try:
            # Umgebung leer: Zugangsdaten des Dienstes gehen den Prozess nichts an
            proc = subprocess.run(
                [sys.executable, "-I", str(READER), str(max_pages)],
                input=data,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=TIMEOUT,
                env={"LANG": "C.UTF-8"},
                check=False,
            )
            stdout, code = proc.stdout, proc.returncode
        except subprocess.TimeoutExpired as exc:
            stdout, code = exc.stdout or b"", None
    if code is None or code < 0 or code == 3:
        out.error = "PDF ist zu aufwendig (Zeit oder Speicher überschritten), nicht ausgewertet"
    elif code:
        out.error = "PDF ist beschädigt oder verschlüsselt"
    for line in stdout.splitlines(keepends=True):
        if not line.endswith(b"\n"):
            break  # mitten im Schreiben abgebrochen
        item = json.loads(line)
        if item.get("xml"):
            out.xml = base64.b64decode(item["xml"])
        if "text" in item:
            out.text = item["text"]
    return out
