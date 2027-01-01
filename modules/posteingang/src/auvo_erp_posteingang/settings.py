"""Einstellungen des Moduls je Mandant (System → Module → Posteingang).

Die Zugangsdaten selbst stehen nicht hier, sondern je Benutzer in „Mein Konto“.
"""

from pydantic import BaseModel, Field


class PosteingangSettings(BaseModel):
    forward_invoice_address: str | None = Field(
        None,
        title="Weiterleitungsadresse für Rechnungen",
        max_length=254,
        description="Wohin Mails mit Rechnungs-Anhang weitergeleitet werden (z. B. das "
        "Postfach des Rechnungsimports). Leer: kein Vorschlag auf der Detailseite.",
    )
    retention_years_assigned: int = Field(
        6,
        title="Zugeordnete Mails aufbewahren (Jahre)",
        ge=1,
        le=30,
        description="Empfangene Geschäftsbriefe ab Ende des Kalenderjahres (§ 257 HGB, § 147 AO)",
    )
    retention_years_unassigned: int = Field(
        1,
        title="Nicht zugeordnete Mails aufbewahren (Jahre)",
        ge=1,
        le=30,
        description="Mails ohne Partei und ignorierte Mails werden nur so lange lokal gespiegelt",
    )
    max_mail_mb: int = Field(
        60,
        title="Größte Mail (MB)",
        ge=1,
        le=200,
        description="Größere Mails werden nur mit Kopfdaten eingetragen, ohne Anhänge",
    )
