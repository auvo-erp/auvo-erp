"""Rechnungsimport (seit 0.9, vorher Modul `auvo-erp-rechnungsimport`): Lieferantenrechnungen aus
Upload und Postfach einlesen und als Entwurf anlegen.

Erkannt werden E-Rechnungen (XRechnung, ZUGFeRD/Factur-X, Peppol; CII und UBL) exakt und PDFs
mit Textebene per Heuristik (keine OCR). Dubletten (gleiche Datei, gleiche Nummer und Betrag beim
selben Lieferanten) werden angehalten. Entwürfe entstehen über `..public` wie bei anderen Modulen.
"""
