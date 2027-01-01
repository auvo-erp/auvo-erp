"""Zelltexte in Werte umwandeln: Zahlen, Ja/Nein, Datum, Auswahl. ValueError mit deutschem Text."""

import re
from collections.abc import Iterable
from datetime import date, datetime
from decimal import Decimal

from .registry import ImportColumn

_UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})
YES = {"ja", "j", "yes", "y", "x", "1", "wahr", "true"}
NO = {"nein", "n", "no", "0", "falsch", "false"}
_THOUSANDS = re.compile(r"[1-9]\d{0,2}\.\d{3}")  # 1.234 – oder 1,234 mit Punkt geschrieben


def normalize(text: str) -> str:
    """Vergleichsform für Überschriften und Auswahlwerte: nur Buchstaben und Ziffern."""
    return re.sub(r"[^a-z0-9]", "", text.casefold().translate(_UMLAUTS))


def _bare(text: str) -> str:
    return re.sub(r"(?i)[\s\u00a0\u202f']|€|eur|%", "", text)


def point_is_decimal(texts: Iterable[str]) -> bool | None:
    """Bedeutet ein einzelner Punkt in dieser Spalte Dezimaltrennung? None: nicht zu erkennen."""
    for text in texts:
        raw = _bare(text).lstrip("+-")
        if "," in raw:
            return raw.rfind(".") > raw.rfind(",")
        if raw.count(".") > 1:
            return False
        if raw.count(".") == 1 and not _THOUSANDS.fullmatch(raw):
            return True
    return None


def decimal(text: str, point_decimal: bool | None = None) -> Decimal:
    raw = _bare(text)
    sign = "-" if raw.startswith(("-", "−")) else ""
    raw = raw.lstrip("+-−")
    if not re.fullmatch(r"\d[\d.,]*|[.,]\d+", raw):
        raise ValueError(f"„{text}“ ist keine Zahl")
    comma, point = raw.rfind(","), raw.rfind(".")
    if comma >= 0 and point >= 0:
        thousands, separator = (".", ",") if comma > point else (",", ".")
        raw = raw.replace(thousands, "").replace(separator, ".")
    elif comma >= 0:
        raw = raw.replace(",", ".")
    elif raw.count(".") > 1:
        if not re.fullmatch(r"\d{1,3}(\.\d{3})+", raw):
            raise ValueError(f"„{text}“ ist keine Zahl")
        raw = raw.replace(".", "")
    elif _THOUSANDS.fullmatch(raw) and point_decimal is not True:
        if point_decimal is None:
            whole = raw.replace(".", "")
            raise ValueError(
                f"„{text}“ ist nicht eindeutig: bitte als {whole},00 oder "
                f"{raw.replace('.', ',')} schreiben"
            )
        raw = raw.replace(".", "")
    if raw.count(".") > 1:
        raise ValueError(f"„{text}“ ist keine Zahl")
    return Decimal(sign + raw)


def integer(text: str) -> int:
    raw = re.sub(r"(?i)\s*tagen?$|\s*tage$|\s*tag$", "", text.strip())
    if not re.fullmatch(r"[+-]?\d{1,12}([.,]0+)?", raw):
        raise ValueError(f"„{text}“ ist keine ganze Zahl")
    return int(re.split(r"[.,]", raw)[0])


def boolean(text: str) -> bool:
    raw = normalize(text)
    if raw in YES:
        return True
    if raw in NO or not raw:  # „-“
        return False
    raise ValueError(f"„{text}“: Ja oder Nein erwartet")


def _moment(text: str, formats: tuple[str, ...], what: str) -> datetime:
    for fmt in formats:
        try:
            value = datetime.strptime(text.strip(), fmt)
        except ValueError:
            continue
        if value.year >= 1900:
            return value
    raise ValueError(f"„{text}“ ist kein {what}")


def day(text: str) -> date:
    formats = ("%Y-%m-%d", "%d.%m.%Y", "%d.%m.%y")
    return _moment(text, formats, "Datum (TT.MM.JJJJ)").date()


def moment(text: str) -> datetime:
    formats = tuple(
        f"{d}{t}"
        for d in ("%Y-%m-%d", "%d.%m.%Y", "%d.%m.%y")
        for t in (" %H:%M", " %H:%M:%S", "T%H:%M", "T%H:%M:%S", "")
    )
    return _moment(text, formats, "Datum mit Uhrzeit (TT.MM.JJJJ HH:MM)")


def choice(text: str, column: ImportColumn) -> str:
    wanted = normalize(text)
    for value, names in column.choices.items():
        if text.strip() == value or wanted and wanted in {normalize(n) for n in names}:
            return value
    allowed = [names[0] if names else value for value, names in column.choices.items()]
    more = " …" if len(allowed) > 12 else ""
    raise ValueError(f"„{text}“ ist unbekannt (erlaubt: {', '.join(allowed[:12])}{more})")


def many(text: str) -> list[str]:
    parts = [" ".join(p.split()) for p in re.split(r"[,;|\n]", text)]
    return list(dict.fromkeys(p for p in parts if p))


def convert(column: ImportColumn, text: str, point_decimal: bool | None = None):
    match column.type:
        case "decimal":
            return decimal(text, point_decimal)
        case "integer":
            return integer(text)
        case "boolean":
            return boolean(text)
        case "date":
            return day(text).isoformat()
        case "datetime":
            return moment(text).isoformat(timespec="minutes")
        case "choice":
            return choice(text, column)
        case "list":
            parts = many(text)
            return [choice(p, column) for p in parts] if column.choices else parts
        case "longtext":
            return text
        case _:
            return " ".join(text.split())
