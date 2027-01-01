"""Einstellungen des Moduls je Mandant (Einstellungen → Module → Aufgaben)."""

from pydantic import BaseModel, Field


class AufgabenSettings(BaseModel):
    quote_followup_days: int = Field(
        7,
        title="Angebote nachfassen nach (Tagen)",
        ge=0,
        le=365,
        description="Nach dem Versand eines Angebots entsteht von selbst eine Aufgabe zum "
        "Nachfassen. 0 = keine Aufgabe anlegen",
    )
