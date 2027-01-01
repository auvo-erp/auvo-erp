"""Mitgelieferte Angebotsvorlage: Vorlage mit Positionen aus dem Kern
(`core_api.line_document_template`) mit den Angaben des Angebots im Kopf."""

from auvo_erp import core_api

HEAD = [
    ("Angebot Nr.:", "{object_ref}"),
    ("Angebotsdatum:", "{object_date}"),
    ("Gültig bis:", "{object_date_end}"),
    ("Kundennr.:", "{company_customercode}"),
    ("Ansprechpartner:", "{myuser_fullname}"),
]


def quote_template() -> bytes:
    """Angebotsvorlage als .odt."""
    return core_api.line_document_template("Angebot", HEAD)


# Platzhalter der Belegart (Beschreibung für System → Dokumentvorlagen)
VARIABLES = {
    "object_ref": "Angebotsnummer",
    "object_date": "Angebotsdatum",
    "object_date_end": "Gültig bis",
    "object_subject": "Betreff",
    "object_text_intro": "Einleitungstext",
    "object_text_closing": "Schlusstext",
} | core_api.LINE_VARIABLES
ROWS = core_api.LINE_ROWS
