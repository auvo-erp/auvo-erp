"""Erfundene Kontoauszüge für Tests (keine echten Daten)."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from xml.sax.saxutils import escape

KONTO = "DE89370400440532013000"  # Beispiel-IBAN mit gültiger Prüfziffer
KUNDE_IBAN = "DE02120300000000202051"
PRIVAT_IBAN = "DE02500105170137075030"


@dataclass
class Tx:
    amount: Decimal | str
    booked: date
    name: str = "Musterfirma GmbH"
    iban: str = KUNDE_IBAN
    text: str = ""
    debit: bool = False
    status: str = "BOOK"
    e2e: str = "NOTPROVIDED"
    currency: str = "EUR"


def camt053(txs: list[Tx], *, iban: str = KONTO, version: str = "08", balance=None) -> bytes:
    """CAMT.053 ab 001.08 (Name unter <Pty>)."""
    bal = ""
    if balance is not None:
        value, on = balance
        bal = (
            "<Bal><Tp><CdOrPrtry><Cd>CLBD</Cd></CdOrPrtry></Tp>"
            f'<Amt Ccy="EUR">{abs(Decimal(value)):.2f}</Amt>'
            f"<CdtDbtInd>{'DBIT' if Decimal(value) < 0 else 'CRDT'}</CdtDbtInd>"
            f"<Dt><Dt>{on.isoformat()}</Dt></Dt></Bal>"
        )
    entries = "".join(_ntry(t, pty=True) for t in txs)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.{version}">'
        "<BkToCstmrStmt><GrpHdr><MsgId>TEST1</MsgId></GrpHdr><Stmt><Id>1</Id>"
        f"<Acct><Id><IBAN>{iban}</IBAN></Id><Ccy>EUR</Ccy><Ownr><Nm>Testfirma</Nm></Ownr></Acct>"
        f"{bal}{entries}</Stmt></BkToCstmrStmt></Document>"
    ).encode()


def camt052(txs: list[Tx], *, iban: str = KONTO, encoding: str = "UTF-8") -> bytes:
    """CAMT.052 001.02 (Name direkt unter <Dbtr>), wahlweise ISO-8859-1."""
    entries = "".join(_ntry(t, pty=False) for t in txs)
    text = (
        f'<?xml version="1.0" encoding="{encoding}"?>'
        '<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.052.001.02">'
        "<BkToCstmrAcctRpt><GrpHdr><MsgId>TEST2</MsgId></GrpHdr><Rpt><Id>1</Id>"
        f"<Acct><Id><IBAN>{iban}</IBAN></Id><Ccy>EUR</Ccy></Acct>{entries}</Rpt>"
        "</BkToCstmrAcctRpt></Document>"
    )
    return text.encode("latin-1" if encoding.upper().startswith("ISO") else "utf-8")


def _ntry(t: Tx, pty: bool) -> str:
    role = "Cdtr" if t.debit else "Dbtr"
    name = f"<Pty><Nm>{escape(t.name)}</Nm></Pty>" if pty else f"<Nm>{escape(t.name)}</Nm>"
    return (
        f'<Ntry><Amt Ccy="{t.currency}">{Decimal(t.amount):.2f}</Amt>'
        f"<CdtDbtInd>{'DBIT' if t.debit else 'CRDT'}</CdtDbtInd>"
        f"<Sts><Cd>{t.status}</Cd></Sts>"
        f"<BookgDt><Dt>{t.booked.isoformat()}</Dt></BookgDt>"
        f"<ValDt><Dt>{t.booked.isoformat()}</Dt></ValDt>"
        "<NtryDtls><TxDtls>"
        f"<Refs><EndToEndId>{t.e2e}</EndToEndId></Refs>"
        f"<RltdPties><{role}>{name}</{role}><{role}Acct><Id><IBAN>{t.iban}</IBAN></Id>"
        f"</{role}Acct></RltdPties>"
        f"<RmtInf><Ustrd>{escape(t.text)}</Ustrd></RmtInf>"
        "</TxDtls></NtryDtls>"
        "<AddtlNtryInf>GUTSCHRIFT</AddtlNtryInf></Ntry>"
    )
