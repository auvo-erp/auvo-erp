"""Vordruck USt 1 A als Daten: Zeilen, Kennzahlen, Steuersätze und Summen.

Quelle: BMF-Schreiben vom 18.12.2026, III C 3 - S 7344/00039/008/033, „Muster der Vordrucke im
Umsatzsteuer-Voranmeldungs- und -Vorauszahlungsverfahren für das Kalenderjahr 2027“.
"""

from dataclasses import dataclass
from decimal import Decimal

SECTIONS = {
    "A": "Steuerpflichtige Lieferungen, sonstige Leistungen und unentgeltliche Wertabgaben",
    "B": "Steuerfreie Lieferungen, sonstige Leistungen und unentgeltliche Wertabgaben",
    "C": "Innergemeinschaftliche Erwerbe",
    "D": "Leistungsempfänger als Steuerschuldner (§ 13b UStG)",
    "E": "Ergänzende Angaben zu Umsätzen",
    "F": "Abziehbare Vorsteuerbeträge und Berichtigung des Vorsteuerabzugs",
    "G": "Andere Steuerbeträge",
    "H": "Vorauszahlung/Überschuss",
    "I": "Ergänzende Angaben zu Minderungen nach § 17 UStG",
}


@dataclass(frozen=True)
class Line:
    number: int
    label: str
    section: str
    base: str | None = None  # Kennzahl der Bemessungsgrundlage (volle Euro)
    tax: str | None = None  # Kennzahl der Steuer (mit Cent)
    rate: Decimal | None = None  # Steuer rechnet ELSTER aus der Bemessungsgrundlage
    total: dict[int, int] | None = None  # Summe aus Zeilen mit Vorzeichen


@dataclass(frozen=True)
class Form:
    year: int
    source: str
    lines: tuple[Line, ...]
    payment: int  # Zeile der verbleibenden Vorauszahlung (Kennzahl 83)

    def line_of(self, kz: str) -> Line | None:
        return next((ln for ln in self.lines if kz in (ln.base, ln.tax)), None)


_19, _7, _0 = Decimal(19), Decimal(7), Decimal(0)
# Zeilen, deren Steuer in die Umsatzsteuer (Zeile 37) eingeht
_OUTPUT = (13, 14, 15, 16, 18, 25, 26, 27, 28, 29, 30, 31, 32)

FORM_2027 = Form(
    year=2027,
    source="BMF, Vordruckmuster USt 1 A 2027 (Schreiben vom 18.12.2026, "
    "III C 3 - S 7344/00039/008/033)",
    payment=50,
    lines=(
        Line(13, "Umsätze zum Steuersatz von 19 %", "A", base="81", rate=_19),
        Line(14, "Umsätze zum Steuersatz von 7 %", "A", base="86", rate=_7),
        Line(15, "Umsätze zum Steuersatz von 0 % (Photovoltaik)", "A", base="87", rate=_0),
        Line(16, "Umsätze zu anderen Steuersätzen", "A", base="35", tax="36"),
        Line(17, "Land- und Forstwirtschaft (§ 24 UStG): Lieferungen in die EU", "A", base="77"),
        Line(18, "Land- und Forstwirtschaft (§ 24 UStG): Umsätze mit Steuer", "A", "76", "80"),
        Line(19, "Innergemeinschaftliche Lieferungen an Abnehmer mit USt-IdNr.", "B", base="41"),
        Line(20, "Neue Fahrzeuge an Abnehmer in der EU ohne USt-IdNr.", "B", base="44"),
        Line(21, "Neue Fahrzeuge außerhalb eines Unternehmens (§ 2a UStG)", "B", base="49"),
        Line(22, "Weitere steuerfreie Umsätze mit Vorsteuerabzug (z. B. Ausfuhr)", "B", base="43"),
        Line(
            23,
            "Steuerfreie Umsätze ohne Vorsteuerabzug (§ 4 Nr. 8 bis 29, Kleinunternehmer § 19)",
            "B",
            base="48",
        ),
        Line(24, "Steuerfreie Erwerbe aus der EU (§§ 4b, 25c UStG)", "C", base="91"),
        Line(25, "Erwerbe aus der EU zum Steuersatz von 19 %", "C", base="89", rate=_19),
        Line(26, "Erwerbe aus der EU zum Steuersatz von 7 %", "C", base="93", rate=_7),
        Line(27, "Erwerbe aus der EU zum Steuersatz von 0 %", "C", base="90", rate=_0),
        Line(28, "Erwerbe aus der EU zu anderen Steuersätzen", "C", base="95", tax="98"),
        Line(29, "Neue Fahrzeuge von Lieferern in der EU ohne USt-IdNr.", "C", "94", "96"),
        Line(
            30,
            "Sonstige Leistungen von Unternehmen aus der EU (§ 13b Abs. 1 UStG)",
            "D",
            base="46",
            tax="47",
        ),
        Line(31, "Umsätze nach dem Grunderwerbsteuergesetz", "D", base="73", tax="74"),
        Line(
            32,
            "Andere Leistungen nach § 13b Abs. 2 UStG (z. B. Unternehmen außerhalb der EU)",
            "D",
            base="84",
            tax="85",
        ),
        Line(33, "Dreiecksgeschäfte des ersten Abnehmers (§ 25b UStG)", "E", base="42"),
        Line(34, "Umsätze, für die der Kunde die Steuer schuldet (§ 13b)", "E", base="60"),
        Line(35, "Sonstige Leistungen an Unternehmen in der EU (§ 18b)", "E", base="21"),
        Line(36, "Übrige nicht steuerbare Umsätze (Ort nicht im Inland)", "E", base="45"),
        Line(37, "Umsatzsteuer", "E", total=dict.fromkeys(_OUTPUT, 1)),
        Line(38, "Vorsteuer aus Rechnungen von anderen Unternehmern", "F", tax="66"),
        Line(39, "Vorsteuer aus Erwerben von Gegenständen aus der EU", "F", tax="61"),
        Line(40, "Entstandene Einfuhrumsatzsteuer", "F", tax="62"),
        Line(41, "Vorsteuer aus Leistungen im Sinne des § 13b UStG", "F", tax="67"),
        Line(42, "Vorsteuer nach Durchschnittssätzen (§ 23a UStG)", "F", tax="63"),
        Line(43, "Vorsteuer für Lieferungen neuer Fahrzeuge in die EU", "F", tax="59"),
        Line(44, "Berichtigung des Vorsteuerabzugs (§ 15a UStG)", "F", tax="64"),
        Line(45, "Verbleibender Betrag", "F", total={37: 1} | dict.fromkeys(range(38, 45), -1)),
        Line(46, "Steuer wegen Wechsel der Besteuerungsform und Nachsteuer", "G", tax="65"),
        Line(47, "Unrichtig oder unberechtigt ausgewiesene Steuer (§ 14c UStG)", "G", tax="69"),
        Line(48, "Umsatzsteuer-Vorauszahlung/Überschuss", "H", total={45: 1, 46: 1, 47: 1}),
        Line(49, "Abzug der festgesetzten Sondervorauszahlung", "H", tax="39"),
        Line(
            50,
            "Verbleibende Umsatzsteuer-Vorauszahlung (Überschuss mit Minus)",
            "H",
            tax="83",
            total={48: 1, 49: -1},
        ),
        Line(51, "Minderung der Bemessungsgrundlage (Forderungsausfall)", "I", base="50"),
        Line(52, "Minderung der abziehbaren Vorsteuer (nicht bezahlt)", "I", tax="37"),
    ),
)
FORMS = {2027: FORM_2027}


def form_for(year: int) -> Form:
    """Vordruck des Jahres, sonst der nächstliegende (die Prüfung „formular“ meldet es)."""
    return FORMS.get(year) or FORMS[min(FORMS, key=lambda y: (abs(y - year), -y))]
