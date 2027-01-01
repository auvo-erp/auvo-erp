"""Einstellungen des Imports, aus denselben Dateien wie der Kern (~/.auvo-db.env).

AUVO_DOLIBARR_URL        mysql://benutzer:passwort@host:3306/datenbank (Benutzer nur mit SELECT)
AUVO_DOLIBARR_DOCUMENTS  Kopie des Dolibarr-Ordners „documents“ (darin facture/<ref>/<ref>.pdf)
AUVO_DOLIBARR_PREFIX     Tabellenpräfix, Standard llx_
AUVO_DOLIBARR_ENTITY     Dolibarr-Mandant, Standard 1

Die Adresse enthält ein Passwort: nie ausgeben, nie in Fehlermeldungen übernehmen.
"""

from pathlib import Path

from pydantic import SecretStr, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from .source import SourceError


class DolibarrSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="AUVO_DOLIBARR_",
        env_file=(Path.home() / ".auvo-db.env", ".env"),
        extra="ignore",
    )

    url: SecretStr | None = None
    documents: Path | None = None
    prefix: str = "llx_"
    entity: int = 1


def load_settings() -> DolibarrSettings:
    try:
        return DolibarrSettings()
    except ValidationError as exc:
        # nur die Namen: die Werte können ein Passwort enthalten
        names = ", ".join(f"AUVO_DOLIBARR_{e['loc'][0]}".upper() for e in exc.errors() if e["loc"])
        raise SourceError(f"Ungültige Einstellung: {names}") from None
