"""Einstellungen je Mandant (System → Module → Buchhaltung): Standardkonten für die Kontierung
und die Jahre als Kleinunternehmer für die EÜR. Bis 0.1 getrennt in den Modulen Konten und EÜR;
die Namen sind gleich geblieben, damit der Umzug sie ohne Zuordnung übernimmt."""

import re
from typing import Annotated, Literal

from pydantic import BaseModel, Field

# Erlöskonten ohne Umsatzsteuer (SKR03): (Steuerfall, Leistung) → Konto
UNTAXED = {
    ("eu", False): "8125",
    ("eu", True): "8336",
    ("export", False): "8120",
    ("export", True): "8338",
    ("reverse", False): "8337",
    ("exempt", False): "8100",
}

Number = Annotated[str, Field(pattern=r"^\d{4,8}$")]


class BuchhaltungSettings(BaseModel):
    chart: Literal["SKR03"] = Field("SKR03", title="Kontenrahmen")
    purchase: Number = Field(
        "3400",
        title="Standardkonto Einkauf",
        description="Vorbelegung für Positionen von Eingangsrechnungen ohne anderes Konto",
    )
    revenue: Number = Field(
        "8400", title="Erlöskonto", description="Ausgangsrechnungen mit Umsatzsteuer"
    )
    revenue_small_business: Number = Field(
        "8195",
        title="Erlöskonto Kleinunternehmer",
        description="Ausgangsrechnungen ohne Umsatzsteuer nach § 19 UStG",
    )
    small_business_years: str = Field(
        "",
        title="Kleinunternehmer in den Jahren",
        description="Steuerjahre als Kleinunternehmer nach § 19 UStG, mit Komma getrennt "
        "(z. B. „2025, 2026“). Ausgaben und Bankbuchungen zählen in diesen Jahren brutto, ohne "
        "Vorsteuer. Einnahmen richten sich nach dem Kennzeichen der einzelnen Rechnung.",
        pattern=r"^\s*(\d{4}\s*(,\s*\d{4}\s*)*)?$",
        max_length=200,
    )

    def untaxed_revenue(self, tax_case: str, service: bool) -> str:
        """Erlöskonto für Rechnungen ohne Umsatzsteuer (seit 0.96)."""
        return UNTAXED.get((tax_case, service)) or UNTAXED[tax_case, False]

    def small_business(self, year: int) -> bool:
        return year in {int(y) for y in re.findall(r"\d{4}", self.small_business_years)}
