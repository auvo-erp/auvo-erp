"""Mails an Kunden: Platzhalter der Kundenvorlagen, Anrede, Grenzen für Anhänge."""

from ..parties.models import Contact, Party
from .templates import TemplateDef, check, render

VARIABLES = {
    "anrede": "Briefanrede, z. B. „Sehr geehrte Frau Müller“ (ohne Komma)",
    "ansprechpartner": "Name des Ansprechpartners bzw. der Privatperson",
    "vorname": "Vorname des Ansprechpartners",
    "nachname": "Nachname des Ansprechpartners",
    "firma": "Name des Kunden (Firma oder Person)",
    "kundennummer": "Kundennummer",
    "mein_name": "Dein Name (wer die Mail schreibt)",
    "tenant_name": "Name des Mandanten (eigene Firma)",
}

# Für Prüfung und Vorschau beim Speichern einer Vorlage
_DEF = TemplateDef(
    key="customer",
    label="Kundenvorlage",
    description="",
    purpose="general",
    kind="external",
    subject="",
    body="",
    variables=VARIABLES,
    sample={
        "anrede": "Sehr geehrte Frau Müller",
        "ansprechpartner": "Anna Müller",
        "vorname": "Anna",
        "nachname": "Müller",
        "firma": "Muster GmbH",
        "kundennummer": "10001",
        "mein_name": "Erika Beispiel",
        "tenant_name": "Muster Handwerk",
    },
)

# Ausführbares und Skripte: werden oft von Mailservern abgelehnt und sind riskant
BLOCKED_EXTENSIONS = frozenset(
    "exe com bat cmd scr pif msi msp vbs vbe js jse ws wsf wsh ps1 psm1 jar hta cpl lnk reg "
    "dll sys app sh".split()
)


def blocked(filename: str) -> bool:
    return filename.rsplit(".", 1)[-1].lower() in BLOCKED_EXTENSIONS if "." in filename else False


def check_template(subject: str, body: str) -> dict[str, str]:
    return check(_DEF, subject, body)


def sample_values() -> dict[str, str]:
    return dict(_DEF.sample)


def salutation(title: str | None, first: str | None, last: str | None) -> str:
    """Briefanrede aus Anrede und Name."""
    last = (last or "").strip()
    if title == "Frau" and last:
        return f"Sehr geehrte Frau {last}"
    if title == "Herr" and last:
        return f"Sehr geehrter Herr {last}"
    full = " ".join(p for p in ((first or "").strip(), last) if p)
    return f"Guten Tag {full}" if full else "Sehr geehrte Damen und Herren"


def values_for(
    party: Party, contact: Contact | None, *, user_name: str, tenant_name: str
) -> dict[str, str]:
    if contact is not None:
        person = (contact.salutation, contact.first_name, contact.last_name)
    elif party.kind != "company":
        person = (party.salutation, party.first_name, party.last_name)
    else:
        person = (None, None, None)
    first, last = person[1] or "", person[2] or ""
    return {
        "anrede": salutation(*person),
        "ansprechpartner": " ".join(p for p in (first, last) if p),
        "vorname": first,
        "nachname": last,
        "firma": party.display_name,
        "kundennummer": party.number,
        "mein_name": user_name,
        "tenant_name": tenant_name,
    }


def render_customer(subject: str, body: str, values: dict[str, str]) -> tuple[str, str]:
    return render(subject, body, values)
