"""Hilfen für den Abgleich ohne Datenbank: IBAN, Rechnungsnummern im Verwendungszweck, Namen,
Hinweise auf Skonto. Übertragen aus dem Dolibarr-Modul AuVo Bankimport."""

import re
import unicodedata

_NOT_ALNUM = re.compile(r"[^A-Za-z0-9]")


def normalize_iban(iban: str) -> str:
    """Großbuchstaben, ohne Leerzeichen und Satzzeichen."""
    return _NOT_ALNUM.sub("", iban or "").upper()


def iban_valid(iban: str) -> bool:
    """Prüfziffer nach ISO 13616 (Modulo 97)."""
    iban = normalize_iban(iban)
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{10,30}", iban):
        return False
    digits = "".join(str(int(c, 36)) for c in iban[4:] + iban[:4])
    return int(digits) % 97 == 1


def format_iban(iban: str) -> str:
    iban = normalize_iban(iban)
    return " ".join(iban[i : i + 4] for i in range(0, len(iban), 4))


def normalize_ref(ref: str) -> str:
    return _NOT_ALNUM.sub("", ref or "").upper()


def text_names_ref(remittance: str, ref: str) -> bool:
    """Nennt der Verwendungszweck diese Nummer? Punkte und Striche zwischen Ziffern zählen
    nicht („Rechnung 2.606.009“ nennt 2606009, „R2026-00010“ nennt R202600010), aber die
    Nummer muss für sich stehen: R2026001 steht nicht in R20260019. Nummern unter 5 Zeichen oder
    ohne Ziffer werden nie gefunden."""
    ref = normalize_ref(ref)
    if len(ref) < 5 or not re.search(r"\d", ref):
        return False
    text = (remittance or "").upper()
    text = re.sub(r"(?<=[0-9])[.\-](?=[0-9])", "", text)
    text = re.sub(r"(?<=[A-Z0-9])[.\-/](?=[A-Z0-9])", "", text)
    return re.search(rf"(?<![A-Z0-9]){re.escape(ref)}(?![A-Z0-9])", text) is not None


_UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})


def name_key(name: str) -> str:
    """Vergleichbarer Schlüssel eines Namens: klein, nur Buchstaben und Ziffern, Wörter
    sortiert; „Erika Mustermann“, „MUSTERMANN, ERIKA“ und „Mustermann Erika“ ergeben denselben.
    Umlaute ausgeschrieben (Banken senden oft „Mueller“). Leer, wenn der Name zu kurz ist, um als
    Hinweis zu taugen."""
    name = (name or "").strip().lower().translate(_UMLAUTS)
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    words = sorted(w for w in re.split(r"[^a-z0-9]+", name) if w)
    key = " ".join(words)
    return key if len(key.replace(" ", "")) >= 5 else ""


_SKONTO = re.compile(r"skonto|abzgl|abzüglich|abzueglich", re.IGNORECASE)


def mentions_skonto(text: str) -> bool:
    """Weist der Verwendungszweck auf einen Abzug hin („Skonto“, „abzgl.“)?"""
    return _SKONTO.search(text or "") is not None
