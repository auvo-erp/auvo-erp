"""ODT → PDF/A-3 mit LibreOffice ohne Oberfläche (eigener Prozess je Umwandlung).

Jede Umwandlung bekommt ein eigenes, frisches LibreOffice-Profil in einem temporären Ordner;
so stören sich parallele Läufe nicht und es bleibt nichts liegen. Höchstens
`pdf_max_parallel` Läufe gleichzeitig, jeder mit Zeitlimit.
"""

import asyncio
import shutil
import tempfile
from pathlib import Path

from ..config import Settings

# PDF/A-3b: Grundlage für ZUGFeRD/Factur-X (eingebettete XML-Rechnung, später)
_FILTER = 'pdf:writer_pdf_Export:{"SelectPdfVersion":{"type":"long","value":"3"}}'
# Je Event-Loop eine eigene Sperre (Tests starten mehrere Loops)
_semaphores: dict[tuple[int, int], asyncio.Semaphore] = {}


class PdfError(RuntimeError):
    """Umwandlung gescheitert (Meldung auf Deutsch)."""


def _semaphore(limit: int) -> asyncio.Semaphore:
    key = (id(asyncio.get_running_loop()), limit)
    return _semaphores.setdefault(key, asyncio.Semaphore(limit))


async def odt_to_pdf(settings: Settings, odt: bytes) -> bytes:
    soffice = shutil.which(settings.soffice_path)
    if soffice is None:
        raise PdfError("LibreOffice ist nicht installiert (soffice nicht gefunden)")
    async with _semaphore(max(1, settings.pdf_max_parallel)):
        with tempfile.TemporaryDirectory(prefix="auvo-pdf-") as tmp:
            work = Path(tmp)
            (work / "beleg.odt").write_bytes(odt)
            proc = await asyncio.create_subprocess_exec(
                soffice,
                f"-env:UserInstallation={(work / 'profil').as_uri()}",
                "--headless",
                "--norestore",
                "--nolockcheck",
                "--convert-to",
                _FILTER,
                "--outdir",
                str(work),
                str(work / "beleg.odt"),
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
                env={"HOME": str(work), "PATH": "/usr/bin:/bin", "LANG": "de_DE.UTF-8"},
            )
            try:
                _, err = await asyncio.wait_for(
                    proc.communicate(), timeout=settings.pdf_timeout_seconds
                )
            except TimeoutError:
                proc.kill()
                await proc.wait()
                raise PdfError(
                    f"LibreOffice hat nach {settings.pdf_timeout_seconds} s nicht geantwortet"
                ) from None
            pdf = work / "beleg.pdf"
            if proc.returncode != 0 or not pdf.is_file():
                detail = err.decode("utf-8", "replace").strip().splitlines()[-1:] if err else []
                raise PdfError(
                    "PDF konnte nicht erzeugt werden" + (f": {detail[0]}" if detail else "")
                )
            return pdf.read_bytes()
