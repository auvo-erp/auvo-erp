"""GiroCode (EPC-QR, European Payments Council): Überweisung per Banking-App scannen.

Inhalt nach EPC069-12 Version 002: Empfänger, IBAN, BIC (optional), Betrag in Euro und
Verwendungszweck. Erzeugt lokal mit segno (keine Anfrage an Dritte).
"""

import io
from decimal import Decimal

from segno import helpers

from ..iban import format_iban, iban_valid  # noqa: F401 – auch von hier importiert
from .odt import Image


def _qr(*, name: str, iban: str, amount: Decimal, text: str, bic: str | None):
    if not Decimal("0.01") <= amount <= Decimal("999999999.99"):
        raise ValueError("Betrag für den GiroCode muss zwischen 0,01 und 999.999.999,99 € liegen")
    return helpers.make_epc_qr(
        name=name[:70],
        iban=iban.replace(" ", "").upper(),
        amount=amount,
        text=text[:140],
        bic=(bic or "").replace(" ", "").upper() or None,
    )


def girocode(*, name: str, iban: str, amount: Decimal, text: str, bic: str | None = None) -> Image:
    """GiroCode als PNG. Betrag 0,01 bis 999.999.999,99 €, Verwendungszweck höchstens 140."""
    qr = _qr(name=name, iban=iban, amount=amount, text=text, bic=bic)
    buf = io.BytesIO()
    qr.save(buf, kind="png", scale=8, border=4)
    return Image(buf.getvalue(), "image/png")


def girocode_svg(
    *, name: str, iban: str, amount: Decimal, text: str, bic: str | None = None
) -> str:
    """GiroCode als SVG-Data-URI (für `<img src>` in der Oberfläche); Grenzen wie `girocode`."""
    qr = _qr(name=name, iban=iban, amount=amount, text=text, bic=bic)
    # weißer Hintergrund: auf dunkler Oberfläche sonst nicht scanbar
    return qr.svg_data_uri(scale=6, border=4, dark="#000", light="#fff")
