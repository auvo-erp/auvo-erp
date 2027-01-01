"""Mailtext zerlegen: Kopfzeilen, Körper und Anhänge aus Rohdaten (IMAP) oder Feldern (JMAP).

Beide Protokolle liefern dasselbe `ParsedMail`; der Abgleich speichert es dann einheitlich.
Die Erkennung einer Mail über Protokolle und Geräte hinweg läuft über den Message-ID-Header,
sonst über die Prüfsumme des Rohteils.
"""

import hashlib
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import getaddresses, parsedate_to_datetime


@dataclass
class ParsedAttachment:
    filename: str
    content_type: str
    data: bytes
    is_inline: bool = False
    cid: str | None = None


@dataclass
class ParsedMail:
    dedupe_key: str
    message_id_header: str | None = None
    in_reply_to: str | None = None
    references_header: str | None = None
    sender_addr: str | None = None
    sender_name: str | None = None
    to_addrs: list[str] = field(default_factory=list)
    cc_addrs: list[str] = field(default_factory=list)
    bcc_addrs: list[str] = field(default_factory=list)  # nur in eigenen Entwürfen
    subject: str | None = None
    received_at: datetime | None = None
    body_text: str = ""
    body_html: str | None = None
    size: int = 0
    seen: bool = False
    flagged: bool = False
    attachments: list[ParsedAttachment] = field(default_factory=list)
    raw: bytes | None = None


def _addrs(values: list[str]) -> tuple[str | None, str | None, list[str]]:
    """(erste Adresse, erster Name, alle Adressen) aus Kopfzeilen-Werten."""
    pairs = [(n.strip(), a.strip()) for n, a in getaddresses(values) if a.strip()]
    first_name = pairs[0][0] if pairs and pairs[0][0] else None
    first_addr = pairs[0][1].lower() if pairs else None
    return first_addr, first_name, [a.lower() for _n, a in pairs]


def _date(value) -> datetime | None:
    try:
        dt = parsedate_to_datetime(value) if value else None
    except (TypeError, ValueError):
        return None
    if dt is not None and dt.tzinfo is None:
        dt = dt.astimezone(UTC)
    return dt


def _part_text(part) -> str:
    payload = part.get_payload(decode=True)
    if payload is None:
        content = part.get_content()
        return content if isinstance(content, str) else ""
    charset = part.get_content_charset() or "utf-8"
    return payload.decode(charset, errors="replace")


class _TextExtractor:
    """REINER Text aus HTML: Skripte/Stile überspringen, Blockelemente als Zeilenumbrüche."""

    BLOCKS = {"p", "div", "tr", "li", "br", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote"}

    def __init__(self) -> None:
        from html.parser import HTMLParser

        outer = self

        class Parser(HTMLParser):
            def __init__(self):
                super().__init__(convert_charrefs=True)
                self.skip = 0
                self.parts: list[str] = []

            def handle_starttag(self, tag, attrs):  # noqa: ANN001
                if tag in ("script", "style"):
                    self.skip += 1
                elif tag == "br":
                    self.parts.append("\n")
                elif tag in outer.BLOCKS:
                    self.parts.append("\n")

            def handle_endtag(self, tag):  # noqa: ANN001
                if tag in ("script", "style") and self.skip:
                    self.skip -= 1
                elif tag in outer.BLOCKS and tag != "br":
                    self.parts.append("\n")

            def handle_data(self, data):  # noqa: ANN001
                if not self.skip:
                    self.parts.append(data)

        self._parser = Parser()

    def text(self, html_text: str) -> str:
        self._parser.feed(html_text)
        raw = "".join(self._parser.parts)
        lines = [" ".join(line.split()) for line in raw.splitlines()]
        return "\n".join(line for line in lines if line.strip()).strip()


def html_to_text(html_text: str) -> str:
    """Lesbarer Text aus HTML (Fallback für Mails ohne Textteil)."""
    if not html_text:
        return ""
    return _TextExtractor().text(html_text)


def clean_message_id(value: str | None) -> str | None:
    if not value:
        return None
    text = value.strip().strip("<>").strip()
    return text or None


def reference_ids(value: str | None) -> list[str]:
    """Message-IDs aus `References` ohne spitze Klammern, ohne Doppelte."""
    text = value or ""
    return list(dict.fromkeys(re.findall(r"<([^<>\s]+)>", text) or text.split()))


def parse_raw(raw: bytes) -> ParsedMail:
    """Rohmail (IMAP) zerlegen."""
    import email
    import email.policy

    msg: EmailMessage = email.message_from_bytes(raw, policy=email.policy.default)  # type: ignore[assignment]
    sender_addr, sender_name, _ = _addrs([str(msg.get("From") or "")])
    _, _, to_addrs = _addrs([str(msg.get("To") or "")])
    _, _, cc_addrs = _addrs([str(msg.get("Cc") or "")])
    _, _, bcc_addrs = _addrs([str(msg.get("Bcc") or "")])
    message_id = clean_message_id(str(msg.get("Message-ID") or "") or None)
    out = ParsedMail(
        dedupe_key=message_id or ("sha256:" + hashlib.sha256(raw).hexdigest()),
        message_id_header=message_id,
        in_reply_to=clean_message_id(str(msg.get("In-Reply-To") or "") or None),
        references_header=" ".join(reference_ids(str(msg.get("References") or ""))) or None,
        sender_addr=sender_addr,
        sender_name=sender_name,
        to_addrs=to_addrs,
        cc_addrs=cc_addrs,
        bcc_addrs=bcc_addrs,
        subject=" ".join(str(msg.get("Subject") or "").split()) or None,
        received_at=_date(msg.get("Date")),
        size=len(raw),
        raw=raw,
    )
    for part in msg.walk():
        if part.is_multipart():
            continue
        disposition = str(part.get("Content-Disposition") or "")
        filename = part.get_filename()
        ctype = part.get_content_type()
        if ctype == "text/plain" and not filename and not out.body_text:
            out.body_text = _part_text(part)
            continue
        if ctype == "text/html" and not filename and out.body_html is None:
            out.body_html = _part_text(part)
            continue
        is_attachment = bool(filename) or "attachment" in disposition.lower()
        if not is_attachment and ctype.startswith("text/"):
            continue
        data = part.get_payload(decode=True)
        if not isinstance(data, bytes):
            continue
        cid = part.get("Content-ID")
        out.attachments.append(
            ParsedAttachment(
                filename=filename or "anhang",
                content_type=ctype,
                data=data,
                is_inline=bool(cid) and "attachment" not in disposition.lower(),
                cid=cid.strip().strip("<>") if cid else None,
            )
        )
    if not out.body_text and out.body_html:
        out.body_text = html_to_text(out.body_html)
    return out
