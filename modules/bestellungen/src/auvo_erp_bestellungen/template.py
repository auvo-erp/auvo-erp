"""Mitgelieferte Vorlagen: Bestellung mit und ohne Preise (netto)."""

from auvo_erp import core_api

HEAD = [
    ("Bestellung Nr.:", "{object_ref}"),
    ("Datum:", "{object_date}"),
    ("Liefertermin:", "{object_date_delivery}"),
    ("Ihre Nummer:", "{object_ref_supplier}"),
    ("Ansprechpartner:", "{myuser_fullname}"),
]
_POS = core_api.TableColumn("Pos.", "{line_pos}", "1.0cm")
_QTY = core_api.TableColumn("Menge", "{line_qty} {line_unit}", "2.4cm", right=True)


def _ref(width: str) -> core_api.TableColumn:
    return core_api.TableColumn("Ihre Art.-Nr.", "{line_ref}", width)


def _label(width: str) -> core_api.TableColumn:
    return core_api.TableColumn("Bezeichnung", "{line_label}", width)


def order_template() -> bytes:
    """Bestellung als .odt mit Einzelpreisen und Summe netto."""
    return core_api.table_document_template(
        "{object_title} Nr. {object_ref}",
        HEAD,
        [
            _POS,
            _ref("3.0cm"),
            _label("5.7cm"),
            _QTY,
            core_api.TableColumn("Preis netto", "{line_price}", "2.2cm", right=True),
            core_api.TableColumn("Gesamt", "{line_total}", "2.2cm", right=True),
        ],
        totals=[("Summe netto", "{object_total_ht_locale}")],
    )


def order_template_without_prices() -> bytes:
    """Bestellung als .odt ohne Preise."""
    return core_api.table_document_template(
        "{object_title} Nr. {object_ref}", HEAD, [_POS, _ref("3.6cm"), _label("9.5cm"), _QTY]
    )


VARIABLES = {
    "object_title": "Titel („Bestellung“ oder „Geänderte Bestellung“)",
    "object_ref": "Bestellnummer",
    "object_date": "Bestelldatum",
    "object_date_delivery": "Liefertermin",
    "object_ref_supplier": "Nummer beim Lieferanten (z. B. Angebot)",
    "object_subject": "Betreff (leer)",
    "object_text_intro": "Einleitung",
    "object_text_closing": "Hinweis an den Lieferanten",
    "object_total_ht_locale": "Summe netto",
}
ROWS = {
    "items": {
        "line_pos": "Positionsnummer",
        "line_ref": "Artikelnummer des Lieferanten",
        "line_own_ref": "Eigene Artikelnummer",
        "line_label": "Bezeichnung und Notiz",
        "line_qty": "Menge",
        "line_unit": "Einheit",
        "line_price": "Einzelpreis netto",
        "line_total": "Gesamt netto",
    }
}
