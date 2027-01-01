"""Ablauf eines Imports: Zellen umwandeln, je Datensatz ein Savepoint, Bericht.

Probelauf und Übernahme laufen gleich; ob am Ende festgeschrieben oder zurückgerollt wird,
entscheidet die Route. Der Bericht enthält nur einfache Werte, damit er danach lesbar bleibt.
"""

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from fastapi import HTTPException
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..fields.validation import load_definitions
from ..parties.importer import ImportRejected, german_errors
from .registry import ImportColumn
from .table import Table
from .values import convert, normalize, point_is_decimal

STATUSES = ("created", "changed", "unchanged", "skipped", "rejected")


@dataclass
class ImportRow:
    line: int
    # nur zugeordnete und gefüllte Spalten, schon umgewandelt
    values: dict[str, Any]
    errors: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ImportOutcome:
    """Ergebnis eines Datensatzes. release: ein Haken in der Oberfläche übernimmt ihn trotzdem
    (mögliche Dublette)."""

    status: str
    changes: Sequence[str] = ()
    messages: Sequence[str] = ()
    ref: str | None = None
    release: bool = False


@dataclass(frozen=True)
class ImportEntry:
    line: int
    ref: str
    name: str
    status: str
    messages: list[str]
    changes: list[str]
    release: bool = False
    lines: int = 1  # Anzahl der Zeilen, die zu diesem Datensatz gehören


@dataclass
class ImportRun:
    """Was eine Importart bekommt: Zeilen, Einstellungen und `save` für jeden Datensatz."""

    session: AsyncSession
    rows: list[ImportRow]
    options: Mapping[str, str]
    update: bool = False  # vorhandene Datensätze aktualisieren statt überspringen
    released: frozenset[int] = frozenset()  # Zeilen, die trotz möglicher Dublette kommen sollen
    entries: list[ImportEntry] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    async def save(
        self,
        row: ImportRow,
        fn: Callable[[], Awaitable[ImportOutcome]],
        *,
        ref: str = "",
        name: str = "",
        lines: int = 1,
    ) -> ImportOutcome:
        """`fn` in einem Savepoint ausführen und das Ergebnis eintragen. Abgelehntes
        (ImportRejected, Prüffehler der API) lässt den Rest des Laufs gültig."""
        if row.errors:
            outcome = ImportOutcome("rejected", messages=row.errors)
        else:
            try:
                async with self.session.begin_nested():
                    outcome = await fn()
            except (
                ImportRejected,
                ValidationError,
                RequestValidationError,
                HTTPException,
            ) as exc:
                outcome = ImportOutcome("rejected", messages=error_messages(exc))
            except (IntegrityError, DataError):
                # z. B. Nummer schon vergeben; ohne Text der Datenbank, er kann Daten enthalten
                outcome = ImportOutcome(
                    "rejected",
                    messages=["Passt nicht zu vorhandenen Daten (z. B. Nummer schon vergeben)"],
                )
        self.entries.append(
            ImportEntry(
                row.line,
                outcome.ref or ref,
                name,
                outcome.status,
                list(outcome.messages),
                list(outcome.changes),
                outcome.release,
                lines,
            )
        )
        return outcome

    def counts(self) -> dict[str, int]:
        return {s: sum(e.status == s for e in self.entries) for s in STATUSES}


def error_messages(exc: Exception) -> list[str]:
    if isinstance(exc, ImportRejected):
        return exc.messages
    if isinstance(exc, ValidationError):
        return german_errors(exc)
    if isinstance(exc, RequestValidationError):
        return [str(e.get("msg", "ungültige Angabe")) for e in exc.errors()]
    if isinstance(exc, HTTPException):
        return [str(exc.detail)]
    raise exc


def suggest(
    headers: Sequence[str], columns: Sequence[ImportColumn], remembered: Mapping[str, str]
) -> dict[int, str]:
    """Spalten der Datei den Angaben zuordnen: zuerst wie beim letzten Mal, sonst nach der
    Überschrift. Jede Angabe nur einmal; „“ in `remembered` heißt: nicht übernehmen."""
    known: dict[str, str] = {}
    for column in columns:
        for name in (column.label, *column.aliases):
            known.setdefault(normalize(name), column.key)
    keys = {c.key for c in columns}
    repeat = {c.key for c in columns if c.repeat}
    result: dict[int, str] = {}
    normal = [normalize(h) for h in headers]
    ignored = {i for i, h in enumerate(normal) if remembered.get(h) == ""}
    for source in (remembered, known):
        for i, header in enumerate(normal):
            key = source.get(header) if header else None
            if key not in keys or i in result or i in ignored:
                continue
            if key in repeat or key not in result.values():
                result[i] = key
    return dict(sorted(result.items()))


def build_rows(
    table: Table, mapping: Mapping[int, str], columns: Sequence[ImportColumn]
) -> list[ImportRow]:
    by_key = {c.key: c for c in columns}
    used = [(i, by_key[key]) for i, key in mapping.items()]
    points = {
        i: point_is_decimal(cells[i] for _, cells in table.rows if cells[i])
        for i, column in used
        if column.type == "decimal"
    }
    rows = []
    for line, cells in table.rows:
        row = ImportRow(line, {})
        for i, column in used:
            if not cells[i]:
                continue
            try:
                value = convert(column, cells[i], points.get(i))
            except ValueError as exc:
                row.errors.append(f"{column.label}: {exc}")
                continue
            if value in ("", []):
                continue
            if column.repeat:
                row.values.setdefault(column.key, {})[table.headers[i]] = value
            else:
                row.values[column.key] = value
        if row.values or row.errors:
            rows.append(row)
    return rows


# ---------- Eigene Felder ----------

_FIELD_TYPES = {
    "textarea": "longtext",
    "integer": "integer",
    "decimal": "decimal",
    "currency": "decimal",
    "percent": "decimal",
    "date": "date",
    "datetime": "datetime",
    "boolean": "boolean",
    "select": "choice",
    "multiselect": "list",
}


async def custom_columns(
    session: AsyncSession, entity: str, *, prefix: str = "custom.", label: str = "Eigenes Feld"
) -> list[ImportColumn]:
    """Spalten für die eigenen Felder eines Objekts (Schlüssel `custom.<feld>`)."""
    columns = []
    for d in sorted(await load_definitions(session, entity), key=lambda d: d.label.casefold()):
        if d.archived_at is not None:
            continue
        choices = {
            o["key"]: (o["label"], o["key"])
            for o in d.config.get("options", [])
            if not o.get("archived")
        }
        columns.append(
            ImportColumn(
                prefix + d.key,
                f"{label}: {d.label}",
                _FIELD_TYPES.get(d.field_type, "text"),
                (d.label,),
                choices,
                "Pflichtfeld" if d.required and d.default_value is None else "",
                "Eigene Felder",
            )
        )
    return columns


def custom_values(values: Mapping[str, Any], prefix: str = "custom.") -> dict[str, Any]:
    """Werte eigener Felder aus einer Zeile in der Form für `check_custom`."""
    from decimal import Decimal

    return {
        k.removeprefix(prefix): format(v, "f") if isinstance(v, Decimal) else v
        for k, v in values.items()
        if k.startswith(prefix)
    }
