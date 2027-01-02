"""Einstellungen aus Umgebungsvariablen, ~/.auvo-db.env und ~/.auvo-secret.env."""

from functools import lru_cache
from pathlib import Path
from typing import Self

from pydantic import AliasChoices, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import make_url

DEMO_SUFFIX = "_demo"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="AUVO_",
        env_file=(Path.home() / ".auvo-db.env", Path.home() / ".auvo-secret.env", ".env"),
        extra="ignore",
    )

    # Akzeptiert AUVO_DATABASE_URL oder DATABASE_URL (so steht es in ~/.auvo-db.env).
    # Laufzeit-Rolle `auvo_app`: nur Datenrechte, nicht Eigentümerin der Tabellen.
    database_url: str = Field(
        validation_alias=AliasChoices("AUVO_DATABASE_URL", "DATABASE_URL"),
    )
    # Eigentümerin der Tabellen (`auvo`): nur für Migrationen und das Aufräumen nach Fristen.
    # Fehlt sie, gilt database_url (Entwicklung ohne getrennte Rollen, Tests).
    migration_database_url: str | None = Field(
        None,
        validation_alias=AliasChoices("AUVO_MIGRATION_DATABASE_URL", "MIGRATION_DATABASE_URL"),
    )
    # Kommagetrennte Modul-IDs, die nicht geladen werden sollen, z. B. "lager,shop"
    disabled_modules: str = ""
    debug: bool = False
    # Beispieldaten zum Ausprobieren (`auvo_erp.demo`, seit 0.103): keine Zwei-Faktor-Pflicht, kein
    # Mailversand. Nur mit einer Datenbank, deren Name auf „_demo“ endet, nie mit echten Daten.
    demo: bool = False

    # Anmeldung
    # Cookie nur über HTTPS (Browser erlauben es auch für http://localhost und 127.0.0.1)
    cookie_secure: bool = True
    session_idle_hours: int = 12  # ohne „Angemeldet bleiben“: Abmeldung nach Inaktivität
    session_max_days: int = 14  # Höchstdauer jeder Sitzung
    login_max_failures: int = 5  # danach wachsende Sperre des Kontos
    invite_valid_days: int = 7  # Gültigkeit von Einladungslinks (Konto ohne Passwort)
    password_reset_minutes: int = 60  # Gültigkeit von Links für ein neues Passwort
    # Offene Einladung eines bestehenden Kontos in einen weiteren Mandanten
    membership_invite_days: int = 14
    mfa_max_failures: int = 5  # falsche Codes in Folge, danach wachsende Sperre
    # Geheimer Schlüssel (AUVO_SECRET_KEY in ~/.auvo-secret.env), verschlüsselt u. a. die
    # Zwei-Faktor-Geheimnisse. Ohne ihn lässt sich Zwei-Faktor nicht einrichten oder prüfen.
    secret_key: SecretStr | None = None

    # Öffentliche Adresse für Links in Mails (Einladung, Passwort), ohne / am Ende
    public_url: str = "http://localhost:5173"

    # Kundenportal (`auvo_erp.portal`, eigener Prozess): öffentliche Adresse für Links an Kunden,
    # ohne / am Ende. Ohne sie lässt sich nichts über das Portal verschicken.
    portal_url: str | None = None
    # Ordner der gebauten Portalseiten, wenn der Prozess sie selbst ausliefert (Entwicklung);
    # im Betrieb macht das nginx
    portal_dist: Path | None = None

    # Mail: Aufbewahrung gesendeter Mails (extern = an Kunden u. a., Geschäftsbriefe)
    mail_external_years: int = 6
    mail_internal_months: int = 12  # an eigene Benutzer (Einladungen, Hinweise)
    mail_max_attempts: int = 5  # Zustellversuche, danach „fehlgeschlagen“
    worker_poll_seconds: int = 5  # Abstand, in dem der Worker den Postausgang prüft
    job_poll_seconds: int = 30  # Abstand, in dem der Worker Aufgaben der Module prüft
    mail_attachments_max_mb: int = 20  # Summe aller Anhänge einer Mail
    # Briefe an Kunden (Geschäftsbriefe): Jahre ab Ende des Kalenderjahres
    letter_years: int = 6
    # Buchungsbelege (§ 147 Abs. 3 AO, § 257 Abs. 4 HGB), für Löschung und Sperre von Kunden
    document_years: int = 8

    # Belege: PDF über LibreOffice ohne Oberfläche
    soffice_path: str = "soffice"
    pdf_timeout_seconds: int = 60
    pdf_max_parallel: int = 2
    template_max_mb: int = 10  # Dokumentvorlage (.odt) mit Bildern
    logo_max_mb: int = 2

    # Audit-Log: Aufbewahrung (Aufräumen mit `auvo-erp audit purge`)
    audit_login_months: int = 12  # Anmeldungen und Sitzungen
    audit_change_years: int = 10  # Änderungen an Benutzern, Rechten und Daten

    @model_validator(mode="after")
    def _demo_database(self) -> Self:
        for url in (self.database_url, self.owner_database_url) if self.demo else ():
            if not (make_url(url).database or "").endswith(DEMO_SUFFIX):
                raise ValueError(
                    f"AUVO_DEMO geht nur mit einer Datenbank, deren Name auf {DEMO_SUFFIX} endet"
                )
        return self

    @property
    def disabled(self) -> set[str]:
        return {m.strip() for m in self.disabled_modules.split(",") if m.strip()}

    @property
    def owner_database_url(self) -> str:
        """Verbindung als Tabelleneigentümerin (Migrationen, Aufräumen)."""
        return self.migration_database_url or self.database_url


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
