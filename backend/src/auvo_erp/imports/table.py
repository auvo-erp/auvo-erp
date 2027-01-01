"""Tabelle aus einer CSV- oder Excel-Datei (.xlsx) lesen, erste gefüllte Zeile = Überschriften.

Alle Zellen werden Text in deutscher Schreibweise (1234,5; 2026-12-31; ja/nein); was eine Spalte
bedeutet, entscheidet erst die Zuordnung (`values.py`). Dateien kommen von außen: Größe, Zeilen und
entpackter Inhalt sind begrenzt, Formeln werden nicht ausgeführt (nur ihr gespeichertes Ergebnis).
"""

import csv
import io
import re
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

MAX_BYTES = 10 * 1024 * 1024
MAX_ROWS = 5000
MAX_COLUMNS = 200
MAX_UNPACKED = 100 * 1024 * 1024
MAX_SCANNED = 100_000  # Excel: Zeilen einschließlich leerer

DELIMITERS = (";", ",", "\t", "|")
# Steuerzeichen (auch Nullzeichen) nimmt die Datenbank nicht an; Tab und Umbruch bleiben
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class TableError(ValueError):
    """Datei lässt sich nicht lesen; der Text ist deutsch und für den Benutzer gedacht."""


@dataclass(frozen=True)
class Table:
    headers: list[str]
    # Zeilennummer wie in der Tabellenkalkulation, Zellen in der Länge der Überschriften
    rows: list[tuple[int, list[str]]]
    notes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class RawTable:
    """Alle gefüllten Zeilen, wenn die Überschriften nicht oben stehen (z. B. Umsatzlisten)."""

    rows: list[tuple[int, list[str]]]
    notes: list[str] = field(default_factory=list)


def read_table(content: bytes) -> Table:
    """Format am Inhalt erkennen, nicht am Dateinamen. Rechnet spürbar: in einem Thread rufen."""
    return _read(content, _build)


def read_rows(content: bytes) -> RawTable:
    """Wie `read_table`, aber ohne Überschriften zu suchen (seit 0.99)."""
    return _read(content, _raw)


def _read(content: bytes, build):
    if len(content) > MAX_BYTES:
        raise TableError(f"Datei ist zu groß (höchstens {MAX_BYTES // 1024 // 1024} MB)")
    if not content.strip():
        raise TableError("Datei ist leer")
    if content.startswith(b"PK\x03\x04"):
        return _xlsx(content, build)
    if content.startswith(b"\xd0\xcf\x11\xe0"):
        raise TableError(
            "Altes Excel-Format (.xls) oder Datei mit Kennwort: bitte in Excel als .xlsx ohne "
            "Kennwort speichern"
        )
    if content.startswith((b"%PDF", b"\x89PNG", b"\xff\xd8\xff", b"\x1f\x8b")):
        raise TableError("Keine Tabelle: bitte eine CSV- oder Excel-Datei (.xlsx) wählen")
    return _csv(content, build)


def _clean(text: str) -> str:
    text = _CONTROL.sub("", text.replace("\r\n", "\n").replace("\r", "\n")).strip()
    # Schutz vor Formeln in eigenen Exporten ('+49 …) wieder entfernen
    if len(text) > 1 and text[0] == "'" and text[1] in "=+-@":
        text = text[1:]
    return text


def _build(numbered, notes: list[str]) -> Table:
    """Aus nummerierten Zeilen: Überschriften finden, leere Zeilen weglassen, Grenzen prüfen."""
    headers: list[str] | None = None
    rows: list[tuple[int, list[str]]] = []
    width = 0
    for number, cells in numbered:
        while cells and not cells[-1]:
            cells.pop()
        if not cells:
            continue
        if len(cells) > MAX_COLUMNS:
            raise TableError(f"Zu viele Spalten (höchstens {MAX_COLUMNS})")
        width = max(width, len(cells))
        if headers is None:
            headers = cells
            continue
        if len(rows) >= MAX_ROWS:
            raise TableError(f"Zu viele Zeilen (höchstens {MAX_ROWS}): bitte die Datei aufteilen")
        rows.append((number, cells))
    if headers is None:
        raise TableError("Datei ist leer")
    if not rows:
        raise TableError("Unter den Überschriften stehen keine Daten")
    headers = [
        " ".join((headers[i] if i < len(headers) else "").split())[:200] or f"Spalte {i + 1}"
        for i in range(width)
    ]
    return Table(headers, [(n, c + [""] * (width - len(c))) for n, c in rows], notes)


def _raw(numbered, notes: list[str]) -> RawTable:
    rows: list[tuple[int, list[str]]] = []
    for number, cells in numbered:
        while cells and not cells[-1]:
            cells.pop()
        if not cells:
            continue
        if len(cells) > MAX_COLUMNS:
            raise TableError(f"Zu viele Spalten (höchstens {MAX_COLUMNS})")
        if len(rows) > MAX_ROWS:
            raise TableError(f"Zu viele Zeilen (höchstens {MAX_ROWS}): bitte die Datei aufteilen")
        rows.append((number, cells))
    if not rows:
        raise TableError("Datei ist leer")
    return RawTable(rows, notes)


# ---------- CSV ----------


def _decode(content: bytes) -> str:
    if content.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings = ["utf-16"]
    else:
        encodings = ["utf-8-sig", "cp1252", "latin-1"]
    for encoding in encodings:
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise TableError("Zeichensatz nicht erkannt: bitte als „CSV UTF-8“ speichern")


def _delimiter(text: str) -> str:
    """Trennzeichen mit den meisten Spalten in der ersten gefüllten Zeile."""
    best, most = ";", 1
    for delimiter in DELIMITERS:
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
        first = next((r for r in reader if any(c.strip() for c in r)), [])
        if len(first) > most:
            best, most = delimiter, len(first)
    return best


def _widest(text: str) -> str:
    """Trennzeichen mit den meisten Zellen in den ersten Zeilen; über der Tabelle steht oft Text."""
    best, most = ";", 0
    for delimiter in DELIMITERS:
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
        cells = sum(len(r) - 1 for r, _ in zip(reader, range(50), strict=False) if r)
        if cells > most:
            best, most = delimiter, cells
    return best


def _csv(content: bytes, build):
    text = _decode(content)
    skipped = 0
    # Excel-Zeile „sep=;“ nennt das Trennzeichen
    if m := re.match(r"\"?sep=(.)\"?\r?\n", text, re.I):
        delimiter, text, skipped = m[1], text[m.end() :], 1
    try:
        if not skipped:
            delimiter = _delimiter(text) if build is _build else _widest(text)
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
        return build(
            ((n, [_clean(c) for c in r]) for n, r in enumerate(reader, start=1 + skipped)), []
        )
    except csv.Error as exc:
        raise TableError("CSV-Datei ist beschädigt oder keine Tabelle") from exc


# ---------- Excel ----------


def _check_archive(content: bytes) -> None:
    """Vor dem Lesen: kein übermäßig gepackter Inhalt, keine XML-Datei mit eigenen Entitäten."""
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        infos = archive.infolist()
        if "xl/workbook.xml" not in {i.filename for i in infos}:
            raise TableError("Keine Excel-Datei (.xlsx)")
        if len(infos) > 5000 or sum(i.file_size for i in infos) > MAX_UNPACKED:
            raise TableError("Excel-Datei ist entpackt zu groß")
        for info in infos:
            if info.filename.endswith((".xml", ".rels")):
                with archive.open(info) as f:
                    if b"<!DOCTYPE" in f.read(4096).upper():
                        raise TableError("Excel-Datei enthält unerlaubte Angaben")


def _number(value: int | float, number_format: str) -> str:
    fmt = (number_format or "").split(";")[0]
    if isinstance(value, float):
        value = round(value, 10)
    if "%" in fmt:
        value = round(value * 100, 8)
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, int):
        # Format 00000 (z. B. Postleitzahl): führende Nullen stehen nur in der Anzeige
        return str(value).zfill(len(fmt)) if re.fullmatch(r"0{2,}", fmt) else str(value)
    return format(Decimal(repr(value)), "f").replace(".", ",")


def _cell(cell: Any) -> str:
    value = cell.value
    if value is None or cell.data_type == "e":  # „#NV“, „#WERT!“
        return ""
    if isinstance(value, bool):
        return "ja" if value else "nein"
    if isinstance(value, int | float):
        return _number(value, cell.number_format)
    if isinstance(value, datetime):
        if value.time() == time():
            return value.date().isoformat()
        return value.isoformat(sep=" ", timespec="minutes")
    if isinstance(value, date):
        return value.isoformat()
    return _clean(str(value))


def _xlsx(content: bytes, build):
    from openpyxl import load_workbook

    book = None
    try:
        _check_archive(content)
        book = load_workbook(io.BytesIO(content), read_only=True, data_only=True, keep_links=False)
        sheets = [s for s in book.worksheets if s.sheet_state == "visible"] or book.worksheets
        if not sheets:
            raise TableError("Excel-Datei enthält kein Tabellenblatt")
        sheet = sheets[0]
        sheet.reset_dimensions()  # die Angabe in der Datei kann falsch sein
        notes = (
            [f"Gelesen wird nur das erste Tabellenblatt „{sheet.title}“"] if len(sheets) > 1 else []
        )

        def numbered():
            for n, cells in enumerate(sheet.iter_rows(max_col=MAX_COLUMNS + 1), start=1):
                if n > MAX_SCANNED:
                    raise TableError(
                        "Tabelle ist zu lang: bitte nur die gefüllten Zeilen in eine neue Tabelle "
                        "kopieren"
                    )
                yield n, [_cell(c) for c in cells]

        return build(numbered(), notes)
    except TableError:
        raise
    except Exception as exc:  # openpyxl und zipfile werfen bei defekten Dateien Verschiedenes
        raise TableError("Excel-Datei ist beschädigt und lässt sich nicht lesen") from exc
    finally:
        if book is not None:
            book.close()
