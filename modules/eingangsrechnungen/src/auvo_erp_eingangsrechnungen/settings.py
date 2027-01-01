"""Einstellungen je Mandant (System → Module → Eingangsrechnungen); bisher nur der Import
(seit 0.9, vorher Modul Rechnungsimport, Schlüssel mit Präfix `import_`)."""

from pydantic import BaseModel, Field, SecretStr, model_validator

FOLDER_HINT = "Manche Server verlangen den vollen Pfad, z. B. „INBOX.Verarbeitet“."


class PurchaseSettings(BaseModel):
    import_fetch_enabled: bool = Field(
        False,
        title="Postfach abholen",
        description="Alle 5 Minuten neue Mails abholen (nur mit TLS und gültigem Zertifikat)",
    )
    import_imap_host: str | None = Field(None, title="IMAP-Server", max_length=200)
    import_imap_port: int = Field(993, title="Port", ge=1, le=65535, description="IMAP über TLS")
    import_imap_user: str | None = Field(None, title="Benutzername", max_length=200)
    import_imap_password: SecretStr | None = Field(
        None,
        title="Passwort",
        json_schema_extra={"sent_to": ["import_imap_host", "import_imap_port"]},
    )
    import_folder_inbox: str = Field("INBOX", title="Eingangsordner", min_length=1, max_length=200)
    import_folder_done: str = Field(
        "Verarbeitet",
        title="Ordner für verarbeitete Mails",
        min_length=1,
        max_length=200,
        description=FOLDER_HINT,
    )
    import_folder_no_invoice: str = Field(
        "Ohne Rechnung",
        title="Ordner für Mails ohne PDF oder XML",
        min_length=1,
        max_length=200,
        description=FOLDER_HINT,
    )
    import_retention_months: int = Field(
        6,
        title="Nicht übernommene Dateien löschen nach (Monate)",
        ge=1,
        le=120,
        description="Übernommene Dateien gehören zum Beleg in den Eingangsrechnungen",
    )

    @model_validator(mode="after")
    def _check(self) -> "PurchaseSettings":
        if self.import_fetch_enabled and not (self.import_imap_host and self.import_imap_user):
            raise ValueError("Zum Abholen braucht es IMAP-Server und Benutzernamen")
        folders = {self.import_folder_inbox, self.import_folder_done, self.import_folder_no_invoice}
        if len(folders) < 3:
            raise ValueError("Eingangsordner und Zielordner müssen verschieden sein")
        return self
