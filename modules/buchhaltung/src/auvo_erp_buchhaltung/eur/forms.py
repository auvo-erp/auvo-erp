"""Formulare der Anlage EÜR je Steuerjahr: Zeilen und Zuordnung der EÜR-Codes zu den Zeilen.

Übertragen aus dem Dolibarr-Modul AuVo EÜR (`forms/2026.php`), dessen Formular auf der Arbeit
von Michael Plas (Michi91) beruht (GPL-3.0-or-later).

Quelle 2026: BMF, Vordruck „Anlage EÜR 2026“ (BMF-Schreiben vom 01.09.2026,
IV C 6 - S 2142/00024/010/001) und „Anleitung zur Anlage EÜR 2026“ (Version 2.5.1.1,
August 2026).

Die Codes behalten ihre Namen über die Jahre (G_78 ist nach der Zeile 2025 benannt und steht
2026 in Zeile 79). Ein neues Jahr bekommt ein eigenes `Form`; Jahre davor bleiben, damit
abgeschlossene Auswertungen nachvollziehbar sind.
"""

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Literal

Section = Literal["E", "A", "G", "P"]

SECTIONS: dict[Section, str] = {
    "E": "1. Betriebseinnahmen",
    "A": "2. Betriebsausgaben",
    "G": "3. Ermittlung des Gewinns",
    "P": "5. Entnahmen und Einlagen",
}


@dataclass(frozen=True)
class Code:
    """Zeile eines EÜR-Codes. col "nabz": Spalte „nicht abziehbar“; gross: Vorsteuer nicht
    abziehbar (§ 15 Abs. 1a UStG), die Ausgabe zählt brutto; split: abziehbarer Anteil, der
    Rest geht in die Spalte „nicht abziehbar“ (Bewirtung 70 %, die Vorsteuer bleibt ganz
    abziehbar); ku_line: Zeile im Kleinunternehmer-Jahr."""

    line: int | None
    col: Literal["abz", "nabz"] = "abz"
    gross: bool = False
    split: Decimal | None = None
    ku_line: int | None = None


@dataclass(frozen=True)
class Line:
    """Zeile des Vordrucks. manual: nur als Jahreswert von Hand; twocol: zwei Spalten
    (abziehbar / nicht abziehbar); total: Summenzeile aus anderen Zeilen mit Vorzeichen."""

    label: str
    section: Section
    manual: bool = False
    twocol: bool = False
    total: dict[int, int] = field(default_factory=dict)


@dataclass(frozen=True)
class Form:
    year: int
    codes: dict[str, Code]
    lines: dict[int, Line]
    source: str
    # Anlage AVEÜR: Zeile je Gruppe und Feld (ASSET_FIELDS), Summen der beweglichen Güter
    asset_lines: dict[str, dict[str, int]] = field(default_factory=dict)
    asset_totals: dict[str, int] = field(default_factory=dict)


# Gruppen der Anlage AVEÜR, die das Anlagenverzeichnis führt (seit 0.64)
ASSET_GROUPS = {
    "immateriell": "Immaterielle Wirtschaftsgüter",
    "kfz": "Bewegliche Wirtschaftsgüter: Kfz",
    "buero": "Bewegliche Wirtschaftsgüter: Büroausstattung",
    "andere": "Bewegliche Wirtschaftsgüter: Andere",
}
ASSET_FIELDS = {
    "cost": "Summe Anschaffungs-/Herstellungskosten/Einlagewerte",
    "start": "Summe Buchwerte zu Beginn des Gewinnermittlungszeitraums",
    "added": "Summe Zugänge",
    "special": "Summe Sonderabschreibungen nach § 7g Abs. 5 und 6 EStG",
    "afa": "Summe AfA",
    "disposed": "Summe Abgänge",
    "end": "Summe Buchwerte am Ende des Gewinnermittlungszeitraums",
}


def _asset_lines(first: int, *, special: bool = True) -> dict[str, int]:
    keys = [k for k in ASSET_FIELDS if special or k != "special"]
    return {k: first + i for i, k in enumerate(keys)}


FORM_2026 = Form(
    year=2026,
    source="BMF, Anlage EÜR 2026 (BMF-Schreiben vom 01.09.2026, IV C 6 - S 2142/00024/010/001), "
    "Anleitung Version 2.5.1.1",
    asset_lines={
        "immateriell": _asset_lines(34, special=False),
        "kfz": _asset_lines(40),
        "buero": _asset_lines(48),
        "andere": _asset_lines(55),
    },
    asset_totals={"special": 62, "afa": 63},
    codes={
        # 1. Betriebseinnahmen
        "E_KU": Code(12),
        "E_KU_DAVON": Code(13),
        "E_UMS_STPFL": Code(15, ku_line=12),
        "E_UMS_FREI": Code(16, ku_line=12),
        "E_UST": Code(17),
        "E_UST_ERST": Code(18),
        "E_AV_VERK": Code(19),
        "E_KFZ_PRIV": Code(20),
        "E_ENTN_SONST": Code(21),
        "E_RUECKL": Code(22),
        # 2. Betriebsausgaben
        "A_PAUSCH": Code(24),
        "A_WAREN": Code(29),
        "A_FREMDL": Code(30),
        "A_PERSONAL": Code(31),
        "A_AFA_GRUND": Code(32),
        "A_AFA_IMMAT": Code(33),
        "A_AFA_BEW": Code(34),
        "A_SONDER_AFA": Code(35),
        "A_7G_HERAB": Code(36),
        "A_GWG": Code(37),
        "A_SAMMELP": Code(38),
        "A_RESTBW": Code(39),
        "A_RAUM": Code(40),
        "A_DOPPHH": Code(41),
        "A_GRUNDST": Code(42),
        "A_TELEKOM": Code(44),
        "A_REISE": Code(45),
        "A_FORTB": Code(46),
        "A_BERATUNG": Code(47),
        "A_MIETE_BEW": Code(48),
        "A_ERHALT": Code(49),
        "A_BEITRAEGE": Code(50),
        "A_EDV": Code(51),
        "A_ARBEITSM": Code(52),
        "A_ENTSORG": Code(53),
        "A_TRANSPORT": Code(54),
        "A_WERBUNG": Code(55),
        "A_ZINS_AV": Code(56),
        "A_ZINS": Code(57),
        "A_VST": Code(58),
        "A_UST_FA": Code(59),
        "A_RUECKL": Code(60),
        "A_UEBRIGE": Code(61),
        "A_GESCH_ABZ": Code(63),
        "A_GESCH_NABZ": Code(63, col="nabz", gross=True),
        "A_BEWIRT": Code(64, split=Decimal("0.7")),
        "A_BEWIRT_NABZ": Code(64, col="nabz"),
        "A_VERPFL": Code(65),
        "A_ARBZI": Code(66),
        "A_ARBZI_NABZ": Code(66, col="nabz", gross=True),
        "A_HOMEOFFICE": Code(67),
        "A_SONST_BESCHR": Code(68),
        "A_SONST_NABZ": Code(68, col="nabz", gross=True),
        "A_KFZ_LEAS": Code(69),
        "A_KFZ_STEUVERS": Code(70),
        "A_KFZ_SONST": Code(71),
        "A_FREMDFZG": Code(72),
        "A_KFZ_WEGE": Code(73),
        "A_KFZ_EPAUSCH": Code(74),
        "A_NABZ": Code(75),
        # 3. Ermittlung des Gewinns (Korrekturen von Hand, Namen nach den Zeilen 2025)
        "G_78": Code(79),
        "G_79": Code(80),
        "G_80": Code(81),
        "G_81": Code(82),
        "G_82": Code(83),
        "G_83": Code(84),
        "G_84": Code(85),
        "G_85": Code(86),
        "G_86": Code(87),
        "G_87": Code(88),
        "G_88": Code(89),
        "G_89": Code(90),
        "G_91": Code(92),
        "G_96": Code(97),
        # 5. Entnahmen und Einlagen
        "P_ENTNAHME": Code(107),
        "P_EINLAGE": Code(108),
        # nicht gewinnwirksam, nicht im Vordruck
        "N_AV_KAUF": Code(None),
        "N_DARLEHEN": Code(None),
        "N_TRANSIT": Code(None),
    },
    lines={
        12: Line("Betriebseinnahmen als umsatzsteuerlicher Kleinunternehmer", "E"),
        # nachrichtlich („davon“), nicht in der Summe
        13: Line(
            "davon nicht steuerbare Umsätze sowie Umsätze nach § 19 Abs. 2 Satz 1 Nr. 1 und 2 "
            "sowie Satz 2 UStG (nachrichtlich)",
            "E",
            manual=True,
        ),
        15: Line("Umsatzsteuerpflichtige Betriebseinnahmen", "E"),
        16: Line("Umsatzsteuerfreie, nicht umsatzsteuerbare Betriebseinnahmen, § 13b UStG", "E"),
        17: Line(
            "Vereinnahmte Umsatzsteuer sowie Umsatzsteuer auf unentgeltliche Wertabgaben", "E"
        ),
        18: Line("Vom Finanzamt erstattete und ggf. verrechnete Umsatzsteuer", "E"),
        19: Line("Veräußerung oder Entnahme von Anlagevermögen", "E"),
        20: Line("Private Kfz-Nutzung", "E", manual=True),
        21: Line("Sonstige Sach-, Nutzungs- und Leistungsentnahmen", "E", manual=True),
        22: Line("Auflösung von Rücklagen und/oder Ausgleichsposten", "E", manual=True),
        23: Line(
            "Summe Betriebseinnahmen",
            "E",
            total={12: 1, 15: 1, 16: 1, 17: 1, 18: 1, 19: 1, 20: 1, 21: 1, 22: 1},
        ),
        24: Line("Betriebsausgabenpauschale für bestimmte Berufsgruppen", "A", manual=True),
        29: Line("Waren, Rohstoffe und Hilfsstoffe einschließlich der Nebenkosten", "A"),
        30: Line("Bezogene Fremdleistungen", "A"),
        31: Line("Ausgaben für eigenes Personal", "A"),
        32: Line("AfA auf Grundstücke/grundstücksgleiche Rechte", "A", manual=True),
        33: Line("AfA auf immaterielle Wirtschaftsgüter", "A"),
        34: Line("AfA auf bewegliche Wirtschaftsgüter", "A"),
        35: Line("Sonderabschreibungen nach § 7b EStG und § 7g Abs. 5 und 6 EStG", "A"),
        36: Line("Herabsetzungsbeträge nach § 7g Abs. 2 Satz 3 EStG", "A", manual=True),
        37: Line("Aufwendungen für geringwertige Wirtschaftsgüter nach § 6 Abs. 2 EStG", "A"),
        38: Line("Auflösung Sammelposten nach § 6 Abs. 2a EStG", "A", manual=True),
        39: Line("Restbuchwerte der ausgeschiedenen Anlagegüter", "A"),
        40: Line("Miete/Pacht für Geschäftsräume und betrieblich genutzte Grundstücke", "A"),
        41: Line("Aufwendungen für doppelte Haushaltsführung", "A"),
        42: Line("Sonstige Aufwendungen für betrieblich genutzte Grundstücke", "A"),
        44: Line("Aufwendungen für Telekommunikation", "A"),
        45: Line("Übernachtungs- und Reisenebenkosten bei Geschäftsreisen", "A"),
        46: Line("Fortbildungskosten (ohne Reisekosten)", "A"),
        47: Line("Kosten für Rechts- und Steuerberatung, Buchführung", "A"),
        48: Line("Miete/Leasing für bewegliche Wirtschaftsgüter (ohne Kfz)", "A"),
        49: Line("Erhaltungsaufwendungen (ohne Gebäude und Kfz)", "A"),
        50: Line("Beiträge, Gebühren, Abgaben und Versicherungen (ohne Gebäude und Kfz)", "A"),
        51: Line("Laufende EDV-Kosten", "A"),
        52: Line("Arbeitsmittel (z. B. Bürobedarf, Porto, Fachliteratur)", "A"),
        53: Line("Kosten für Abfallbeseitigung und Entsorgung", "A"),
        54: Line("Kosten für Verpackung und Transport", "A"),
        55: Line("Werbekosten", "A"),
        56: Line("Schuldzinsen zur Finanzierung von Anlagevermögen", "A"),
        57: Line("Übrige Schuldzinsen", "A"),
        58: Line("Gezahlte und nach § 15 UStG abziehbare Vorsteuerbeträge", "A"),
        59: Line("An das Finanzamt gezahlte und ggf. verrechnete Umsatzsteuer", "A"),
        60: Line("Rücklagen, stille Reserven und/oder Ausgleichsposten", "A", manual=True),
        61: Line("Übrige unbeschränkt abziehbare Betriebsausgaben", "A"),
        63: Line("Geschenke", "A", twocol=True),
        64: Line("Bewirtungsaufwendungen", "A", twocol=True),
        65: Line("Verpflegungsmehraufwendungen", "A"),
        66: Line("Aufwendungen für ein häusliches Arbeitszimmer", "A", twocol=True),
        67: Line("Tagespauschale für die Tätigkeit in der häuslichen Wohnung", "A", manual=True),
        68: Line("Sonstige beschränkt abziehbare Betriebsausgaben", "A", twocol=True),
        69: Line("Kfz: Leasingkosten", "A"),
        70: Line("Kfz: Steuern, Versicherungen und Maut", "A"),
        71: Line("Sonstige tatsächliche Fahrtkosten ohne AfA und Zinsen", "A"),
        72: Line("Fahrtkosten für nicht zum Betriebsvermögen gehörende Fahrzeuge", "A"),
        73: Line(
            "Fahrtkosten Wohnung – erste Betriebsstätte (Kürzung, abzüglich)", "A", manual=True
        ),
        74: Line("Mindestens abziehbare Fahrtkosten (Entfernungspauschale)", "A", manual=True),
        75: Line("Nicht abziehbare Beträge (abzüglich)", "A", manual=True),
        76: Line(
            "Summe Betriebsausgaben",
            "A",
            # Zeilen 24, 29–42, 44–61, 63–72 und 74 addieren, 73 und 75 abziehen
            total={
                **{n: 1 for n in (24, *range(29, 43), *range(44, 62), *range(63, 73), 74)},
                73: -1,
                75: -1,
            },
        ),
        77: Line("Summe der Betriebseinnahmen (Übertrag aus Zeile 23)", "G", total={23: 1}),
        78: Line(
            "abzüglich Summe der Betriebsausgaben (Übertrag aus Zeile 76)", "G", total={76: 1}
        ),
        79: Line(
            "abzüglich steuerfreier Einnahmen nach § 3 Nr. 26, 26a, 26b EStG", "G", manual=True
        ),
        80: Line("abzüglich steuerfreier Einnahmen nach § 3 EStG (übrige)", "G", manual=True),
        81: Line("abzüglich steuerfreier Einnahmen nach § 3a EStG", "G", manual=True),
        82: Line(
            "zuzüglich nicht abziehbarer BA i. Z. m. § 3 Nr. 26, 26a, 26b EStG", "G", manual=True
        ),
        83: Line("zuzüglich nicht abziehbarer BA nach § 3c Abs. 1 EStG", "G", manual=True),
        84: Line("zuzüglich nicht abziehbarer BA nach § 3c Abs. 4 EStG", "G", manual=True),
        85: Line(
            "zuzüglich Hinzurechnung Investitionsabzugsbeträge § 7g EStG aus 2023", "G", manual=True
        ),
        86: Line(
            "zuzüglich Hinzurechnung Investitionsabzugsbeträge § 7g EStG aus 2024", "G", manual=True
        ),
        87: Line(
            "zuzüglich Hinzurechnung Investitionsabzugsbeträge § 7g EStG aus 2025", "G", manual=True
        ),
        88: Line(
            "zuzüglich Gewinnzuschlag nach § 6c i. V. m. § 6b Abs. 7 und 10 EStG", "G", manual=True
        ),
        89: Line("abzüglich Investitionsabzugsbeträge nach § 7g Abs. 1 EStG", "G", manual=True),
        90: Line(
            "Hinzurechnungen und Abrechnungen bei Wechsel der Gewinnermittlungsart (+/−)",
            "G",
            manual=True,
        ),
        91: Line(
            "Übertrag (Summe/Differenz Zeilen 77 bis 90)",
            "G",
            total={
                77: 1,
                78: -1,
                79: -1,
                80: -1,
                81: -1,
                82: 1,
                83: 1,
                84: 1,
                85: 1,
                86: 1,
                87: 1,
                88: 1,
                89: -1,
                90: 1,
            },  # fmt: skip
        ),
        92: Line(
            "Ergebnisanteile aus Beteiligungen an Personengesellschaften (+/−)", "G", manual=True
        ),
        93: Line("Korrigierter Gewinn/Verlust", "G", total={91: 1, 92: 1}),
        96: Line(
            "Steuerpflichtiger Gewinn/Verlust vor Anwendung des § 4 Abs. 4a EStG",
            "G",
            total={93: 1},
        ),
        97: Line("Hinzurechnungsbetrag nach § 4 Abs. 4a EStG", "G", manual=True),
        98: Line("Steuerpflichtiger Gewinn/Verlust", "G", total={96: 1, 97: 1}),
        107: Line("Entnahmen einschließlich Sach-, Leistungs- und Nutzungsentnahmen", "P"),
        108: Line("Einlagen einschließlich Sach-, Leistungs- und Nutzungseinlagen", "P"),
    },
)

FORMS: dict[int, Form] = {2026: FORM_2026}
PROFIT_LINE = 98  # je Formular gleich, sonst in Form aufnehmen
INCOME_LINE = 23  # Summe Betriebseinnahmen (je Formular gleich)
EXPENSE_LINE = 76  # Summe Betriebsausgaben

# Bezeichnungen der Codes, die es im Modul Konten nicht gibt (nur von Hand)
MANUAL_LABELS = {
    "E_KU": "Betriebseinnahmen als Kleinunternehmer",
    "E_KU_DAVON": "davon nicht steuerbare Umsätze (nachrichtlich)",
    "E_KFZ_PRIV": "Private Kfz-Nutzung",
    "E_ENTN_SONST": "Sonstige Sach-, Nutzungs- und Leistungsentnahmen",
    "E_RUECKL": "Auflösung von Rücklagen und Ausgleichsposten",
    "A_PAUSCH": "Betriebsausgabenpauschale",
    "A_AFA_GRUND": "AfA auf Grundstücke",
    "A_AFA_IMMAT": "AfA auf immaterielle Wirtschaftsgüter",
    "A_AFA_BEW": "AfA auf bewegliche Wirtschaftsgüter",
    "A_SONDER_AFA": "Sonderabschreibungen",
    "A_7G_HERAB": "Herabsetzungsbeträge § 7g Abs. 2 EStG",
    "A_SAMMELP": "Auflösung Sammelposten",
    "A_RESTBW": "Restbuchwerte ausgeschiedener Anlagegüter",
    "A_RUECKL": "Rücklagen, stille Reserven, Ausgleichsposten",
    "A_HOMEOFFICE": "Tagespauschale häusliche Wohnung",
    "A_KFZ_WEGE": "Fahrtkosten Wohnung – erste Betriebsstätte (Kürzung)",
    "A_KFZ_EPAUSCH": "Entfernungspauschale",
    "A_NABZ": "Nicht abziehbare Beträge (Kürzung)",
}
AFA_CODES = ("A_AFA_GRUND", "A_AFA_IMMAT", "A_AFA_BEW", "A_SONDER_AFA")
