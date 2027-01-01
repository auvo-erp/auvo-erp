"""Einstellungen des Moduls je Mandant (Formular unter System → Module → Bank)."""

from decimal import Decimal

from pydantic import BaseModel, Field, SecretStr, model_validator


class BankEinstellungen(BaseModel):
    date_tolerance_days: int = Field(
        3,
        title="Datumsabweichung (Tage)",
        description="Erfasste Zahlungen mit gleichem Betrag werden vorgeschlagen, wenn ihr Datum "
        "höchstens so viele Tage vom Buchungstag abweicht.",
        ge=0,
        le=14,
    )
    retention_years: int = Field(
        8,
        title="Aufbewahrung (Jahre)",
        description="Buchungen werden so viele Jahre nach Ende des Buchungsjahres gelöscht "
        "(auch die Prüfsummen privater Buchungen). Kontoauszüge sind Buchungsbelege: "
        "mindestens 8 Jahre (§ 147 Abs. 3 AO, § 257 Abs. 4 HGB). Die Zahlungen an den "
        "Rechnungen bleiben.",
        ge=8,
        le=30,
    )
    paypal_fee_account: str = Field(
        "4970",
        title="Konto für PayPal-Gebühren",
        description="Gebühren aus PayPal-Auszügen werden beim Einlesen ohne Steuer auf dieses "
        "Konto gebucht und gleich erledigt (SKR03: 4970 Nebenkosten des Geldverkehrs). Ohne "
        "das Modul Buchhaltung bekommen sie nur eine Notiz.",
        pattern=r"^\d{4,8}$",
    )

    # PayPal über die API abrufen (seit 0.45); ein Zugang für ein PayPal-Konto
    paypal_api_enabled: bool = Field(
        False,
        title="PayPal über die API abrufen",
        description="Umsätze des PayPal-Kontos unten stündlich abrufen (nur bei einem rein "
        "geschäftlichen Konto automatisch, sonst über „PayPal abrufen“). Braucht eine App im "
        "PayPal-Entwicklerbereich mit dem Recht „Transaction Search“, für den Kontostand "
        "zusätzlich „List Balances“.",
    )
    paypal_api_email: str | None = Field(
        None,
        title="PayPal-Konto (E-Mail)",
        description="E-Mail des PayPal-Kontos unter Bank → Konten, zu dem die App gehört.",
        max_length=254,
    )
    paypal_client_id: str | None = Field(None, title="Client-ID der PayPal-App", max_length=200)
    paypal_client_secret: SecretStr | None = Field(None, title="Secret der PayPal-App")

    # Umsätze über FinTS (seit 0.63); Zugang je Bankkonto unter Bank → Konten
    fints_product_id: SecretStr | None = Field(
        None,
        title="FinTS-Registrierungsnummer",
        description="25 Stellen, von der Deutschen Kreditwirtschaft für diese Installation "
        "vergeben (kostenlos über fints.org). Nicht weitergeben oder veröffentlichen.",
    )

    fints_transfer_limit: Decimal = Field(
        Decimal(1000),
        title="Höchstbetrag je Überweisung (€)",
        description="Überweisungen über FinTS gehen nur bis zu diesem Betrag. Höhere Beträge "
        "weiter mit GiroCode oder SEPA-Datei. 0 schaltet das Überweisen über FinTS ab.",
        ge=0,
        le=1000000,
        max_digits=9,
        decimal_places=2,
    )
    fints_batch_limit: Decimal = Field(
        Decimal(3000),
        title="Höchstbetrag je Sammelauftrag (€)",
        description="Summe, bis zu der mehrere Überweisungen in einem Auftrag über FinTS gehen. "
        "Je Überweisung gilt zusätzlich der Höchstbetrag oben. 0 schaltet Sammelaufträge ab.",
        ge=0,
        le=1000000,
        max_digits=9,
        decimal_places=2,
    )

    @model_validator(mode="after")
    def _paypal_complete(self):
        # das Secret prüft erst der Abruf (gespeicherte Geheimnisse kommen nicht zurück)
        if self.paypal_api_enabled and not (self.paypal_api_email and self.paypal_client_id):
            raise ValueError(
                "Für den Abruf über die API fehlen E-Mail des PayPal-Kontos oder Client-ID"
            )
        return self
