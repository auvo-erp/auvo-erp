"""Belege ohne deutsche Umsatzsteuer (seit 0.96): Steuerfall, Pflichttext und Pflichtangaben.
Ohne Datenbank, für Module über `core_api`.

Der Steuerfall gilt für den ganzen Beleg. Der Preis der Position bleibt brutto mit ihrem Satz
gespeichert, berechnet wird ohne die Steuer (`compute_totals(…, tax_case=…)`); so lässt sich der
Fall jederzeit wieder ändern. Bei EU und Drittland zählt je Position, ob sie Ware oder Leistung
ist (`is_service`). Kleinunternehmer haben keinen Steuerfall, für sie gilt § 19 UStG.
"""

import re
from collections.abc import Iterable
from typing import Literal, Protocol

TaxCase = Literal["eu", "export", "reverse", "exempt"]
TAX_CASES: dict[str, str] = {
    "eu": "Unternehmen in der EU",
    "export": "Drittland (außerhalb der EU)",
    "reverse": "Kunde schuldet die Steuer (§ 13b UStG)",
    "exempt": "steuerfrei aus anderem Grund",
}
# Fälle, bei denen Ware und Leistung verschieden behandelt werden
BY_SUPPLY = ("eu", "export")

EU_COUNTRIES = frozenset(
    "AT BE BG CY CZ DE DK EE ES FI FR GR HR HU IE IT LT LU LV MT NL PL PT RO SE SI SK".split()
)
# Länderkennungen der USt-IdNr. anderer Mitgliedstaaten (EL: Griechenland, XI: Nordirland)
EU_VAT_PREFIXES = (EU_COUNTRIES - {"DE", "GR"}) | {"EL", "XI"}

# (Steuerfall, Leistung) → Text auf dem Beleg und in der E-Rechnung
TAX_CASE_REASONS: dict[tuple[str, bool], str] = {
    ("eu", False): "Steuerfreie innergemeinschaftliche Lieferung "
    "(§ 4 Nr. 1 Buchst. b i. V. m. § 6a UStG)",
    ("eu", True): "Steuerschuldnerschaft des Leistungsempfängers "
    "(Reverse Charge, Art. 196 MwStSystRL)",
    ("export", False): "Steuerfreie Ausfuhrlieferung (§ 4 Nr. 1 Buchst. a i. V. m. § 6 UStG)",
    ("export", True): "Nicht im Inland steuerbare Leistung (§ 3a Abs. 2 UStG)",
    ("reverse", False): "Steuerschuldnerschaft des Leistungsempfängers (§ 13b UStG)",
    ("reverse", True): "Steuerschuldnerschaft des Leistungsempfängers (§ 13b UStG)",
}


class _Line(Protocol):
    kind: str
    is_service: bool


class _Address(Protocol):
    country: str


class _Party(Protocol):
    kind: str
    vat_id: str | None

    def address(self, kind: str = "billing") -> _Address | None: ...


def tax_case_reason(case: str, service: bool, reason: str | None = None) -> str:
    """Grund, warum keine Umsatzsteuer berechnet wird."""
    if case == "exempt":
        return (reason or "").strip() or "Umsatzsteuerfrei"
    return TAX_CASE_REASONS[case, service]


def _supplies(lines: Iterable[_Line]) -> list[bool]:
    return sorted({bool(ln.is_service) for ln in lines if ln.kind in ("item", "free")})


def tax_case_note(
    case: str | None,
    lines: Iterable[_Line],
    reason: str | None,
    vat_id: str | None,
    own_vat_id: str | None,
) -> str:
    """Hinweis für den Beleg, bei EU und § 13b mit beiden USt-IdNrn. (§ 14a UStG); leer ohne
    Steuerfall."""
    if not case:
        return ""
    supplies = _supplies(lines) if case in BY_SUPPLY else [False]
    texts = [tax_case_reason(case, s, reason) for s in supplies]
    if len(texts) == 2:
        texts = [f"Waren: {texts[0]}", f"Leistungen: {texts[1]}"]
    if case in ("eu", "reverse"):
        ids = [("Ihre USt-IdNr.", vat_id), ("Unsere USt-IdNr.", own_vat_id)]
        if found := ", ".join(f"{label}: {v}" for label, v in ids if v):
            texts.append(found)
    return "\n".join(texts)


def eu_vat_id(value: str | None) -> bool:
    """USt-IdNr. eines anderen Mitgliedstaats (nur der Aufbau, keine Abfrage)."""
    v = re.sub(r"[\s.\-]", "", value or "").upper()
    return bool(re.fullmatch(r"[A-Z]{2}[0-9A-Z+*]{2,13}", v)) and v[:2] in EU_VAT_PREFIXES


def party_country(party: _Party | None) -> str:
    address = party.address() if party else None
    return ((address.country if address else None) or "DE").upper()


def tax_case_errors(
    case: str | None,
    lines: Iterable[_Line],
    reason: str | None,
    party: _Party | None,
    own_vat_id: str | None,
) -> list[str]:
    """Was vor dem Festschreiben fehlt oder nicht zusammenpasst. Leer = alles da."""
    if not case or party is None:
        return []
    errors = []
    country = party_country(party)
    if case == "eu":
        if not (own_vat_id or "").strip():
            errors.append("Eigene USt-IdNr. fehlt (System → Firmendaten)")
        if not party.vat_id:
            errors.append(
                "USt-IdNr. des Kunden fehlt; ohne sie ist die Rechnung mit Umsatzsteuer zu stellen"
            )
        elif not eu_vat_id(party.vat_id):
            errors.append(f"USt-IdNr. {party.vat_id} gehört nicht zu einem anderen EU-Land")
        if country == "DE":
            errors.append("Rechnungsanschrift des Kunden liegt in Deutschland")
    elif case == "export" and country in EU_COUNTRIES:
        errors.append("Rechnungsanschrift des Kunden liegt nicht außerhalb der EU")
    elif case == "reverse" and party.kind == "person":
        errors.append(
            "§ 13b UStG gilt nur für Unternehmen, der Kunde ist als Privatperson angelegt"
        )
    elif case == "exempt" and not (reason or "").strip():
        errors.append("Grund der Steuerbefreiung fehlt")
    return errors
