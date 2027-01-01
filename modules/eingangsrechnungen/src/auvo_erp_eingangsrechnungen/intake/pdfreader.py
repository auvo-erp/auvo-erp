"""PDF lesen, als eigener Prozess: `python -I pdfreader.py <Seiten>`, PDF auf der Standardeingabe.

PDFs kommen von außen, auch per Mail. Eine präparierte Datei mit wenigen KB kann beim Lesen
beliebig viel Zeit und Speicher brauchen; deshalb begrenzt sich dieser Prozess selbst, und der
Aufrufer (`pdf.py`) beendet ihn nach einer festen Zeit. Ausgabe: je Ergebnis eine Zeile JSON,
zuerst das eingebettete XML, dann der Text (bei 0 Seiten ohne Text).

Bewusst ohne Importe aus dem Projekt: so startet er schnell und kennt keine Zugangsdaten.
"""

import base64
import io
import json
import logging
import resource
import sys

CPU_SECONDS = 25
MEMORY = 1024 * 1024 * 1024
MAX_TEXT = 2_000_000  # Zeichen; echte Rechnungen liegen weit darunter


def _out(key: str, value: str | None) -> None:
    sys.stdout.write(json.dumps({key: value}) + "\n")
    sys.stdout.flush()


def _xml(data: bytes) -> str | None:
    import facturx

    try:
        _name, xml = facturx.get_xml_from_pdf(io.BytesIO(data), check_xsd=False)
    except Exception:
        return None
    return base64.b64encode(xml).decode() if xml else None


def _text(data: bytes, max_pages: int) -> str:
    import pdfplumber

    pages = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for page in pdf.pages[:max_pages]:
            pages.append(page.extract_text(layout=True) or "")
            page.close()  # Zwischenspeicher der Seite freigeben
            if sum(map(len, pages)) > MAX_TEXT:
                break
    return "\n\n".join(pages)[:MAX_TEXT]


def main() -> None:
    resource.setrlimit(resource.RLIMIT_CPU, (CPU_SECONDS, CPU_SECONDS))
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    logging.disable(logging.CRITICAL)
    max_pages = int(sys.argv[1])
    data = sys.stdin.buffer.read()
    _out("xml", _xml(data))
    if max_pages:
        try:
            _out("text", _text(data, max_pages))
        except MemoryError:
            sys.exit(3)


if __name__ == "__main__":
    main()
