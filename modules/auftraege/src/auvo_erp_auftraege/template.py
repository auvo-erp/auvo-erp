"""Mitgelieferte Vorlagen: Auftragsbestätigung (mit Preisen) und Lieferschein (ohne Preise,
an die Lieferanschrift), beide aus der Vorlage mit Positionen des Kerns."""

from auvo_erp import core_api

CONFIRMATION_HEAD = [
    ("Auftrag Nr.:", "{object_ref}"),
    ("Auftragsdatum:", "{object_date}"),
    ("Liefertermin:", "{object_date_delivery}"),
    ("Ihre Bestellung:", "{object_ref_customer}"),
    ("Kundennr.:", "{company_customercode}"),
    ("Ansprechpartner:", "{myuser_fullname}"),
]
DELIVERY_HEAD = [
    ("Auftrag Nr.:", "{object_order_ref}"),
    ("Lieferdatum:", "{object_date_delivery}"),
    ("Ihre Bestellung:", "{object_ref_customer}"),
    ("Kundennr.:", "{company_customercode}"),
]
# Lieferschein: Anschrift ist die Lieferanschrift (leer: Rechnungsadresse des Kunden)
DELIVERY_RECIPIENT = ("{company_name}", "{contact_fullname}", "{object_delivery_address}")


def confirmation_template() -> bytes:
    """Auftragsbestätigung als .odt; Titel aus `object_title` (bei Änderungen „Geänderte …“)."""
    return core_api.line_document_template("{object_title}", CONFIRMATION_HEAD)


def delivery_note_template() -> bytes:
    """Lieferschein als .odt: ohne Preise und Summen."""
    return core_api.line_document_template(
        "{object_title}", DELIVERY_HEAD, prices=False, recipient=DELIVERY_RECIPIENT
    )


# Platzhalter der Belegarten (Beschreibung für System → Dokumentvorlagen)
_COMMON = {
    "object_title": "Titel (z. B. „Geänderte Auftragsbestätigung“)",
    "object_ref": "Auftragsnummer",
    "object_date": "Auftragsdatum",
    "object_date_delivery": "Liefertermin",
    "object_ref_customer": "Bestellnummer des Kunden",
    "object_delivery_address": "Lieferanschrift (mehrzeilig)",
    "object_subject": "Betreff",
    "object_text_intro": "Einleitungstext",
    "object_text_closing": "Schlusstext",
}
CONFIRMATION_VARIABLES = _COMMON | core_api.LINE_VARIABLES
DELIVERY_VARIABLES = (
    _COMMON
    | core_api.LINE_VARIABLES
    | {
        "object_ref": "Nummer des Lieferscheins (z. B. AT202600012-1)",
        "object_order_ref": "Auftragsnummer",
        "object_date_delivery": "Datum der Lieferung",
        "object_text_closing": "„Es folgt noch: …“ bei Teillieferungen, sonst leer",
    }
)
ROWS = core_api.LINE_ROWS
