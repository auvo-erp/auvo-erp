"""IBAN und BIC prüfen und formatieren (Kundenstamm, Firmendaten, GiroCode, Module)."""

import re

_BIC_RE = re.compile(r"^[A-Z]{6}[A-Z0-9]{2}([A-Z0-9]{3})?$")


def normalize_iban(iban: str) -> str:
    """Ohne Leerzeichen, in Großbuchstaben."""
    return re.sub(r"\s", "", iban or "").upper()


def iban_valid(iban: str) -> bool:
    """IBAN-Prüfziffer (ISO 13616, Modulo 97)."""
    iban = normalize_iban(iban)
    if not (15 <= len(iban) <= 34) or not iban[:2].isalpha() or not iban[2:4].isdigit():
        return False
    if not iban.isalnum() or (iban.startswith("DE") and len(iban) != 22):
        return False
    digits = "".join(str(int(c, 36)) for c in iban[4:] + iban[:4])
    return int(digits) % 97 == 1


def format_iban(iban: str) -> str:
    """In Vierergruppen, wie auf Belegen üblich: DE02 1203 0000 0000 2020 51."""
    iban = normalize_iban(iban)
    return " ".join(iban[i : i + 4] for i in range(0, len(iban), 4))


def normalize_bic(bic: str | None) -> str | None:
    bic = re.sub(r"\s", "", bic or "").upper()
    return bic or None


def bic_valid(bic: str) -> bool:
    return bool(_BIC_RE.match(bic))
