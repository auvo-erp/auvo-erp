"""Einstellungen des Moduls je Mandant (System → Module → Märkte)."""

from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class MaerkteSettings(BaseModel):
    slip_item_label: Label = Field(
        "Artikel, Ausführung",
        max_length=30,
        title="Bestellzettel: Feld für den Artikel",
        description="z. B. „Artikel, Größe, Farbe“",
    )
    slip_note_label: Label = Field(
        "Wünsche",
        max_length=30,
        title="Bestellzettel: Feld für Wünsche",
        description="z. B. „Text/Motiv“ oder „Gravur“",
    )
