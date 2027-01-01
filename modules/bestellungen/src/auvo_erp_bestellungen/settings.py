"""Einstellungen des Moduls je Mandant (Einstellungen → Module → Bestellungen)."""

from decimal import Decimal

from pydantic import BaseModel, Field


class BestellungenSettings(BaseModel):
    show_prices: bool = Field(
        True,
        title="Preise auf der Bestellung",
        description="Vorgabe für neue Bestellungen per Mail; an jeder Bestellung änderbar",
    )
    price_percent: Decimal = Field(
        Decimal(1),
        ge=0,
        le=100,
        title="Preis auf der Rechnung: Hinweis ab (Prozent)",
        description="Wie viel Prozent der Preis über der Bestellung liegen darf",
    )
    price_amount: Decimal = Field(
        Decimal(1),
        ge=0,
        le=10000,
        title="Preis auf der Rechnung: Hinweis ab (Euro je Position)",
        description="Kleinere Unterschiede je Position melden wir nicht",
    )
