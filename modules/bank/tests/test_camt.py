"""CAMT-Leser und Prüfsummen (ohne Datenbank)."""

from datetime import date
from decimal import Decimal

import pytest
from camtdata import KONTO, KUNDE_IBAN, Tx, camt052, camt053

from auvo_erp_bank import camt
from auvo_erp_bank.matching import (
    format_iban,
    iban_valid,
    mentions_skonto,
    name_key,
    text_names_ref,
)

DAY = date(2026, 12, 3)


def test_camt053_mit_saldo_und_richtungen():
    data = camt053(
        [
            Tx("116.62", DAY, text="R202600010 abzgl. 2% Skonto"),
            Tx("49.90", DAY, name="Stromversorger AG", debit=True),
            Tx("10.00", DAY, status="PDNG"),
        ],
        balance=("1234.56", DAY),
    )
    s = camt.parse(data)
    assert (s.type, s.version, s.iban, s.currency, s.owner) == (
        "053",
        "08",
        KONTO,
        "EUR",
        "Testfirma",
    )
    assert s.closing_balance == (Decimal("1234.56"), DAY)
    first, second, third = s.entries
    assert first.amount == Decimal("116.62") and first.counterparty_iban == KUNDE_IBAN
    assert first.counterparty_name == "Musterfirma GmbH"
    assert first.remittance == "R202600010 abzgl. 2% Skonto"
    assert first.end_to_end == ""  # NOTPROVIDED
    assert (first.booking_date, first.status, first.info) == (DAY, "BOOK", "GUTSCHRIFT")
    assert second.amount == Decimal("-49.90") and second.counterparty_name == "Stromversorger AG"
    assert third.status == "PDNG"


def test_camt052_alte_version_latin1_und_gleiche_pruefsumme():
    tx = Tx("238.00", DAY, name="Müller, Jörg", text="Rechnung R2026-00011 Danke")
    old = camt.parse(camt052([tx], encoding="ISO-8859-1"))
    assert old.type == "052" and old.version == "02"
    assert old.entries[0].counterparty_name == "Müller, Jörg"
    new = camt.parse(camt053([tx]))
    # derselbe Umsatz in CAMT.052 und CAMT.053: gleiche Prüfsumme
    assert camt.entry_hashes("salz", KONTO, old.entries) == camt.entry_hashes(
        "salz", KONTO, new.entries
    )
    # anderer Zufallswert des Kontos: andere Prüfsumme
    assert camt.entry_hash("salz", KONTO, old.entries[0]) != camt.entry_hash(
        "anders", KONTO, old.entries[0]
    )


def test_gleiche_buchungen_bleiben_zwei():
    tx = Tx("5.00", DAY, text="Kaffee")
    s = camt.parse(camt053([tx, tx]))
    a, b = camt.entry_hashes("salz", KONTO, s.entries)
    assert a != b


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"kein xml",
        b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><Document/>',
        b'<Document xmlns="urn:iso:std:iso:20022:tech:xsd:pain.001.001.03"/>',
        "<a/>".encode("utf-16"),
    ],
)
def test_keine_kontoauszuege(data):
    with pytest.raises(camt.CamtError, match="kein Kontoauszug|leer"):
        camt.parse(data)


def test_mehrere_konten_abgelehnt():
    one = camt053([Tx("1.00", DAY)]).decode()
    second_stmt = one[one.index("<Stmt>") : one.index("</Stmt>") + 7].replace(KONTO, KUNDE_IBAN)
    data = one.replace("</Stmt>", "</Stmt>" + second_stmt, 1).encode()
    with pytest.raises(camt.CamtError, match="mehrere Konten"):
        camt.parse(data)


def test_rueckbuchung_dreht_die_richtung():
    data = camt053([Tx("20.00", DAY, debit=True)]).replace(
        b"<Sts>", b"<RvslInd>true</RvslInd><Sts>"
    )
    assert camt.parse(data).entries[0].amount == Decimal("20.00")


def test_rechnungsnummer_im_verwendungszweck():
    assert text_names_ref("Rechnung R202600010 vom 1.12.", "R202600010")
    assert text_names_ref("RE R2026-00010", "R202600010")
    assert text_names_ref("Rechnung 2.606.009", "2606009")
    assert not text_names_ref("R2026000101", "R202600010")
    assert not text_names_ref("XR202600010", "R202600010")
    assert not text_names_ref("Nr 1234", "1234")  # zu kurz
    assert not text_names_ref("ABCDEF", "ABCDEF")  # ohne Ziffer


def test_namen_iban_skonto():
    assert name_key("Erika Mustermann") == name_key("MUSTERMANN, ERIKA") != ""
    assert name_key("Jörg Müller") == name_key("MUELLER JOERG")
    assert name_key("AB") == ""
    assert iban_valid("DE89 3704 0044 0532 0130 00")
    assert not iban_valid("DE89370400440532013001")
    assert format_iban("de89370400440532013000") == "DE89 3704 0044 0532 0130 00"
    assert mentions_skonto("abzgl. 2 % SKONTO") and not mentions_skonto("Rechnung R1")
