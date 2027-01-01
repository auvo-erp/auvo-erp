"""Belegarten und ihre Platzhalter.

Der Kern füllt die allgemeinen Platzhalter (eigene Firma, Bank, Kunde, Ansprechpartner,
Bearbeiter). Jede Belegart nennt zusätzlich ihre eigenen (`object_*`) und die Spalten ihrer
Zeilenschleifen (`[!-- BEGIN row.lines --]` → `line_*`). Module melden Belegarten über
`ModuleContext.add_document_kind()` an. Namen wie in Dolibarr, damit Vorlagen von dort passen.
"""

from collections.abc import Callable
from dataclasses import dataclass, field

CORE_VARIABLES: dict[str, str] = {
    "mycompany_name": "Eigener Firmenname",
    "mycompany_address": "Eigene Straße (mit Adresszusatz)",
    "mycompany_zip": "Eigene PLZ",
    "mycompany_town": "Eigener Ort",
    "mycompany_country": "Eigenes Land",
    "mycompany_phone": "Eigene Telefonnummer",
    "mycompany_fax": "Eigene Faxnummer",
    "mycompany_email": "Eigene E-Mail",
    "mycompany_web": "Eigene Webseite",
    "mycompany_managers": "Inhaber/Geschäftsführung",
    "mycompany_idprof1": "Steuernummer",
    "mycompany_vatnumber": "USt-IdNr.",
    "mycompany_register_court": "Registergericht",
    "mycompany_register_number": "Registernummer",
    "mycompany_vat_note": "Hinweis zur Umsatzsteuer (Kleinunternehmer, ohne USt.; sonst leer)",
    "object_bank_label": "Name der Bank",
    "object_bank_proprio": "Kontoinhaber",
    "object_bank_iban": "IBAN (in Vierergruppen)",
    "object_bank_bic": "BIC",
    "company_name": "Kunde: Name",
    "company_address": "Kunde: Straße (Rechnungsadresse)",
    "company_zip": "Kunde: PLZ",
    "company_town": "Kunde: Ort",
    "company_country": "Kunde: Land",
    "company_customercode": "Kundennummer",
    "company_email": "Kunde: E-Mail",
    "company_phone": "Kunde: Telefon",
    "company_vatnumber": "Kunde: USt-IdNr.",
    "contact_fullname": "Ansprechpartner: Name",
    "contact_salutation": "Briefanrede, z. B. „Sehr geehrte Frau Meier“",
    "myuser_firstname": "Bearbeiter: Vorname",
    "myuser_lastname": "Bearbeiter: Nachname",
    "myuser_fullname": "Bearbeiter: Name",
    "myuser_email": "Bearbeiter: E-Mail",
    "current_date": "Heutiges Datum",
}

# Benannte Bilder, die der Kern ersetzt (Format → Name in LibreOffice)
CORE_IMAGES: dict[str, str] = {
    "logo": "Firmenlogo aus den Firmendaten",
    "girocode": "GiroCode zur Überweisung (nur bei Belegen mit Betrag)",
}


@dataclass(frozen=True)
class DocumentKindDef:
    key: str  # Kern: z. B. "letter"; Module: "<modul>.<name>"
    label: str
    variables: dict[str, str] = field(default_factory=dict)
    # Zeilenschleifen: Name → Spalten, z. B. {"lines": {"line_qty": "Menge"}}
    rows: dict[str, dict[str, str]] = field(default_factory=dict)
    # Mitgelieferte Standardvorlage (ODT-Inhalt), solange der Mandant keine eigene hat
    default_template: Callable[[], bytes] | None = field(default=None, compare=False)

    def known(self) -> set[str]:
        return set(CORE_VARIABLES) | set(self.variables)


KINDS: dict[str, DocumentKindDef] = {}


def register(definition: DocumentKindDef) -> None:
    existing = KINDS.get(definition.key)
    if existing is not None and existing != definition:
        raise ValueError(f"Belegart {definition.key} ist schon anders angemeldet")
    KINDS[definition.key] = definition


def _letter_template() -> bytes:
    from .default_templates import letter

    return letter()


register(
    DocumentKindDef(
        "letter",
        "Brief an Kunden",
        variables={
            "object_date": "Datum des Briefs",
            "object_subject": "Betreff",
            "object_text": "Brieftext",
        },
        default_template=_letter_template,
    )
)


def _privacy_template() -> bytes:
    from ..privacy.report import template

    return template()


register(
    DocumentKindDef(
        "privacy_access",
        "Auskunft nach Datenschutzrecht",
        variables={
            "object_date": "Stand der Auskunft",
            "object_ref": "Kundennummer",
            "object_purposes": "Zwecke und Rechtsgrundlagen",
            "object_recipients": "Empfänger der Daten",
            "object_retention": "Speicherdauer",
            "object_origin": "Herkunft der Daten",
            "object_rights": "Rechte und Aufsichtsbehörde",
        },
        rows={
            "entries": {
                "entry_day": "Datum",
                "entry_title": "Vorgang oder Bereich",
                "entry_text": "Gespeicherte Angaben",
            }
        },
        default_template=_privacy_template,
    )
)


def _register_template() -> bytes:
    from ..privacy.register import template

    return template()


register(
    DocumentKindDef(
        "privacy_register",
        "Verarbeitungsverzeichnis",
        variables={
            "object_date": "Stand",
            "object_responsible": "Verantwortlicher",
            "object_measures": "Technische und organisatorische Maßnahmen",
            "object_transfer": "Empfänger und Übermittlung in Drittländer",
            "object_notes": "Eigene Ergänzungen",
        },
        rows={"entries": {"entry_label": "Angabe", "entry_text": "Inhalt"}},
        default_template=_register_template,
    )
)
