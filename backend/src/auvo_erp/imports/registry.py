"""Angemeldete Importarten: Kern hier unten, Module über `ModuleContext.add_import`."""

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from sqlalchemy.ext.asyncio import AsyncSession

if TYPE_CHECKING:
    from .runner import ImportRun

COLUMN_TYPES = (
    "text",
    "longtext",  # mit Zeilenumbrüchen
    "decimal",
    "integer",
    "boolean",
    "date",
    "datetime",
    "choice",
    "list",  # durch Komma oder Semikolon getrennt, mit `choices` nur daraus
)


@dataclass(frozen=True)
class ImportColumn:
    """Eine Angabe, der sich eine Spalte der Datei zuordnen lässt."""

    key: str
    label: str
    type: str = "text"
    # weitere Überschriften, an denen die Spalte erkannt wird
    aliases: tuple[str, ...] = ()
    # Auswahl: gespeicherter Wert → erlaubte Schreibweisen, die erste ist die Bezeichnung
    choices: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    hint: str = ""
    group: str = "Allgemein"
    # mehrere Spalten der Datei möglich (seit 0.93): Wert ist {Überschrift: Wert}; in der
    # Mustertabelle stehen die `aliases` als Überschriften
    repeat: bool = False

    def __post_init__(self) -> None:
        if self.type not in COLUMN_TYPES:
            raise ValueError(f"Unbekannter Spaltentyp: {self.type}")


@dataclass(frozen=True)
class ImportOption:
    """Angabe für die ganze Datei, z. B. „Verkaufspreise sind netto/brutto“."""

    key: str
    label: str
    choices: Mapping[str, str]
    default: str
    hint: str = ""


ColumnsFn = Callable[[AsyncSession], Awaitable[list[ImportColumn]]]
RunFn = Callable[["ImportRun"], Awaitable[None]]


@dataclass(frozen=True)
class ImportDef:
    key: str  # <modul>.<name>, im Kern „core.<name>“
    module: str | None  # None = Kern, immer aktiv
    label: str
    permission: str
    columns: ColumnsFn
    run: RunFn
    options: tuple[ImportOption, ...] = ()
    description: str = ""
    order: int = 100


IMPORTS: dict[str, ImportDef] = {}


def register_import(definition: ImportDef) -> None:
    IMPORTS[definition.key] = definition


def register_core() -> None:
    from .parties import OPTIONS, party_columns, run_parties

    register_import(
        ImportDef(
            "core.parties",
            None,
            "Kunden und Lieferanten",
            "parties.write",
            party_columns,
            run_parties,
            OPTIONS,
            "Mit Anschriften, Bankverbindung und Ansprechpartnern. Mehrere Zeilen mit derselben "
            "Nummer ergeben einen Kunden mit mehreren Ansprechpartnern.",
            order=10,
        )
    )
