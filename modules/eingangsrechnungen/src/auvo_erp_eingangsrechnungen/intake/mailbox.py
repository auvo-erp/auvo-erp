"""Postfach abholen (Hintergrundaufgabe „postfach“, alle 5 Minuten im Worker).

Ablauf je Lauf: höchstens 25 Mails aus dem Eingangsordner holen (ohne sie als gelesen zu
markieren), je Mail die PDF- und XML-Anhänge einlesen und auswerten, festschreiben, dann die
Mail verschieben: mit Anhängen nach „Verarbeitet“, ohne nach „Ohne Rechnung“. Scheitert das
Verschieben, holt der nächste Lauf die Mail erneut; sie wird an der Message-ID erkannt und nur
noch verschoben.

Nur IMAP über TLS mit Zertifikatsprüfung. imaplib blockiert und läuft deshalb in einem Thread.
"""

import asyncio
import email
import email.policy
import hashlib
import imaplib
import logging
import re
import ssl
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from email.message import EmailMessage
from email.utils import parsedate_to_datetime

from auvo_erp import core_api
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..settings import PurchaseSettings
from . import einvoice, service
from .extract import embedded_xml
from .models import PurchaseImport

log = logging.getLogger("auvo_erp.eingangsrechnungen.import")

BATCH = 25
MAX_MAIL_SIZE = 60 * 1024 * 1024
MAX_ATTACHED_PDFS = 10
# Sekunden je Mail zum Auswerten; danach bleiben die übrigen Dateien unausgewertet liegen. Muss mit
# dem Lesen einer Datei unter der Grenze der Hintergrundaufgabe bleiben (10 Minuten).
MAIL_BUDGET = 240
TIMEOUT = 60


def _connect(host: str, port: int) -> imaplib.IMAP4:
    return imaplib.IMAP4_SSL(host, port, ssl_context=ssl.create_default_context(), timeout=TIMEOUT)


# in Tests ersetzt
connect: Callable[[str, int], imaplib.IMAP4] = _connect


class MailboxError(RuntimeError):
    pass


def encode_folder(name: str) -> str:
    """Ordnername für IMAP: modifiziertes UTF-7 (RFC 3501) und in Anführungszeichen."""
    out, buf = [], []

    def flush():
        if buf:
            raw = "".join(buf).encode("utf-16-be")
            import base64

            b64 = base64.b64encode(raw).decode().rstrip("=").replace("/", ",")
            out.append(f"&{b64}-")
            buf.clear()

    for ch in name:
        if 0x20 <= ord(ch) <= 0x7E:
            flush()
            out.append("&-" if ch == "&" else ch)
        else:
            buf.append(ch)
    flush()
    text = "".join(out).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{text}"'


def _ok(result: tuple, what: str):
    typ, data = result
    if typ != "OK":
        detail = b" ".join(d for d in data if isinstance(d, bytes)).decode(errors="replace")
        raise MailboxError(f"{what}: {detail or typ}")
    return data


def _login(conf: PurchaseSettings) -> imaplib.IMAP4:
    try:
        m = connect(conf.import_imap_host or "", conf.import_imap_port)
    except (OSError, imaplib.IMAP4.error) as exc:
        raise MailboxError(f"Verbindung zu {conf.import_imap_host} gescheitert: {exc}") from exc
    try:
        password = conf.import_imap_password.get_secret_value() if conf.import_imap_password else ""
        m.login(conf.import_imap_user or "", password)
    except imaplib.IMAP4.error as exc:
        _logout(m)
        raise MailboxError("Anmeldung am Postfach gescheitert") from exc
    return m


def _logout(m: imaplib.IMAP4) -> None:
    try:
        m.logout()
    except Exception:  # noqa: BLE001 – Verbindung ist ohnehin am Ende
        pass


def fetch(conf: PurchaseSettings, limit: int = BATCH) -> list[tuple[bytes, bytes | None]]:
    """(UID, Mail) aus dem Eingangsordner; zu große Mails mit None."""
    m = _login(conf)
    try:
        _ok(m.select(encode_folder(conf.import_folder_inbox)), "Ordner öffnen")
        uids = _ok(m.uid("SEARCH", None, "ALL"), "Suchen")[0].split()[:limit]
        out = []
        for uid in uids:
            data = _ok(m.uid("FETCH", uid, "(RFC822.SIZE)"), "Größe lesen")
            size = re.search(rb"RFC822\.SIZE (\d+)", data[0] if data and data[0] else b"")
            if size and int(size[1]) > MAX_MAIL_SIZE:
                out.append((uid, None))
                continue
            data = _ok(m.uid("FETCH", uid, "(BODY.PEEK[])"), "Mail lesen")
            raw = next((d[1] for d in data if isinstance(d, tuple)), None)
            if raw:
                out.append((uid, raw))
        return out
    finally:
        _logout(m)


def move(conf: PurchaseSettings, moves: list[tuple[bytes, str]]) -> None:
    """Mails in ihre Zielordner verschieben; fehlende Ordner werden angelegt."""
    if not moves:
        return
    m = _login(conf)
    try:
        _ok(m.select(encode_folder(conf.import_folder_inbox)), "Ordner öffnen")
        for folder in {f for _uid, f in moves}:
            m.create(encode_folder(folder))  # gibt es ihn schon, meldet der Server NO
        can_move = b"MOVE" in {c.encode() if isinstance(c, str) else c for c in m.capabilities}
        expunge = False
        for uid, folder in moves:
            target = encode_folder(folder)
            if can_move:
                _ok(m.uid("MOVE", uid, target), f"Verschieben nach {folder}")
            else:
                _ok(m.uid("COPY", uid, target), f"Kopieren nach {folder}")
                _ok(m.uid("STORE", uid, "+FLAGS", "(\\Deleted)"), "Löschen markieren")
                expunge = True
        if expunge:
            m.expunge()
    finally:
        _logout(m)


# ---------- Mail auswerten ----------


@dataclass
class MailFile:
    filename: str
    data: bytes
    kind: str  # pdf | xml


@dataclass
class ParsedMail:
    message_id: str
    sender: str | None
    subject: str | None
    received_at: datetime | None
    files: list[MailFile] = field(default_factory=list)


def parse_mail(raw: bytes) -> ParsedMail:
    msg: EmailMessage = email.message_from_bytes(raw, policy=email.policy.default)  # type: ignore[assignment]
    message_id = (msg.get("Message-ID") or "").strip() or (
        "sha256:" + hashlib.sha256(raw).hexdigest()
    )
    try:
        received = parsedate_to_datetime(msg["Date"]) if msg["Date"] else None
    except (TypeError, ValueError):
        received = None
    if received is not None and received.tzinfo is None:
        received = received.astimezone()
    out = ParsedMail(
        message_id=message_id,
        sender=str(msg.get("From") or "") or None,
        subject=str(msg.get("Subject") or "") or None,
        received_at=received,
    )
    for part in msg.walk():
        if part.is_multipart():
            continue
        filename = part.get_filename() or ""
        ctype = part.get_content_type()
        looks = ctype in (
            "application/pdf",
            "application/xml",
            "text/xml",
        ) or filename.lower().endswith((".pdf", ".xml"))
        if not looks:
            continue
        data = part.get_payload(decode=True)
        if not isinstance(data, bytes):
            continue
        if kind := invoice_kind(data):
            out.files.append(MailFile(filename or f"anhang.{kind}", data, kind))
    return out


def invoice_kind(data: bytes) -> str | None:
    """pdf oder xml; andere XML-Dateien (Signaturen, Bestellungen) sind keine Rechnung."""
    kind = service.sniff(data)
    return None if kind == "xml" and einvoice.parse_einvoice(data) is None else kind


def group_files(files: list[MailFile]) -> list[tuple[MailFile, list[MailFile]]]:
    """Belege einer Mail: Eine XRechnung mit PDFs ohne eigenes XML wird ein Beleg (das XML ist
    das Original, die PDFs Anlagen); sonst jede Datei für sich."""
    xmls = [f for f in files if f.kind == "xml"]
    pdfs = [f for f in files if f.kind == "pdf"]
    # viele PDFs neben einem XML gehören nicht zusammen (und jedes zu lesen dauert)
    if (
        len(xmls) == 1
        and 0 < len(pdfs) <= MAX_ATTACHED_PDFS
        and not any(embedded_xml(p.data) for p in pdfs)
    ):
        return [(xmls[0], pdfs)]
    return [(f, []) for f in files]


async def import_mail(session: AsyncSession, settings, raw: bytes) -> tuple[str, int]:
    """Mail einlesen; liefert (Zielordner-Schlüssel "done"|"none", Anzahl neuer Einträge)."""
    mail = await asyncio.to_thread(parse_mail, raw)
    seen = await session.scalar(
        select(PurchaseImport.id).where(PurchaseImport.message_id == mail.message_id).limit(1)
    )
    if seen is not None:
        return "done", 0
    if not mail.files:
        return "none", 0
    groups = await asyncio.to_thread(group_files, mail.files)
    meta = {
        "from": mail.sender,
        "subject": mail.subject,
        "message_id": mail.message_id,
        "received_at": mail.received_at,
    }
    count = 0
    start = time.monotonic()
    for main, extra in groups:
        try:
            async with session.begin_nested():
                imp = await service.add_import(
                    session,
                    settings,
                    filename=main.filename,
                    data=main.data,
                    source="mail",
                    mail=meta,
                    attachments=[(f.filename, f.data) for f in extra],
                )
        except service.Conflict:
            continue  # dieselbe Datei kam schon einmal (z. B. als Upload)
        except service.Invalid as exc:
            log.warning("Anhang %s übergangen: %s", main.filename, exc)
            continue
        count += 1
        if time.monotonic() - start > MAIL_BUDGET:
            service.postpone(imp)
            continue
        await service.process(session, settings, imp)
    return "done", count


async def postfach(session: AsyncSession, settings) -> int | None:
    """Hintergrundaufgabe: neue Mails abholen. Liefert die Zahl neuer Einträge."""
    conf = await core_api.module_settings(session, settings, PurchaseSettings)
    if not conf.import_fetch_enabled or not conf.import_imap_host:
        return None
    mails = await asyncio.to_thread(fetch, conf)
    folders = {"done": conf.import_folder_done, "none": conf.import_folder_no_invoice}
    moves: list[tuple[bytes, str]] = []
    count = 0
    for uid, raw in mails:
        if raw is None:
            log.warning("Mail %s größer als 60 MB: nach „%s“", uid, conf.import_folder_no_invoice)
            moves.append((uid, conf.import_folder_no_invoice))
            continue
        try:
            target, n = await import_mail(session, settings, raw)
            await session.commit()  # erst festschreiben, dann verschieben
        except Exception:
            # bleibt im Eingang und kommt im nächsten Lauf wieder; die anderen gehen weiter
            await session.rollback()
            log.exception("Mail %s ließ sich nicht einlesen", uid)
            continue
        moves.append((uid, folders[target]))
        count += n
    await asyncio.to_thread(move, conf, moves)
    return count
