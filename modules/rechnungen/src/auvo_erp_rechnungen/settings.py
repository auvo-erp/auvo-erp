"""Einstellungen des Moduls je Mandant (Formular unter System → Module, Kern ab 0.20)."""

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class RechnungenEinstellungen(BaseModel):
    skonto_percent: Decimal | None = Field(
        None,
        title="Skonto (%)",
        description="Standard für neue Rechnungen, z. B. 2; leer = kein Skonto. Kunden mit "
        "eigenem Skonto im Kundenstamm bekommen ihren.",
        gt=0,
        lt=100,
        decimal_places=2,
    )
    skonto_days: int | None = Field(
        None,
        title="Skontofrist (Tage)",
        description="Ab Rechnungsdatum; muss kürzer sein als das Zahlungsziel der Rechnung.",
        ge=1,
        le=365,
    )

    partial_invoices: bool = Field(
        False,
        title="Teilrechnungen erlauben",
        description="Aufträge lassen sich dann in mehreren Rechnungen abrechnen, z. B. je "
        "Lieferung. "
        "Ausgeschaltet gibt es eine Rechnung je Auftrag, dazu Abschläge und Schlussrechnung.",
    )

    # E-Rechnung (bis 0.10 eigenes Modul „erechnung“, Werte ziehen mit Kern 0.36 um)
    einvoice_default: Literal["zugferd", "xrechnung", "pdf"] = Field(
        "zugferd",
        title="Rechnungsformat (Standard)",
        description="Für Kunden mit Rechnungsformat „Standard“. An Kunde und Rechnung "
        "abweichend wählbar.",
        json_schema_extra={
            "labels": {
                "zugferd": "ZUGFeRD (PDF mit XML)",
                "xrechnung": "XRechnung (XML und PDF)",
                "pdf": "Nur PDF (keine E-Rechnung)",
            }
        },
    )
    einvoice_strict: bool = Field(
        True,
        title="E-Rechnung streng prüfen",
        description="Verstöße gegen Geschäftsregeln (KoSIT) verhindern das Festschreiben. "
        "Ausgeschaltet wird mit Hinweis festgeschrieben; nach dem BMF-Schreiben vom "
        "15.10.2026 bleibt das eine E-Rechnung. Formatfehler und fehlende Pflichtangaben "
        "verhindern das Festschreiben immer. Ist der Prüfdienst nicht erreichbar, wird nur "
        "ohne strenge Prüfung festgeschrieben.",
    )
    einvoice_contact_name: str = Field(
        "",
        title="Ansprechpartner E-Rechnung (Name)",
        description="Für Rückfragen zur Rechnung (BG-6), Pflicht bei XRechnung.",
        max_length=100,
    )
    einvoice_contact_phone: str = Field(
        "",
        title="Ansprechpartner E-Rechnung (Telefon)",
        description="Leer: Telefon aus den Firmendaten.",
        max_length=50,
    )
    einvoice_contact_email: str = Field(
        "",
        title="Ansprechpartner E-Rechnung (E-Mail)",
        description="Leer: E-Mail aus den Firmendaten.",
        max_length=200,
        pattern=r"^$|^[^@\s]+@([^@.\s]+\.)+[^@.\s]+$",
    )

    @model_validator(mode="after")
    def _beides(self):
        if (self.skonto_percent is None) != (self.skonto_days is None):
            raise ValueError("Skonto und Skontofrist bitte zusammen angeben oder beide leeren")
        return self
