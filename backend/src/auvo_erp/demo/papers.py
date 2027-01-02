"""Erfundene Papiere für die Beispieldaten: Lieferantenrechnungen als PDF und ein Kontoauszug."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from xml.sax.saxutils import escape


def iban(number: int) -> str:
    """Gültig gebaute IBAN zu einer Bankleitzahl, die es nicht gibt (nur Neunen)."""
    bban = f"{99999999:08}{number:010}"
    check = 98 - int(f"{bban}131400") % 97
    return f"DE{check:02}{bban}"


def pdf(lines: Sequence[str]) -> bytes:
    """Einseitiges PDF mit Textzeilen; die erste groß."""

    def text(value: str) -> bytes:
        raw = value.encode("cp1252", "replace")
        for char in (b"\\", b"(", b")"):
            raw = raw.replace(char, b"\\" + char)
        return raw

    body = b"BT /F1 16 Tf 60 780 Td 18 TL (" + text(lines[0]) + b") Tj /F1 10 Tf T* "
    body += b" ".join(b"T* (" + text(line) + b") Tj" for line in lines[1:]) + b" ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(body), body),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    out = b"%PDF-1.4\n"
    offsets = []
    for number, content in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, content)
    start = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer << /Size %d /Root 1 0 R >>\n" % (len(objects) + 1)
    return out + b"startxref\n%d\n%%%%EOF\n" % start


@dataclass
class Booking:
    day: date
    amount: Decimal  # negativ: Ausgang
    name: str
    iban: str
    text: str


def statement(bookings: Sequence[Booking], *, account: str, balance: Decimal, on: date) -> bytes:
    """Kontoauszug im Format CAMT.053."""

    def entry(b: Booking) -> str:
        role, mark = ("Dbtr", "CRDT") if b.amount > 0 else ("Cdtr", "DBIT")
        return (
            f'<Ntry><Amt Ccy="EUR">{abs(b.amount):.2f}</Amt><CdtDbtInd>{mark}</CdtDbtInd>'
            f"<Sts><Cd>BOOK</Cd></Sts><BookgDt><Dt>{b.day}</Dt></BookgDt>"
            f"<ValDt><Dt>{b.day}</Dt></ValDt><NtryDtls><TxDtls>"
            f"<RltdPties><{role}><Pty><Nm>{escape(b.name)}</Nm></Pty></{role}>"
            f"<{role}Acct><Id><IBAN>{b.iban}</IBAN></Id></{role}Acct></RltdPties>"
            f"<RmtInf><Ustrd>{escape(b.text)}</Ustrd></RmtInf></TxDtls></NtryDtls></Ntry>"
        )

    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.08"><BkToCstmrStmt>'
        "<GrpHdr><MsgId>BEISPIEL</MsgId></GrpHdr><Stmt><Id>1</Id>"
        f"<Acct><Id><IBAN>{account}</IBAN></Id><Ccy>EUR</Ccy></Acct>"
        "<Bal><Tp><CdOrPrtry><Cd>CLBD</Cd></CdOrPrtry></Tp>"
        f'<Amt Ccy="EUR">{abs(balance):.2f}</Amt>'
        f"<CdtDbtInd>{'DBIT' if balance < 0 else 'CRDT'}</CdtDbtInd><Dt><Dt>{on}</Dt></Dt></Bal>"
        + "".join(map(entry, bookings))
        + "</Stmt></BkToCstmrStmt></Document>"
    ).encode()
