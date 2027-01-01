"""Einstellungen des Moduls je Mandant (Einstellungen → Module → Zeiten)."""

from decimal import Decimal

from pydantic import BaseModel, Field


class ZeitenSettings(BaseModel):
    hourly_rate: Decimal | None = Field(
        None,
        gt=0,
        le=1000,
        title="Stundensatz (EUR)",
        description="Was eine Stunde mindestens bringen soll, einschließlich Kosten wie Büro, "
        "Geräte und Versicherung. Gilt für neue Zeiten; erfasste behalten ihren Satz.",
    )
