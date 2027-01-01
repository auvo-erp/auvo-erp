"""Prüfung der Werte eigener Felder.

Jeder Feldtyp hat eine Umwandlungsfunktion: Sie prüft einen Eingabewert gegen die
Felddefinition und liefert die Form, in der er in `custom` (JSONB) gespeichert wird.
Fehlertexte sind deutsch und werden mit dem Pfad zum Feld (`custom.<schlüssel>`)
als 422 gemeldet, damit das Frontend sie direkt am Feld anzeigt.
"""

import re
from collections.abc import Callable, Iterable, Sequence
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from email_validator import EmailNotValidError, validate_email
from fastapi.exceptions import RequestValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import FieldDefinition

# Datum mit Uhrzeit ohne Zeitzone wird als deutsche Ortszeit verstanden
LOCAL_TZ = ZoneInfo("Europe/Berlin")

DEFAULT_MAX_LENGTH = {"text": 255, "textarea": 5000}
DEFAULT_DECIMALS = {"decimal": 2, "currency": 2, "percent": 2}
NUMBER_TYPES = ("integer", "decimal", "currency", "percent")
OPTION_TYPES = ("select", "multiselect")
SEARCHABLE_TYPES = ("text", "textarea", "email", "phone", "url")

_PHONE_RE = re.compile(r"^\+?[0-9 ()/.\-]+$")
_INT_RE = re.compile(r"^[+-]?\d+$")


def raise_errors(errors: Sequence[tuple[tuple, str]]) -> None:
    """Sammelfehler als 422 im gleichen Format wie die Pydantic-Prüfung melden."""
    if errors:
        raise RequestValidationError(
            [{"type": "value_error", "loc": loc, "msg": msg, "input": None} for loc, msg in errors]
        )


def _empty(value: Any) -> bool:
    return value is None or value == "" or value == []


# ---------- Umwandlung je Feldtyp ----------


def _text(d: FieldDefinition, v: Any, _current: Any) -> str | None:
    if not isinstance(v, str):
        raise ValueError("Text erwartet")
    v = v.strip()
    if not v:
        return None
    if d.field_type == "text" and "\n" in v:
        raise ValueError("Nur eine Zeile erlaubt")
    limit = d.config.get("max_length") or DEFAULT_MAX_LENGTH[d.field_type]
    if len(v) > limit:
        raise ValueError(f"Höchstens {limit} Zeichen")
    pattern = d.config.get("pattern")
    if pattern and not re.fullmatch(pattern, v):
        raise ValueError(d.config.get("pattern_hint") or "Entspricht nicht dem vorgegebenen Muster")
    return v


def _check_range(d: FieldDefinition, number: Decimal) -> None:
    lo, hi = d.config.get("min"), d.config.get("max")
    if lo is not None and number < Decimal(str(lo)):
        raise ValueError(f"Wert muss mindestens {_fmt(lo)} sein")
    if hi is not None and number > Decimal(str(hi)):
        raise ValueError(f"Wert darf höchstens {_fmt(hi)} sein")


def _fmt(n: Any) -> str:
    return str(n).replace(".", ",")


def _integer(d: FieldDefinition, v: Any, _current: Any) -> int:
    if isinstance(v, bool):
        raise ValueError("Ganze Zahl erwartet")
    if isinstance(v, str) and _INT_RE.match(v.strip()):
        v = int(v.strip())
    elif isinstance(v, float) and v.is_integer():
        v = int(v)
    if not isinstance(v, int):
        raise ValueError("Ganze Zahl erwartet")
    _check_range(d, Decimal(v))
    return v


def _decimal(d: FieldDefinition, v: Any, _current: Any) -> str:
    if isinstance(v, bool) or not isinstance(v, int | float | str):
        raise ValueError("Zahl erwartet")
    raw = str(v).strip().replace(" ", "")
    if isinstance(v, str) and "," in raw:
        # deutsche Schreibweise: 1.234,50
        raw = raw.replace(".", "").replace(",", ".")
    try:
        number = Decimal(raw)
    except InvalidOperation:
        raise ValueError("Zahl erwartet") from None
    if not number.is_finite():
        raise ValueError("Zahl erwartet")
    decimals = d.config.get("decimals", DEFAULT_DECIMALS[d.field_type])
    if -number.normalize().as_tuple().exponent > decimals:
        raise ValueError(
            "Keine Nachkommastellen erlaubt"
            if decimals == 0
            else f"Höchstens {decimals} Nachkommastellen"
        )
    _check_range(d, number)
    return f"{number:.{decimals}f}"


def _date(_d: FieldDefinition, v: Any, _current: Any) -> str:
    try:
        return date.fromisoformat(str(v).strip()).isoformat()
    except ValueError:
        raise ValueError("Datum erwartet (JJJJ-MM-TT)") from None


def _datetime(_d: FieldDefinition, v: Any, _current: Any) -> str:
    try:
        value = datetime.fromisoformat(str(v).strip())
    except ValueError:
        raise ValueError("Datum mit Uhrzeit erwartet") from None
    if value.tzinfo is None:
        value = value.replace(tzinfo=LOCAL_TZ)
    return value.isoformat(timespec="minutes")


def _boolean(_d: FieldDefinition, v: Any, _current: Any) -> bool:
    if not isinstance(v, bool):
        raise ValueError("Ja oder Nein erwartet")
    return v


def _option_keys(d: FieldDefinition, allowed_archived: Iterable[str]) -> set[str]:
    keep = set(allowed_archived)
    return {
        o["key"] for o in d.config.get("options", []) if not o.get("archived") or o["key"] in keep
    }


def _select(d: FieldDefinition, v: Any, current: Any) -> str:
    # Archivierte Optionen bleiben gültig, wenn sie schon gespeichert sind
    if not isinstance(v, str) or v not in _option_keys(d, [current] if current else []):
        raise ValueError("Ungültige Auswahl")
    return v


def _multiselect(d: FieldDefinition, v: Any, current: Any) -> list[str] | None:
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        raise ValueError("Liste von Optionen erwartet")
    allowed = _option_keys(d, current if isinstance(current, list) else [])
    result: list[str] = []
    for x in v:
        if x not in allowed:
            raise ValueError(f"Ungültige Auswahl: {x}")
        if x not in result:
            result.append(x)
    return result or None


def _email(_d: FieldDefinition, v: Any, _current: Any) -> str | None:
    if not isinstance(v, str):
        raise ValueError("E-Mail-Adresse erwartet")
    v = v.strip()
    if not v:
        return None
    try:
        return validate_email(v, check_deliverability=False).normalized
    except EmailNotValidError:
        raise ValueError("Keine gültige E-Mail-Adresse") from None


def _phone(_d: FieldDefinition, v: Any, _current: Any) -> str | None:
    if not isinstance(v, str):
        raise ValueError("Telefonnummer erwartet")
    v = " ".join(v.split())
    if not v:
        return None
    if len(v) > 50 or not _PHONE_RE.match(v) or sum(c.isdigit() for c in v) < 3:
        raise ValueError("Keine gültige Telefonnummer")
    return v


def web_address(v: str, max_length: int = 500) -> str | None:
    """Internetadresse prüfen und ergänzen (ohne Angabe https://), leer → None. Nur http und
    https: die Oberfläche macht daraus Links, `javascript:` und Ähnliches wäre dort gefährlich."""
    v = v.strip()
    if not v:
        return None
    if "://" not in v:
        v = f"https://{v}"
    try:
        parts = urlsplit(v)
    except ValueError as exc:
        raise ValueError("Keine gültige Internetadresse") from exc
    if (
        parts.scheme not in ("http", "https")
        or "." not in parts.netloc
        or re.search(r"[\s\x00-\x1f]", v)
    ):
        raise ValueError("Keine gültige Internetadresse (http:// oder https://)")
    if len(v) > max_length:
        raise ValueError(f"Höchstens {max_length} Zeichen")
    return v


def _url(_d: FieldDefinition, v: Any, _current: Any) -> str | None:
    if not isinstance(v, str):
        raise ValueError("Internetadresse erwartet")
    return web_address(v)


CONVERTERS: dict[str, Callable[[FieldDefinition, Any, Any], Any]] = {
    "text": _text,
    "textarea": _text,
    "integer": _integer,
    "decimal": _decimal,
    "currency": _decimal,
    "percent": _decimal,
    "date": _date,
    "datetime": _datetime,
    "boolean": _boolean,
    "select": _select,
    "multiselect": _multiselect,
    "email": _email,
    "phone": _phone,
    "url": _url,
}


def convert(d: FieldDefinition, value: Any, current: Any = None) -> Any:
    """Einen Wert prüfen und in die Speicherform bringen. Leer ergibt None."""
    if _empty(value):
        return None
    return CONVERTERS[d.field_type](d, value, current)


# ---------- Werte eines Objekts ----------


async def load_definitions(session: AsyncSession, entity: str) -> list[FieldDefinition]:
    """Alle Definitionen eines Objekts, auch archivierte (für die Fehlermeldung)."""
    return list(
        await session.scalars(select(FieldDefinition).where(FieldDefinition.entity == entity))
    )


def check_custom(
    definitions: Iterable[FieldDefinition],
    data: dict[str, Any] | None,
    current: dict[str, Any] | None,
    *,
    creating: bool,
    loc: tuple,
    errors: list[tuple[tuple, str]],
) -> dict[str, Any]:
    """Eingaben für `custom` prüfen und das neue `custom` liefern.

    - Je Schlüssel wird übernommen; `null` (oder leer) entfernt einen Wert.
    - Unbekannte und archivierte Schlüssel sind Fehler.
    - Pflichtfelder: beim Anlegen nötig (sonst Standardwert), danach nicht leerbar.
      Bestehende Datensätze ohne Wert bleiben gültig, bis das Feld gefüllt wird.
    - Werte archivierter Felder bleiben in `current` erhalten.

    Fehler werden an `errors` angehängt; der Aufrufer meldet sie gesammelt.
    """
    data = data or {}
    current = current or {}
    active = {d.key: d for d in definitions if d.archived_at is None}
    archived = {d.key for d in definitions if d.archived_at is not None}
    result = dict(current)

    for key, value in data.items():
        if key in archived:
            errors.append(((*loc, key), "Feld ist archiviert"))
            continue
        d = active.get(key)
        if d is None:
            errors.append(((*loc, key), "Unbekanntes Feld"))
            continue
        try:
            normalized = convert(d, value, current.get(key))
        except ValueError as exc:
            errors.append(((*loc, key), str(exc)))
            continue
        if normalized is None:
            if d.required and not (creating and d.default_value is not None):
                errors.append(((*loc, key), "Pflichtfeld"))
            result.pop(key, None)
        else:
            result[key] = normalized

    if creating:
        for key, d in active.items():
            if key in result or any(e[0] == (*loc, key) for e in errors):
                continue
            if d.default_value is not None:
                result[key] = d.default_value
            elif d.required:
                errors.append(((*loc, key), "Pflichtfeld"))

    return result
