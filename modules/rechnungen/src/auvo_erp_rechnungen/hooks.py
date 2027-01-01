"""Haken beim Festschreiben für andere Module (seit 0.8), z. B. E-Rechnung.

Ein Modul meldet sich in `register()` mit `public.register_seal_hook("<id>", hook)` an. Der Haken
greift nur in Mandanten, in denen das Modul aktiv ist:

1. `check(..., full=False)` vor der Vergabe der Nummer: Fehler brechen das Festschreiben ab
   (422, nichts wird vergeben). Mit `full=True` prüft „E-Rechnung prüfen“ einen Entwurf
   gründlich (z. B. XML erzeugen und validieren); dann ist `invoice.number` None.
2. `seal(...)` nach Nummer und PDF: liefert ggf. ein ersetztes PDF (z. B. mit eingebettetem
   XML) und weitere Dateien (z. B. XRechnung, Prüfbericht). `SealRefused` bricht ab; die
   Transaktion wird zurückgerollt, auch die Nummer.

Alles läuft in der Transaktion des Festschreibens; Haken speichern nicht selbst (kein commit).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from sqlalchemy.ext.asyncio import AsyncSession

if TYPE_CHECKING:
    from .public import InvoiceInfo


@dataclass(frozen=True)
class CheckResult:
    """Ergebnis einer Prüfung; Texte auf Deutsch für die Oberfläche."""

    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    # kurze Zusammenfassung, z. B. „ZUGFeRD 2.5.2 (EN 16931)“; None = nichts zu tun
    summary: str | None = None


@dataclass(frozen=True)
class SealFile:
    """Datei, die mit der Rechnung aufbewahrt wird (unveränderbar, mit Prüfsumme)."""

    role: str  # einvoice | report
    label: str  # z. B. „XRechnung (XML)“
    filename: str
    content_type: str
    data: bytes
    send: bool = False  # beim Versand per Mail anhängen


@dataclass(frozen=True)
class SealOutcome:
    pdf: bytes | None = None  # ersetztes PDF; None = unverändert
    files: tuple[SealFile, ...] = ()


class SealRefused(ValueError):
    """Festschreiben abbrechen; Text auf Deutsch für die Oberfläche."""


class SealHook(Protocol):
    async def check(
        self, session: AsyncSession, settings, invoice: "InvoiceInfo", *, full: bool
    ) -> CheckResult: ...

    async def seal(
        self, session: AsyncSession, settings, invoice: "InvoiceInfo", pdf: bytes
    ) -> SealOutcome: ...


_HOOKS: dict[str, SealHook] = {}


def register_seal_hook(module_id: str, hook: SealHook) -> None:
    """Haken anmelden (erneut mit derselben ID: ersetzt den bisherigen)."""
    _HOOKS[module_id] = hook


def unregister_seal_hook(module_id: str) -> None:
    _HOOKS.pop(module_id, None)


async def active_hooks(session: AsyncSession) -> Sequence[tuple[str, SealHook]]:
    """Angemeldete Haken der Module, die im Mandanten der Sitzung aktiv sind."""
    from auvo_erp import core_api

    return [
        (mid, hook)
        for mid, hook in sorted(_HOOKS.items())
        if await core_api.module_active(session, mid)
    ]
