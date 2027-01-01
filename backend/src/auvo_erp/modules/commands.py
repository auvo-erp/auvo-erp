"""Befehle der Module für die Kommandozeile (seit 0.52).

Module melden mit `ctx.add_command(name, help, fn)` einen Befehl an, der dann als
`auvo-erp <modul> <name> [--tenant <kurzname>] …` läuft. Er wirkt in genau einem Mandanten
(Standard „standard“) und nur, wenn das Modul dort aktiv ist. `configure(parser)` ergänzt
eigene Argumente (argparse); `async fn(session, settings, args)` bekommt eine an den Mandanten
gebundene Sitzung, gibt selbst aus (`print`) und meldet Fehler als `CommandError`. Der Kern
schreibt danach fest, bei `args.dry_run` (wenn das Modul diese Option anbietet) rollt er
zurück. `owner=True`: als Tabelleneigentümerin, z. B. weil gesperrte Tabellen betroffen sind.
"""

import argparse
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from ..config import Settings

CommandFn = Callable[[AsyncSession, Settings, argparse.Namespace], Awaitable[None]]


class CommandError(Exception):
    """Verständliche Fehlermeldung eines Modulbefehls (ohne Stacktrace ausgegeben)."""


@dataclass(frozen=True)
class CommandDef:
    module: str
    name: str  # z. B. "remove-test-order"
    help: str
    fn: CommandFn
    configure: Callable[[argparse.ArgumentParser], None] | None = None
    owner: bool = False


COMMANDS: dict[str, CommandDef] = {}  # "<modul> <name>" → Befehl


def register_command(definition: CommandDef) -> None:
    COMMANDS[f"{definition.module} {definition.name}"] = definition
