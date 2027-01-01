"""Mitgelieferte Standardvorlagen, im Code erzeugt (keine Binärdateien im Repository).

Aufbau nach DIN 5008 (Form B) in groben Zügen: Logo oben rechts, Absenderzeile und
Anschrift im Fensterbereich, Ort und Datum, Betreff, Text, Gruß; Fußzeile mit Firmen-,
Steuer- und Bankdaten. Wer eine eigene Gestaltung will, lädt sie als .odt hoch.
"""

import io
import struct
import zipfile
import zlib

from .odt import MIMETYPE

_NS = (
    'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
    'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
    'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
    'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
    'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" '
    'xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" '
    'xmlns:xlink="http://www.w3.org/1999/xlink" '
    'xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0" '
    'office:version="1.3"'
)


def _png_placeholder() -> bytes:
    """1×1 Pixel, transparent: Platzhalter für das Logo, bis es ersetzt wird."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0)
    idat = zlib.compress(b"\x00\x00\x00\x00\x00")
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def _odt(content_body: str, styles: str, auto_styles: str = "") -> bytes:
    content = (
        f'<?xml version="1.0" encoding="UTF-8"?>\n<office:document-content {_NS}>'
        f"<office:automatic-styles>{auto_styles}</office:automatic-styles>"
        f"<office:body><office:text>{content_body}</office:text></office:body>"
        "</office:document-content>"
    )
    manifest = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" '
        'manifest:version="1.3">\n'
        f' <manifest:file-entry manifest:full-path="/" manifest:media-type="{MIMETYPE}"/>\n'
        ' <manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>\n'
        ' <manifest:file-entry manifest:full-path="styles.xml" manifest:media-type="text/xml"/>\n'
        ' <manifest:file-entry manifest:full-path="Pictures/logo.png" '
        'manifest:media-type="image/png"/>\n'
        "</manifest:manifest>"
    )
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr(zipfile.ZipInfo("mimetype"), MIMETYPE, zipfile.ZIP_STORED)
        zf.writestr("content.xml", content, zipfile.ZIP_DEFLATED)
        zf.writestr("styles.xml", styles, zipfile.ZIP_DEFLATED)
        zf.writestr("Pictures/logo.png", _png_placeholder(), zipfile.ZIP_DEFLATED)
        zf.writestr("META-INF/manifest.xml", manifest, zipfile.ZIP_DEFLATED)
    return out.getvalue()


def _styles(footer: str) -> str:
    """Seite A4, Schrift Liberation Sans, Absätze und Fußzeile."""
    return (
        f'<?xml version="1.0" encoding="UTF-8"?>\n<office:document-styles {_NS}>'
        "<office:font-face-decls>"
        '<style:font-face style:name="Liberation Sans"'
        ' svg:font-family="&apos;Liberation Sans&apos;" style:font-family-generic="swiss"/>'
        "</office:font-face-decls>"
        "<office:styles>"
        '<style:default-style style:family="paragraph">'
        '<style:paragraph-properties fo:margin-top="0cm" fo:margin-bottom="0cm"/>'
        '<style:text-properties style:font-name="Liberation Sans" fo:font-size="10.5pt"'
        ' fo:language="de" fo:country="DE"/>'
        "</style:default-style>"
        '<style:style style:name="Standard" style:family="paragraph"/>'
        '<style:style style:name="Absender" style:family="paragraph">'
        '<style:paragraph-properties fo:margin-bottom="0.2cm"/>'
        '<style:text-properties fo:font-size="7pt" style:text-underline-style="solid"'
        ' style:text-underline-width="auto" style:text-underline-color="font-color"/>'
        "</style:style>"
        '<style:style style:name="Datum" style:family="paragraph">'
        '<style:paragraph-properties fo:text-align="end" fo:margin-top="1.2cm"'
        ' fo:margin-bottom="0.8cm"/>'
        "</style:style>"
        '<style:style style:name="Betreff" style:family="paragraph">'
        '<style:paragraph-properties fo:margin-bottom="0.8cm"/>'
        '<style:text-properties fo:font-weight="bold"/>'
        "</style:style>"
        '<style:style style:name="Text" style:family="paragraph">'
        '<style:paragraph-properties fo:margin-bottom="0.42cm" fo:line-height="125%"/>'
        "</style:style>"
        '<style:style style:name="Fuss" style:family="paragraph">'
        '<style:text-properties fo:font-size="7.5pt" fo:color="#555555"/>'
        "</style:style>"
        "</office:styles>"
        "<office:automatic-styles>"
        '<style:page-layout style:name="A4">'
        '<style:page-layout-properties fo:page-width="21cm" fo:page-height="29.7cm"'
        ' fo:margin-top="1.5cm" fo:margin-bottom="1cm" fo:margin-left="2.5cm"'
        ' fo:margin-right="2cm"/>'
        '<style:footer-style><style:header-footer-properties fo:min-height="1.6cm"'
        ' fo:margin-top="0.5cm"/></style:footer-style>'
        "</style:page-layout>"
        '<style:style style:name="FussTabelle" style:family="table">'
        '<style:table-properties style:width="16.5cm" table:align="left"/>'
        "</style:style>"
        "</office:automatic-styles>"
        "<office:master-styles>"
        '<style:master-page style:name="Standard" style:page-layout-name="A4">'
        f"<style:footer>{footer}</style:footer>"
        "</style:master-page>"
        "</office:master-styles>"
        "</office:document-styles>"
    )


def _p(style: str, text: str) -> str:
    return f'<text:p text:style-name="{style}">{text}</text:p>'


def _footer() -> str:
    cols = [
        [
            "{mycompany_name}",
            "{mycompany_address}",
            "{mycompany_zip} {mycompany_town}",
            "Inhaber: {mycompany_managers}",
        ],
        [
            "Tel. {mycompany_phone}",
            "{mycompany_email}",
            "{mycompany_web}",
            "St.-Nr. {mycompany_idprof1}",
        ],
        [
            "{object_bank_label}",
            "IBAN {object_bank_iban}",
            "BIC {object_bank_bic}",
            "USt-IdNr. {mycompany_vatnumber}",
        ],
    ]
    cells = "".join(
        '<table:table-cell office:value-type="string">'
        + "".join(_p("Fuss", line) for line in col)
        + "</table:table-cell>"
        for col in cols
    )
    return (
        '<table:table table:name="Fuss" table:style-name="FussTabelle">'
        '<table:table-column table:number-columns-repeated="3"/>'
        f"<table:table-row>{cells}</table:table-row>"
        "</table:table>"
    )


def letter() -> bytes:
    """Brief an Kunden: Platzhalter object_date, object_subject, object_text."""
    logo = (
        '<text:p text:style-name="Standard">'
        '<draw:frame draw:name="logo" text:anchor-type="paragraph" svg:x="11.5cm" svg:y="0cm"'
        ' svg:width="5cm" svg:height="2cm" draw:z-index="0">'
        '<draw:image xlink:href="Pictures/logo.png" xlink:type="simple" xlink:show="embed"'
        ' xlink:actuate="onLoad"/>'
        "</draw:frame></text:p>"
    )
    body = "".join(
        [
            logo,
            _p("Text", ""),
            _p("Text", ""),
            _p(
                "Absender",
                "{mycompany_name} · {mycompany_address} · {mycompany_zip} {mycompany_town}",
            ),
            _p("Standard", "{company_name}"),
            _p("Standard", "{contact_fullname}"),
            _p("Standard", "{company_address}"),
            _p("Standard", "{company_zip} {company_town}"),
            _p("Standard", "{company_country}"),
            _p("Datum", "{mycompany_town}, {object_date}"),
            _p("Betreff", "{object_subject}"),
            _p("Text", "{contact_salutation},"),
            _p("Text", "{object_text}"),
            _p("Text", "Mit freundlichen Grüßen"),
            _p("Standard", ""),
            _p("Standard", "{myuser_fullname}"),
            _p("Standard", "{mycompany_name}"),
        ]
    )
    return _odt(body, _styles(_footer()))
