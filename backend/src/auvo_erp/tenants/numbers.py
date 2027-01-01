"""Nummernkreise mit Format: Kern und Module melden ihre Kreise an, vergeben wird je Mandant.

Format: Text mit Platzhaltern `{jahr}`, `{monat}` und genau einmal `{nr}`, für `nr` optional
mit fester Stellenzahl (`{nr:05}` → 00195). Beispiel `R{jahr}{nr:05}` → R202600195. Der
Zähler läuft über Jahreswechsel weiter, das Jahr ist das der Vergabe (Europe/Berlin).
"""

import re
import string
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .models import NumberRange

TZ = ZoneInfo("Europe/Berlin")
FIELDS = {"jahr", "monat", "nr"}
_NR_SPEC = re.compile(r"^(0\d{1,2})?$")  # leer oder 0 + Stellenzahl, z. B. 05


@dataclass(frozen=True)
class NumberRangeDef:
    key: str  # Kern: z. B. "party"; Module: "<modul>.<name>", z. B. "rechnungen.rechnung"
    label: str
    default_format: str = "{nr}"
    start: int = 1


# Angemeldete Kreise (Kern hier, Module über ModuleContext.add_number_range)
RANGES: dict[str, NumberRangeDef] = {}


def register(definition: NumberRangeDef) -> None:
    validate_format(definition.default_format)
    existing = RANGES.get(definition.key)
    if existing is not None and existing != definition:
        raise ValueError(f"Nummernkreis {definition.key} ist schon anders angemeldet")
    RANGES[definition.key] = definition


def validate_format(fmt: str) -> str:
    """Prüft ein Format, liefert es zurück oder wirft ValueError mit deutscher Meldung."""
    if not fmt or len(fmt) > 50:
        raise ValueError("Format muss 1 bis 50 Zeichen lang sein")
    nr = 0
    try:
        parsed = list(string.Formatter().parse(fmt))
    except ValueError as exc:
        raise ValueError("Geschweifte Klammern nur für Platzhalter wie {nr}") from exc
    for _literal, name, spec, conversion in parsed:
        if name is None:
            continue
        if name not in FIELDS or conversion:
            raise ValueError(f"Unbekannter Platzhalter {{{name}}}: erlaubt sind jahr, monat, nr")
        if name == "nr":
            nr += 1
            if not _NR_SPEC.match(spec or "") or (spec and not 1 <= int(spec) <= 12):
                raise ValueError("Stellenzahl für {nr} nur als 01 bis 012, z. B. {nr:05}")
        elif spec:
            raise ValueError(f"{{{name}}} ohne Stellenangabe verwenden")
    if nr != 1:
        raise ValueError("Das Format braucht genau einmal {nr}")
    return fmt


def format_number(fmt: str, value: int, when: datetime | None = None) -> str:
    when = (when or datetime.now(TZ)).astimezone(TZ)
    return fmt.format(jahr=when.year, monat=f"{when.month:02}", nr=value)


async def _ensure(session: AsyncSession, key: str) -> None:
    """Kreis im aktuellen Mandanten anlegen, falls er fehlt (Module: erste Vergabe)."""
    definition = RANGES.get(key)
    if definition is None:
        raise RuntimeError(f"Nummernkreis '{key}' ist nicht angemeldet")
    await session.execute(
        insert(NumberRange)
        .values(key=key, next_value=definition.start, format=definition.default_format)
        .on_conflict_do_nothing()
    )


async def issue(session: AsyncSession, key: str) -> str:
    """Nächste Nummer vergeben, formatiert. Ohne Commit: ein Rollback gibt sie zurück."""
    await _ensure(session, key)
    row = (
        await session.execute(
            update(NumberRange)
            .where(NumberRange.key == key)
            .values(next_value=NumberRange.next_value + 1, last_issued_at=func.now())
            .returning(NumberRange.next_value - 1, NumberRange.format)
        )
    ).one()
    return format_number(row[1], row[0])


async def get_range(session: AsyncSession, key: str) -> NumberRange:
    await _ensure(session, key)
    return (await session.execute(select(NumberRange).where(NumberRange.key == key))).scalar_one()


def _pattern(fmt: str) -> re.Pattern[str]:
    parts = []
    for literal, name, spec, _ in string.Formatter().parse(fmt):
        parts.append(re.escape(literal))
        if name == "nr":
            parts.append(rf"(?P<nr>\d{{{int(spec or 1)},12}})")
        elif name is not None:
            parts.append(r"\d{4}" if name == "jahr" else r"\d{2}")
    return re.compile("".join(parts))


async def continue_numbers(
    session: AsyncSession, key: str, imported: Iterable[str], existing: Iterable[str]
) -> str | None:
    """Nach übernommenen Nummern weiterzählen (seit 0.92). imported: Nummern aus diesem Import,
    existing: alle vorhandenen des Kreises (samt den übernommenen). Liefert einen Hinweis.

    Solange der Kreis noch nichts vergeben hat, folgen Startwert und Stellenzahl den
    übernommenen Nummern (000075 → 000076). Danach läuft der Zähler nur noch vorwärts.
    """
    imported, existing = list(imported), list(existing)
    if not imported:
        return None
    row = await get_range(session, key)
    label = RANGES[key].label
    pattern = _pattern(row.format)
    plain = all(re.fullmatch(r"\d{1,12}", n) for n in imported)
    zeros = any(n.startswith("0") for n in imported)
    fits = any(pattern.fullmatch(n) for n in imported)
    if row.last_issued_at is None and plain and (zeros or not fits):
        row.format = f"{{nr:0{max(map(len, imported))}}}" if zeros else "{nr}"
        pattern = _pattern(row.format)
    elif not fits:
        return (
            f"{label}: Die übernommenen Nummern passen nicht zum Format {row.format}, neue "
            "Nummern folgen weiter dem Nummernkreis (Firma & Belege → Nummernkreise)"
        )
    last = max(int(m["nr"]) for n in (*imported, *existing) if (m := pattern.fullmatch(n)))
    if row.last_issued_at is None or row.next_value <= last:
        row.next_value = last + 1
    await session.flush()
    return f"{label}: Neue Nummern beginnen bei {format_number(row.format, row.next_value)}"


register(NumberRangeDef("party", "Kundennummern", "{nr}", 10001))
# Partner, die beim Anlegen Lieferant sind, bekommen ihre Nummer hieraus (seit 0.18)
register(NumberRangeDef("supplier", "Lieferantennummern", "{nr}", 100001))


def party_range(is_supplier: bool) -> str:
    """Nummernkreis für einen neuen Partner: Lieferanten (auch wenn zugleich Kunde) aus
    „supplier“, alle anderen aus „party“. Ein späterer Rollenwechsel ändert die Nummer nicht."""
    return "supplier" if is_supplier else "party"
