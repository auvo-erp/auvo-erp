"""Einstellungen des Moduls je Mandant (System → Module → Produktion)."""

from decimal import Decimal

from pydantic import BaseModel, Field


class ProduktionSettings(BaseModel):
    labor_rate_per_hour: Decimal = Field(
        Decimal("0"),
        title="Stundensatz Arbeitszeit (EUR)",
        ge=0,
        description="Wird in der Preiskalkulation mit den Arbeitsstunden multipliziert",
    )
    overhead_percent: Decimal = Field(
        Decimal("0"),
        title="Gemeinkosten (%)",
        ge=0,
        le=1000,
        description="Aufschlag auf Material- und Arbeitskosten in der Kalkulation",
    )
    hours_per_day: int = Field(
        8,
        title="Arbeitsstunden je Tag (Kapazität)",
        ge=1,
        le=24,
        description="Für die Terminprüfung: Arbeitsstunden je Tag, die geleistet werden können",
    )
    block_on_shortage: bool = Field(
        False,
        title="Bei Materialmangel Fertigmeldung blockieren",
        description="Sonst wird nur gewarnt (negativer Bestand wie im Lager möglich)",
    )
