"""Einstellungen des Moduls je Mandant (Einstellungen → Module → Kundenportal)."""

from auvo_erp import core_api
from pydantic import BaseModel, Field, field_validator


class PortalSettings(BaseModel):
    valid_days: int = Field(
        60,
        title="Links gelten (Tage)",
        ge=1,
        le=365,
        description="Danach lässt sich der Vorgang über den Link nicht mehr öffnen",
    )
    imprint_url: str | None = Field(
        None,
        title="Adresse des Impressums",
        max_length=500,
        description="Steht unten auf jeder Portalseite, z. B. https://www.example.com/impressum",
    )
    privacy_url: str | None = Field(
        None,
        title="Adresse der Datenschutzerklärung",
        max_length=500,
        description="Steht unten auf jeder Portalseite; sie sollte das Portal erwähnen",
    )

    consumers: bool = Field(
        False,
        title="Privatkunden dürfen Angebote verbindlich annehmen",
        description="Wirkt erst, wenn unter „Kundenportal“ AGB, Widerrufsbelehrung und Mitteilung "
        "zur Gewährleistung hinterlegt sind. Vorher rechtlich prüfen lassen",
    )
    order_info: str | None = Field(
        None,
        title="Zahlung und Lieferung (für Privatkunden)",
        max_length=2000,
        json_schema_extra={"multiline": True},
        description="Steht vor der Bestellung: angenommene Zahlungsmittel, Liefergebiet, "
        "Lieferzeit, Versandkosten",
    )
    notify_email: str | None = Field(
        None,
        title="Widerrufe melden an",
        max_length=254,
        description="Leer: E-Mail-Adresse aus den Firmendaten",
    )

    @field_validator("imprint_url", "privacy_url")
    @classmethod
    def _web(cls, value: str | None) -> str | None:
        return core_api.web_address(value) if value else None
