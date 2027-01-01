"""Mitgelieferte Vorlage für alle Rechnungsarten (Rechnung, Abschlag, Schlussrechnung, Storno)
aus der Vorlage mit Positionen des Kerns, mit den Pflichtangaben nach § 14 Abs. 4 UStG:
Nummer, Rechnungsdatum, Leistungsdatum bzw. -zeitraum, Steuer je Satz (bzw.
Kleinunternehmer-Hinweis), Steuernummer/USt-IdNr. in der Fußzeile; bei Schlussrechnungen die
abgezogenen Abschläge mit Steuer (§ 14 Abs. 5 UStG)."""

from auvo_erp import core_api

HEAD = [
    ("Rechnung Nr.:", "{object_ref}"),
    ("Rechnungsdatum:", "{object_date}"),
    ("Leistungsdatum:", "{object_date_service}"),
    ("Fällig am:", "{object_date_lim_reglement}"),
    ("Ihre Bestellung:", "{object_ref_customer}"),
    ("Kundennr.:", "{company_customercode}"),
]


def invoice_template() -> bytes:
    """Rechnung als .odt; Titel aus `object_title` („Rechnung“, „Stornorechnung“ …)."""
    return core_api.line_document_template(
        "{object_title}",
        HEAD,
        after_sums=("{object_deductions}", "{object_payment_term}"),
        girocode=True,
    )


# Platzhalter (Beschreibung für System → Dokumentvorlagen); Namen wie in Dolibarr
VARIABLES = {
    "object_title": "Titel (Rechnung, Abschlagsrechnung, Schlussrechnung, Stornorechnung)",
    "object_ref": "Rechnungsnummer",
    "object_date": "Rechnungsdatum",
    "object_date_service": "Leistungsdatum bzw. Leistungszeitraum",
    "object_date_lim_reglement": "Fällig am",
    "object_ref_customer": "Bestellnummer des Kunden",
    "object_order_ref": "Auftragsnummer",
    "object_cancels_ref": "Storno: aufgehobene Rechnung (Nummer und Datum)",
    "object_subject": "Betreff",
    "object_text_intro": "Einleitungstext",
    "object_text_closing": "Schlusstext",
    "object_deductions": "Schlussrechnung: abgezogene Abschläge und Restbetrag (mehrzeilig)",
    "object_amount_due": "Zu zahlender Betrag",
    "object_payment_term": "Zahlungshinweis (Betrag, Frist, Verwendungszweck)",
    "object_skonto_percent": "Skontosatz, z. B. 2 (leer ohne Skonto)",
    "object_skonto_date": "Zahlung mit Skonto bis (Datum)",
    "object_skonto_amount": "Skontobetrag",
    "object_skonto_total": "Zu zahlen mit Skonto",
    "object_payment_mode": "Zahlungsart",
} | core_api.LINE_VARIABLES
ROWS = core_api.LINE_ROWS


# ---------- Mahnung ----------

DUNNING_HEAD = [
    ("Mahnung Nr.:", "{object_ref}"),
    ("Datum:", "{object_date}"),
    ("Zahlbar bis:", "{object_date_deadline}"),
    ("Kundennr.:", "{company_customercode}"),
]
DUNNING_COLUMNS = [
    core_api.TableColumn("Rechnung", "{item_ref}", "3.1cm"),
    core_api.TableColumn("Datum", "{item_date}", "2.3cm"),
    core_api.TableColumn("Fällig", "{item_due}", "2.3cm"),
    core_api.TableColumn("Betrag", "{item_amount}", "2.6cm", right=True),
    core_api.TableColumn("Bezahlt", "{item_paid}", "2.4cm", right=True),
    core_api.TableColumn("Offen", "{item_open}", "2.4cm", right=True),
    core_api.TableColumn("Zinsen", "{item_interest}", "1.4cm", right=True),
]


def dunning_template() -> bytes:
    """Mahnung als .odt: Tabelle der offenen Rechnungen, Summen (nur vorhandene Beträge),
    Zahlungsaufforderung mit Frist, Zinshinweis und GiroCode."""
    return core_api.table_document_template(
        "{object_title} Nr. {object_ref}",
        DUNNING_HEAD,
        DUNNING_COLUMNS,
        row="items",
        totals=[
            ("[!-- BEGIN row.sums --]{sum_label}", "{sum_value}[!-- END row.sums --]"),
            ("Gesamtbetrag", "{object_total_locale} €"),
        ],
        after_table=("{object_payment_term}", "{object_interest_note}"),
        girocode=True,
    )


DUNNING_VARIABLES = {
    "object_title": "Stufe (z. B. „1. Mahnung“)",
    "object_ref": "Mahnungsnummer",
    "object_date": "Mahndatum",
    "object_date_deadline": "Neue Zahlungsfrist",
    "object_subject": "Betreff (gemahnte Rechnungsnummern)",
    "object_text_intro": "Einleitungstext der Stufe",
    "object_text_closing": "Schlusstext der Stufe",
    "object_open_total_locale": "Summe der offenen Rechnungen",
    "object_interest_locale": "Verzugszinsen",
    "object_flat_fee_locale": "Pauschale nach § 288 Abs. 5 BGB",
    "object_fee_locale": "Mahngebühr",
    "object_total_locale": "Gesamtbetrag",
    "object_payment_term": "Zahlungsaufforderung (Betrag, Frist, Verwendungszweck)",
    "object_interest_note": "Hinweis zu den Verzugszinsen (leer ohne Zinsen)",
}
DUNNING_ROWS = {
    "items": {
        "item_ref": "Rechnungsnummer",
        "item_date": "Rechnungsdatum",
        "item_due": "Fällig am",
        "item_amount": "Rechnungsbetrag",
        "item_paid": "Bezahlt",
        "item_open": "Offen",
        "item_interest_days": "Zinstage",
        "item_interest": "Verzugszinsen",
    },
    "sums": {"sum_label": "Bezeichnung der Summe", "sum_value": "Betrag der Summe"},
}
