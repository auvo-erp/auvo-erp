"""Einstellungen des Moduls je Mandant (Einstellungen → Module → Angebote, seit 0.6)."""

from pydantic import BaseModel, Field


class AngeboteEinstellungen(BaseModel):
    validity_days: int = Field(
        30,
        title="Gültigkeit (Tage)",
        description="Vorschlag für „gültig bis“ bei neuen Angeboten, gezählt ab dem Angebotsdatum.",
        ge=1,
        le=365,
    )
