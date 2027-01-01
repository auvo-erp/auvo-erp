"""Abgleich und Aktionen: Postfächer holen, Mails spiegeln, Parteien erkennen, senden.

Ablauf je Konto: Ordner vom Server holen und spiegeln, neue/geänderte Mails laden
(JMAP über Zustandsänderungen, IMAP über UIDs), Anhänge in der Dateiablage speichern,
Absender und Empfänger gegen Kundendaten prüfen, festschreiben. Der Aufrufer (Worker
oder Route) committet.
"""

import asyncio
import logging
import smtplib
import ssl
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import formatdate

from auvo_erp import core_api
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from .clients import (
    JMAP_ROLES,
    ConnConf,
    ImapClient,
    JmapClient,
    MailboxError,
    jmap_to_parsed,
)
from .models import (
    PASSWORD_PURPOSE,
    IncomingAttachment,
    IncomingMessage,
    MailAccountConfig,
    MailboxFolder,
    MessageLink,
)
from .parse import ParsedMail, parse_raw, reference_ids
from .settings import PosteingangSettings

log = logging.getLogger("auvo_erp.posteingang")
BATCH = 200


# ---------- Zugang ----------


def conf_for(app_settings, account: MailAccountConfig) -> ConnConf:
    return ConnConf(
        host=account.host,
        username=account.username,
        password=core_api.decrypt_text(app_settings, PASSWORD_PURPOSE, account.password_encrypted),
        imap_port=account.imap_port,
        jmap_url=account.jmap_url,
    )


async def get_account(session: AsyncSession, user_id: uuid.UUID) -> MailAccountConfig | None:
    return await session.scalar(
        select(MailAccountConfig).where(MailAccountConfig.user_id == user_id)
    )


def _protocols(account: MailAccountConfig) -> list[str]:
    if account.protocol == "jmap":
        return ["jmap"]
    if account.protocol == "imap":
        return ["imap"]
    return ["jmap", "imap"]


async def test_connection(app_settings, account: MailAccountConfig) -> tuple[str, int]:
    """Verbindung prüfen; liefert (Protokoll, Anzahl Ordner). Fehler auf Deutsch."""
    conf = conf_for(app_settings, account)
    errors: list[str] = []
    for proto in _protocols(account):
        try:
            if proto == "jmap":
                count = await asyncio.to_thread(JmapClient(conf).test)
            else:
                count = await asyncio.to_thread(ImapClient(conf).test)
            account.connected_protocol = proto
            account.last_error = None
            return proto, count
        except MailboxError as exc:
            errors.append(str(exc))
    raise MailboxError(" ".join(errors) or "Verbindung gescheitert")


def _client_for(app_settings, account: MailAccountConfig):
    conf = conf_for(app_settings, account)
    proto = account.connected_protocol or ("imap" if account.protocol == "imap" else "jmap")
    return proto, (ImapClient(conf) if proto == "imap" else JmapClient(conf))


# ---------- Spiegel ----------


async def _upsert_mailbox(
    session: AsyncSession,
    account: MailAccountConfig,
    server_id: str,
    name: str,
    role: str,
    parent_server_id: str | None = None,
) -> MailboxFolder:
    box = await session.scalar(
        select(MailboxFolder).where(
            MailboxFolder.account_id == account.id, MailboxFolder.server_id == server_id
        )
    )
    if box is None:
        box = MailboxFolder(
            account_id=account.id,
            server_id=server_id,
            name=name,
            role=role,
            parent_server_id=parent_server_id,
        )
        session.add(box)
    else:
        box.name, box.role, box.parent_server_id = name, role, parent_server_id
    await session.flush()
    return box


async def _recognize(session: AsyncSession, msg: IncomingMessage, parsed: ParsedMail) -> None:
    """Partei aus Absender/Empfängern erkennen: genau ein Treffer wird gesetzt, sonst Vorschlag."""
    seen: dict[uuid.UUID, core_api.EmailPartyMatch] = {}
    sender_match: core_api.EmailPartyMatch | None = None
    addresses = [parsed.sender_addr, *parsed.to_addrs, *parsed.cc_addrs]
    for addr in addresses:
        if not addr:
            continue
        for match in await core_api.party_by_email(session, addr):
            seen[match.party.id] = match
            if addr == parsed.sender_addr and sender_match is None:
                sender_match = match
    if len(seen) == 1:
        match = next(iter(seen.values()))
        msg.party_id = match.party.id
        msg.contact_id = match.contact_id
    elif sender_match is not None:
        msg.suggestion_party_id = sender_match.party.id


async def _inherit(session: AsyncSession, account: MailAccountConfig, msg: IncomingMessage) -> None:
    """Eine Antwort gehört zum selben Kunden und zu denselben Belegen wie ihre Vorgängerin."""
    if not msg.in_reply_to:
        return
    parent = await session.scalar(
        select(IncomingMessage)
        .where(
            IncomingMessage.account_id == account.id,
            IncomingMessage.message_id_header == msg.in_reply_to,
            IncomingMessage.id != msg.id,
        )
        .limit(1)
    )
    if parent is None:
        return
    if (
        msg.party_id is None
        and parent.party_id
        and not await core_api.party_locked(session, parent.party_id)
    ):
        if is_own(account, msg):
            msg.party_id, msg.contact_id = parent.party_id, parent.contact_id
            msg.suggestion_party_id = None
        elif msg.suggestion_party_id is None:
            msg.suggestion_party_id = parent.party_id
    for link in await session.scalars(
        select(MessageLink).where(MessageLink.message_id == parent.id)
    ):
        session.add(MessageLink(message_id=msg.id, kind=link.kind, doc_id=link.doc_id))


def is_own(account: MailAccountConfig, msg: IncomingMessage) -> bool:
    """Selbst geschrieben (nicht empfangen)?"""
    return (msg.sender_addr or "").lower() == account.email_address.lower()


async def _upsert_message(
    session: AsyncSession,
    app_settings,
    account: MailAccountConfig,
    mailbox: MailboxFolder | None,
    parsed: ParsedMail,
    server_id: str,
    *,
    imap_uid: int | None = None,
) -> tuple[IncomingMessage, bool]:
    msg = await session.scalar(
        select(IncomingMessage).where(
            IncomingMessage.account_id == account.id,
            IncomingMessage.dedupe_key == parsed.dedupe_key,
        )
    )
    is_new = msg is None
    if is_new:
        msg = IncomingMessage(
            account_id=account.id,
            dedupe_key=parsed.dedupe_key,
            status="new",
        )
        session.add(msg)
    msg.mailbox_id = mailbox.id if mailbox else msg.mailbox_id
    msg.server_id = server_id
    if imap_uid is not None:
        msg.imap_uid = imap_uid
    msg.message_id_header = parsed.message_id_header
    msg.in_reply_to = parsed.in_reply_to
    msg.references_header = parsed.references_header
    msg.sender_addr = parsed.sender_addr
    msg.sender_name = parsed.sender_name
    msg.to_addrs = parsed.to_addrs
    msg.cc_addrs = parsed.cc_addrs
    if parsed.bcc_addrs:  # die Kopie vom Server kennt die Blindkopie nicht
        msg.bcc_addrs = parsed.bcc_addrs
    msg.subject = parsed.subject
    msg.received_at = parsed.received_at
    msg.body_text = parsed.body_text or ""
    if parsed.body_html:
        msg.body_html = parsed.body_html
    msg.size = parsed.size
    msg.seen = parsed.seen
    msg.flagged = parsed.flagged
    await session.flush()
    if is_new:
        if parsed.raw:
            stored = await core_api.save_file(
                session,
                app_settings,
                filename="mail.eml",
                content_type="message/rfc822",
                purpose="incoming_mail",
                data=parsed.raw,
                created_by=account.user_id,
            )
            msg.raw_file_id = stored.id
        for pos, att in enumerate(parsed.attachments):
            stored = await core_api.save_file(
                session,
                app_settings,
                filename=att.filename,
                content_type=att.content_type,
                purpose="incoming_mail",
                data=att.data,
                created_by=account.user_id,
            )
            session.add(
                IncomingAttachment(
                    message_id=msg.id,
                    file_id=stored.id,
                    filename=att.filename,
                    content_type=att.content_type,
                    size=len(att.data),
                    position=pos,
                    is_inline=att.is_inline,
                    cid=att.cid,
                )
            )
        await _recognize(session, msg, parsed)
        await _inherit(session, account, msg)
    await session.flush()
    return msg, is_new


async def _prune_mailboxes(
    app_settings,
    session: AsyncSession,
    account: MailAccountConfig,
    keep_server_ids: set[str],
) -> None:
    """Lokale Ordner entfernen, die der Server nicht mehr meldet (z. B. in Thunderbird gelöscht).

    Zugehörige Nachrichten samt Dateien gehen mit; bei IMAP-Umbenennungen tauchen sie unter dem
    neuen Pfad über die Message-ID wieder auf, statt als Geist übrig zu bleiben.
    """
    stale = (
        await session.scalars(
            select(MailboxFolder).where(
                MailboxFolder.account_id == account.id,
                MailboxFolder.server_id.notin_(keep_server_ids or {""}),
            )
        )
    ).all()
    if not stale:
        return
    msg_ids = (
        await session.scalars(
            select(IncomingMessage.id).where(IncomingMessage.mailbox_id.in_([b.id for b in stale]))
        )
    ).all()
    if msg_ids:
        await _delete_local(app_settings, session, account, ids=list(msg_ids))
    for box in stale:
        await session.delete(box)
    await session.flush()


# ---------- Abgleich JMAP ----------


async def _sync_jmap(app_settings, session: AsyncSession, account: MailAccountConfig) -> int:
    conf = conf_for(app_settings, account)
    client = JmapClient(conf)
    mod = await core_api.module_settings(session, app_settings, PosteingangSettings)
    max_bytes = mod.max_mail_mb * 1024 * 1024
    session_data = await asyncio.to_thread(client.session)
    download_url = str(session_data.get("downloadUrl") or "")
    boxes = await asyncio.to_thread(client.mailboxes)
    box_by_server: dict[str, MailboxFolder] = {}
    for raw in boxes:
        box = await _upsert_mailbox(
            session,
            account,
            str(raw.get("id")),
            str(raw.get("name") or raw.get("id")),
            JMAP_ROLES.get(str(raw.get("role") or ""), "user"),
            str(raw["parentId"]) if raw.get("parentId") else None,
        )
        box_by_server[str(raw.get("id"))] = box
    await session.flush()
    await _prune_mailboxes(app_settings, session, account, set(box_by_server))

    async def store(emails: list[dict]) -> int:
        new = 0
        for email in emails:
            parsed, box_id = await asyncio.to_thread(
                jmap_to_parsed,
                client,
                email,
                download_url=download_url,
                max_attachment_bytes=max_bytes,
            )
            _msg, is_new = await _upsert_message(
                session,
                app_settings,
                account,
                box_by_server.get(box_id or ""),
                parsed,
                str(email.get("id")),
            )
            new += int(is_new)
        return new

    async def fetch_and_store(ids: list[str]) -> int:
        # Je 100 Mails festschreiben: Ein Abbruch (z. B. Zeitlimit) behält den Fortschritt,
        # statt den ganzen Abgleich zurückzurollen. Danach Objekte frisch lesen (abgelaufen).
        nonlocal account, box_by_server
        account_id = account.id
        total = 0
        for start in range(0, len(ids), 100):
            emails = await asyncio.to_thread(client.get_emails, ids[start : start + 100])
            total += await store(emails)
            await session.commit()
            fresh = await session.scalar(
                select(MailAccountConfig).where(MailAccountConfig.id == account_id)
            )
            if fresh is not None:
                account = fresh
            box_by_server = {
                b.server_id: b
                for b in (
                    await session.scalars(
                        select(MailboxFolder).where(MailboxFolder.account_id == account_id)
                    )
                ).all()
            }
        return total

    count = 0
    if account.jmap_state:
        changes = await asyncio.to_thread(client.changes, account.jmap_state)
        if changes.get("cannotCalculateChanges"):
            account.jmap_state = None
        else:
            ids = [str(i) for i in (changes.get("created") or [])] + [
                str(i) for i in (changes.get("updated") or [])
            ]
            if ids:
                count += await fetch_and_store(ids)
            destroyed = [str(i) for i in (changes.get("destroyed") or [])]
            if destroyed:
                await _delete_local(app_settings, session, account, server_ids=destroyed)
            account.jmap_state = str(changes.get("newState") or account.jmap_state)
            return count
    # Erster Abgleich (oder Stand ungültig): Stand zuerst merken, dann je Ordner alle Mails holen;
    # danach die seither entstandenen Änderungen oben drauf (Stalwart lehnt sinceState null ab).
    state_before: str | None = None
    account_id = account.id
    try:
        state_before = await asyncio.to_thread(client.current_state)
        account.jmap_state = state_before
        await session.commit()
        fresh = await session.scalar(
            select(MailAccountConfig).where(MailAccountConfig.id == account_id)
        )
        if fresh is not None:
            account = fresh
        box_by_server = {
            b.server_id: b
            for b in (
                await session.scalars(
                    select(MailboxFolder).where(MailboxFolder.account_id == account_id)
                )
            ).all()
        }
    except MailboxError:
        state_before = None
    for server_id in list(box_by_server):
        query_all = getattr(client, "query_all_ids", client.query_ids)
        ids = await asyncio.to_thread(query_all, server_id, BATCH)
        if ids:
            count += await fetch_and_store(ids)
    if state_before:
        try:
            changes = await asyncio.to_thread(client.changes, state_before)
            ids = [str(i) for i in (changes.get("created") or [])] + [
                str(i) for i in (changes.get("updated") or [])
            ]
            if ids:
                count += await fetch_and_store(ids)
            destroyed = [str(i) for i in (changes.get("destroyed") or [])]
            if destroyed:
                await _delete_local(app_settings, session, account, server_ids=destroyed)
            account.jmap_state = str(changes.get("newState") or state_before)
        except MailboxError:
            account.jmap_state = state_before
    return count


async def _delete_local(
    app_settings,
    session: AsyncSession,
    account: MailAccountConfig,
    *,
    server_ids: list[str] | None = None,
    ids: list[uuid.UUID] | None = None,
) -> int:
    stmt = select(IncomingMessage).where(IncomingMessage.account_id == account.id)
    if server_ids:
        stmt = stmt.where(IncomingMessage.server_id.in_(server_ids))
    if ids:
        stmt = stmt.where(IncomingMessage.id.in_(ids))
    msgs = (await session.scalars(stmt)).all()
    file_ids: list[uuid.UUID] = []
    for msg in msgs:
        atts = (
            await session.scalars(
                select(IncomingAttachment).where(IncomingAttachment.message_id == msg.id)
            )
        ).all()
        file_ids += [a.file_id for a in atts]
        if msg.raw_file_id:
            file_ids.append(msg.raw_file_id)
        await session.delete(msg)
    await session.flush()
    for fid in file_ids:
        await core_api.delete_file(session, fid)
    return len(msgs)


# ---------- Abgleich IMAP ----------


async def _sync_imap(app_settings, session: AsyncSession, account: MailAccountConfig) -> int:
    conf = conf_for(app_settings, account)
    client = ImapClient(conf)
    mod = await core_api.module_settings(session, app_settings, PosteingangSettings)
    max_bytes = mod.max_mail_mb * 1024 * 1024
    folders = await asyncio.to_thread(client.folders)
    box_by_name: dict[str, MailboxFolder] = {}
    for folder in folders:
        if not folder.selectable:
            continue
        box_by_name[folder.name] = await _upsert_mailbox(
            session, account, folder.name, folder.name, folder.role
        )
    await session.flush()
    await _prune_mailboxes(app_settings, session, account, set(box_by_name))
    count = 0
    account_id = account.id
    for folder in folders:
        if not folder.selectable:
            continue
        # Nach einem Commit je Ordner Objekte frisch lesen (abgelaufene Attribute)
        fresh_account = await session.scalar(
            select(MailAccountConfig).where(MailAccountConfig.id == account_id)
        )
        if fresh_account is not None:
            account = fresh_account
        box = box_by_name[folder.name]
        validity, fetched = await asyncio.to_thread(
            client.fetch_new,
            folder.name,
            0 if box.imap_uidvalidity is None else (box.imap_last_uid or 0),
            BATCH,
        )
        if validity is not None and box.imap_uidvalidity not in (None, validity):
            # Ordner wurde neu angelegt: Stand zurücksetzen, Dubletten schützt der dedupe_key
            box.imap_last_uid = 0
            validity, fetched = await asyncio.to_thread(client.fetch_new, folder.name, 0, BATCH)
        box.imap_uidvalidity = validity
        for item in fetched:
            if item.raw is None or len(item.raw) > max_bytes:
                parsed = ParsedMail(
                    dedupe_key=f"imap:{folder.name}:{item.uid}",
                    size=len(item.raw or b""),
                    seen="\\Seen" in item.flags,
                    flagged="\\Flagged" in item.flags,
                )
            else:
                parsed = await asyncio.to_thread(parse_raw, item.raw)
                parsed.seen = "\\Seen" in item.flags
                parsed.flagged = "\\Flagged" in item.flags
            _msg, is_new = await _upsert_message(
                session,
                app_settings,
                account,
                box,
                parsed,
                f"{folder.name}:{item.uid}",
                imap_uid=item.uid,
            )
            count += int(is_new)
            box.imap_last_uid = max(box.imap_last_uid or 0, item.uid)
        # Flags bereits bekannter Mails auffrischen (z. B. am Handy gelesen)
        known = (
            await session.execute(
                select(IncomingMessage.id, IncomingMessage.imap_uid).where(
                    IncomingMessage.account_id == account.id,
                    IncomingMessage.mailbox_id == box.id,
                    IncomingMessage.imap_uid.is_not(None),
                )
            )
        ).all()
        if known:
            flags = await asyncio.to_thread(
                client.fetch_flags, folder.name, [int(u) for _i, u in known[:BATCH]]
            )
            by_uid = {int(u): i for i, u in known}
            for uid, fl in flags.items():
                msg = await session.get(IncomingMessage, by_uid[uid])
                if msg is not None:
                    msg.seen = "\\Seen" in fl
                    msg.flagged = "\\Flagged" in fl
        await session.commit()  # Fortschritt je Ordner sichern
    return count


async def sync_account(app_settings, session: AsyncSession, account: MailAccountConfig) -> int:
    """Ein Postfach abgleichen; gibt die Zahl neuer Mails zurück. Ohne Commit."""
    errors: list[str] = []
    account_id = account.id  # vor jedem Rollback merken: danach sind Attribute abgelaufen
    for proto in _protocols(account):
        try:
            count = (
                await _sync_jmap(app_settings, session, account)
                if proto == "jmap"
                else await _sync_imap(app_settings, session, account)
            )
            account.connected_protocol = proto
            account.last_sync_at = datetime.now(UTC)
            account.last_error = None
            return count
        except MailboxError as exc:
            errors.append(str(exc))
            await session.rollback()
            session.expunge_all()
            fresh = await session.scalar(
                select(MailAccountConfig).where(MailAccountConfig.id == account_id)
            )
            if fresh is not None:
                account = fresh
    raise MailboxError(" ".join(errors) or "Abgleich gescheitert")


async def sync_job(session: AsyncSession, settings) -> int | None:
    """Hintergrundaufgabe: alle aktivierten Postfächer des Mandanten abgleichen."""
    accounts = (
        await session.scalars(select(MailAccountConfig).where(MailAccountConfig.enabled.is_(True)))
    ).all()
    total = 0
    for account in accounts:
        account_id, user_id = account.id, account.user_id
        try:
            total += await sync_account(settings, session, account)
            await session.commit()
        except Exception:  # noqa: BLE001 – ein Konto darf die anderen nicht stoppen
            await session.rollback()
            session.expunge_all()
            fresh = await session.scalar(
                select(MailAccountConfig).where(MailAccountConfig.id == account_id)
            )
            if fresh is not None:
                fresh.last_error = "Abgleich gescheitert (siehe Protokoll des Workers)"
                await session.commit()
            log.exception("Postfach von Benutzer %s ließ sich nicht abgleichen", user_id)
    return total or None


# ---------- Ordner verwalten ----------


def _check_folder_name(name: str) -> str:
    clean = " ".join(name.split())
    if not clean:
        raise MailboxError("Ordnername fehlt")
    if any(ch in clean for ch in ("/", "\\", "\x00")) or len(clean) > 200:
        raise MailboxError("Ordnername ungültig (keine Schrägstriche, höchstens 200 Zeichen)")
    return clean


async def _own_box(
    session: AsyncSession, account_id: uuid.UUID, box_id: uuid.UUID
) -> MailboxFolder:
    box = await session.get(MailboxFolder, box_id)
    if box is None or box.account_id != account_id:
        raise MailboxError("Ordner nicht gefunden")
    return box


async def create_mailbox(
    app_settings,
    session: AsyncSession,
    account: MailAccountConfig,
    name: str,
    parent: MailboxFolder | None,
) -> MailboxFolder:
    clean = _check_folder_name(name)
    proto, client = _client_for(app_settings, account)
    if proto == "imap":
        path = f"{parent.server_id}/{clean}" if parent else clean
        await asyncio.to_thread(client.create_folder, path)
        return await _upsert_mailbox(
            session,
            account,
            path,
            path.rsplit("/", 1)[-1],
            "user",
            parent.server_id if parent else None,
        )
    server_id = await asyncio.to_thread(
        client.create_mailbox, clean, parent.server_id if parent else None
    )
    return await _upsert_mailbox(
        session, account, server_id, clean, "user", parent.server_id if parent else None
    )


async def rename_mailbox(
    app_settings,
    session: AsyncSession,
    box: MailboxFolder,
    *,
    name: str | None = None,
    parent: MailboxFolder | None = None,
    move_parent: bool = False,
) -> MailboxFolder:
    account = await session.get(MailAccountConfig, box.account_id)
    assert account is not None
    if move_parent and parent is not None:
        if parent.id == box.id:
            raise MailboxError("Ein Ordner kann nicht in sich selbst verschoben werden")
        # Kreislauf: Ziel darf kein Unterordner dieses Ordners sein
        ancestor = parent
        while ancestor is not None and ancestor.parent_server_id:
            ancestor = await session.scalar(
                select(MailboxFolder).where(
                    MailboxFolder.account_id == account.id,
                    MailboxFolder.server_id == ancestor.parent_server_id,
                )
            )
            if ancestor is not None and ancestor.id == box.id:
                raise MailboxError(
                    "Ein Ordner kann nicht in einen seiner Unterordner verschoben werden"
                )
    clean = _check_folder_name(name) if name is not None else None
    proto, client = _client_for(app_settings, account)
    new_parent_server = parent.server_id if parent else None
    if proto == "imap":
        leaf = clean or box.name
        old_parent_path = box.server_id.rsplit("/", 1)[0] if "/" in box.server_id else None
        base_parent = new_parent_server if move_parent else old_parent_path
        new_path = f"{base_parent}/{leaf}" if base_parent else leaf
        if new_path != box.server_id:
            old_path = box.server_id
            await asyncio.to_thread(client.rename_folder, old_path, new_path)
            # Lokale Unterordner-Pfade mit umbenennen (Trenner / oder .)
            boxes = (
                await session.scalars(
                    select(MailboxFolder).where(MailboxFolder.account_id == account.id)
                )
            ).all()
            for other in boxes:
                if other.server_id == old_path or other.server_id.startswith(
                    (old_path + "/", old_path + ".")
                ):
                    other.server_id = new_path + other.server_id[len(old_path) :]
                if other.parent_server_id and (
                    other.parent_server_id == old_path
                    or other.parent_server_id.startswith((old_path + "/", old_path + "."))
                ):
                    other.parent_server_id = new_path + other.parent_server_id[len(old_path) :]
            box.name = leaf
            if move_parent:
                box.parent_server_id = new_parent_server
        await session.flush()
        return box
    patch: dict[str, object] = {}
    if clean is not None:
        patch["name"] = clean
    if move_parent:
        patch["parentId"] = new_parent_server
    if patch:
        await asyncio.to_thread(client.rename_mailbox, box.server_id, patch)
    if clean is not None:
        box.name = clean
    if move_parent:
        box.parent_server_id = new_parent_server
    await session.flush()
    return box


async def delete_mailbox(app_settings, session: AsyncSession, box: MailboxFolder) -> None:
    account = await session.get(MailAccountConfig, box.account_id)
    assert account is not None
    children = await session.scalar(
        select(func.count(MailboxFolder.id)).where(
            MailboxFolder.account_id == account.id,
            MailboxFolder.parent_server_id == box.server_id,
        )
    )
    if children:
        raise MailboxError("Der Ordner hat noch Unterordner — erst diese löschen oder verschieben")
    messages = await session.scalar(
        select(func.count(IncomingMessage.id)).where(IncomingMessage.mailbox_id == box.id)
    )
    if messages:
        raise MailboxError("Der Ordner enthält noch Mails — erst diese verschieben oder löschen")
    proto, client = _client_for(app_settings, account)
    if proto == "imap":
        await asyncio.to_thread(client.delete_folder, box.server_id)
    else:
        await asyncio.to_thread(client.destroy_mailbox, box.server_id)
    await session.delete(box)
    await session.flush()


async def empty_mailbox(app_settings, session: AsyncSession, box: MailboxFolder) -> int:
    """Spam/Papierkorb endgültig leeren: serverseitig löschen, lokal mit aufräumen."""
    account = await session.get(MailAccountConfig, box.account_id)
    assert account is not None
    proto, client = _client_for(app_settings, account)
    if proto == "imap":
        await asyncio.to_thread(client.empty_folder, box.server_id)
    else:
        ids = await asyncio.to_thread(client.query_all_ids, box.server_id, BATCH)
        for start in range(0, len(ids), 100):
            await asyncio.to_thread(client.destroy, ids[start : start + 100])
    msg_ids = (
        await session.scalars(
            select(IncomingMessage.id).where(IncomingMessage.mailbox_id == box.id)
        )
    ).all()
    count = len(msg_ids)
    if msg_ids:
        await _delete_local(app_settings, session, account, ids=list(msg_ids))
    return count


async def mark_spam(app_settings, session: AsyncSession, msg: IncomingMessage) -> None:
    """Mail in den Spam-Ordner des Servers verschieben."""
    account = await session.get(MailAccountConfig, msg.account_id)
    assert account is not None
    junk = await session.scalar(
        select(MailboxFolder).where(
            MailboxFolder.account_id == account.id, MailboxFolder.role == "junk"
        )
    )
    if junk is None:
        raise MailboxError("Das Postfach hat keinen Spam-Ordner")
    await move_message(app_settings, session, msg, junk)
    msg.status = "archived"


# ---------- Aktionen (Zwei-Wege) ----------


async def set_flags(
    app_settings,
    session: AsyncSession,
    msg: IncomingMessage,
    *,
    seen: bool | None = None,
    flagged: bool | None = None,
) -> None:
    account = await session.get(MailAccountConfig, msg.account_id)
    assert account is not None
    proto, client = _client_for(app_settings, account)
    if proto == "imap":
        box = await session.get(MailboxFolder, msg.mailbox_id) if msg.mailbox_id else None
        if box is not None and msg.imap_uid is not None:
            await asyncio.to_thread(
                client.set_flags, box.server_id, int(msg.imap_uid), seen=seen, flagged=flagged
            )
    else:
        patch: dict[str, bool] = {}
        if seen is not None:
            patch["$seen"] = seen
        if flagged is not None:
            patch["$flagged"] = flagged
        await asyncio.to_thread(client.set_keywords, [msg.server_id], add=patch)
    if seen is not None:
        msg.seen = seen
        if seen and msg.status == "new":
            msg.status = "read"
    if flagged is not None:
        msg.flagged = flagged
        if flagged:
            msg.answered = msg.answered


async def move_message(
    app_settings, session: AsyncSession, msg: IncomingMessage, target: MailboxFolder
) -> None:
    account = await session.get(MailAccountConfig, msg.account_id)
    assert account is not None
    proto, client = _client_for(app_settings, account)
    if proto == "imap":
        box = await session.get(MailboxFolder, msg.mailbox_id) if msg.mailbox_id else None
        if box is not None and msg.imap_uid is not None:
            await asyncio.to_thread(client.move, box.server_id, int(msg.imap_uid), target.server_id)
        msg.imap_uid = None  # neue UID im Zielordner kennt der nächste Abgleich
    else:
        await asyncio.to_thread(client.move, [msg.server_id], target.server_id)
    msg.mailbox_id = target.id


async def delete_message(app_settings, session: AsyncSession, msg: IncomingMessage) -> None:
    """In den Papierkorb des Servers verschieben; ohne Papierkorb endgültig löschen."""
    account = await session.get(MailAccountConfig, msg.account_id)
    assert account is not None
    trash = await session.scalar(
        select(MailboxFolder).where(
            MailboxFolder.account_id == account.id, MailboxFolder.role == "trash"
        )
    )
    if trash is not None and trash.id != msg.mailbox_id:
        await move_message(app_settings, session, msg, trash)
        await session.flush()
        return
    proto, client = _client_for(app_settings, account)
    if proto == "imap":
        box = await session.get(MailboxFolder, msg.mailbox_id) if msg.mailbox_id else None
        if box is not None and msg.imap_uid is not None:
            await asyncio.to_thread(client.destroy, box.server_id, int(msg.imap_uid))
    else:
        await asyncio.to_thread(client.destroy, [msg.server_id])
    await _delete_local(app_settings, session, account, ids=[msg.id])


# ---------- Senden (Antwort / Weiterleiten über die Submission des Servers) ----------


def _smtp_send(account: MailAccountConfig, password: str, raw: bytes, rcpts: list[str]) -> None:
    host, port = account.host, account.smtp_port
    # Zertifikat und Hostname prüfen (ohne Kontext nimmt smtplib jedes Zertifikat an)
    context = ssl.create_default_context()
    if port == 465:
        smtp: smtplib.SMTP = smtplib.SMTP_SSL(host, port, timeout=60, context=context)
    else:
        smtp = smtplib.SMTP(host, port, timeout=60)
        smtp.ehlo()
        smtp.starttls(context=context)
        smtp.ehlo()
    try:
        smtp.login(account.username, password)
        smtp.sendmail(account.email_address, rcpts, raw)
    finally:
        smtp.quit()


@dataclass
class Outgoing:
    """Eine Mail zum Senden oder Speichern; der Text enthält die Signatur schon."""

    to: list[str]
    subject: str
    body: str
    cc: list[str] = field(default_factory=list)
    bcc: list[str] = field(default_factory=list)
    in_reply_to: str | None = None
    references: str | None = None
    files: list[tuple[str, str, bytes]] = field(default_factory=list)

    @property
    def recipients(self) -> list[str]:
        """Alle Empfänger einmal, auch die der Blindkopie."""
        unique: dict[str, str] = {}
        for addr in (*self.to, *self.cc, *self.bcc):
            unique.setdefault(addr.lower(), addr)
        return list(unique.values())


def _build_raw(account: MailAccountConfig, mail: Outgoing, *, draft: bool = False) -> bytes:
    msg = EmailMessage()
    domain = (
        account.email_address.rsplit("@", 1)[-1] if "@" in account.email_address else "localhost"
    )
    msg["Message-ID"] = f"<{uuid.uuid4()}@{domain}>"
    msg["Date"] = formatdate(localtime=True)
    msg["From"] = account.email_address
    for key, addrs in (("To", mail.to), ("Cc", mail.cc), ("Bcc", mail.bcc if draft else [])):
        if addrs:  # die Blindkopie steht nur im eigenen Entwurf, nie in der verschickten Mail
            msg[key] = ", ".join(addrs)
    msg["Subject"] = mail.subject
    if mail.in_reply_to:
        msg["In-Reply-To"] = f"<{mail.in_reply_to}>"
    if references := reference_ids(mail.references):
        msg["References"] = " ".join(f"<{r}>" for r in references)
    msg.set_content(mail.body)
    for filename, ctype, data in mail.files:
        main, _, sub = (ctype or "").partition("/")
        if not sub or main in ("multipart", "message"):
            main, sub = "application", "octet-stream"
        msg.add_attachment(data, maintype=main, subtype=sub, filename=filename)
    return msg.as_bytes()


async def _drafts_box(session: AsyncSession, account: MailAccountConfig) -> MailboxFolder | None:
    box = await session.scalar(
        select(MailboxFolder).where(
            MailboxFolder.account_id == account.id, MailboxFolder.role == "drafts"
        )
    )
    if box is None:
        box = await session.scalar(
            select(MailboxFolder)
            .where(MailboxFolder.account_id == account.id)
            .order_by(MailboxFolder.name)
            .limit(1)
        )
    return box


async def _send_jmap(
    app_settings, session: AsyncSession, account: MailAccountConfig, raw: bytes, rcpts: list[str]
) -> None:
    """Über JMAP-Submission senden: Rohmail als Blob hochladen, als Entwurf importieren, absenden.

    Stalwart verschiebt die abgeschickte Mail dabei selbst in den Gesendet-Ordner.
    """
    conf = conf_for(app_settings, account)
    client = JmapClient(conf)
    drafts = await _drafts_box(session, account)
    blob_id = await asyncio.to_thread(client.upload_blob, raw)
    email_id = await asyncio.to_thread(
        client.import_email, blob_id, drafts.server_id if drafts else "", draft=True
    )
    identity = await asyncio.to_thread(client.identity_id, account.email_address)
    await asyncio.to_thread(client.submit, email_id, identity, account.email_address, rcpts)


async def _append_copy(
    app_settings,
    session: AsyncSession,
    account: MailAccountConfig,
    raw: bytes,
    role: str,
    flags: str,
) -> None:
    """Kopie per IMAP in einen Sonderordner legen (Entwurf/Gesendet), best effort."""
    box = await session.scalar(
        select(MailboxFolder).where(
            MailboxFolder.account_id == account.id, MailboxFolder.role == role
        )
    )
    if box is None:
        return
    conf = conf_for(app_settings, account)
    await asyncio.to_thread(ImapClient(conf).append, box.server_id, raw, flags)


async def send_mail(
    app_settings, session: AsyncSession, account: MailAccountConfig, mail: Outgoing
) -> bytes:
    raw = _build_raw(account, mail)
    rcpts = mail.recipients
    proto, _client = _client_for(app_settings, account)
    if proto == "jmap" and account.protocol in ("auto", "jmap"):
        try:
            await _send_jmap(app_settings, session, account, raw, rcpts)
        except MailboxError:
            if account.protocol == "jmap":
                raise
            # auto: JMAP nicht nutzbar -> SMTP als Fallback (wie bisher)
            password = core_api.decrypt_text(
                app_settings, PASSWORD_PURPOSE, account.password_encrypted
            )
            await asyncio.to_thread(_smtp_send, account, password, raw, rcpts)
    else:
        password = core_api.decrypt_text(app_settings, PASSWORD_PURPOSE, account.password_encrypted)
        await asyncio.to_thread(_smtp_send, account, password, raw, rcpts)
        try:
            await _append_copy(app_settings, session, account, raw, "sent", "\\Seen")
        except MailboxError:
            pass  # gesendet ist gesendet; Sent-Kopie folgt nicht mit
    return raw


async def mark_answered(
    app_settings, session: AsyncSession, account: MailAccountConfig, message_id: str
) -> None:
    """Die beantwortete Mail als beantwortet und gelesen kennzeichnen."""
    original = await session.scalar(
        select(IncomingMessage)
        .where(
            IncomingMessage.account_id == account.id,
            IncomingMessage.message_id_header == message_id,
        )
        .limit(1)
    )
    if original is None:
        return
    original.answered = True
    try:
        await set_flags(app_settings, session, original, seen=True)
    except MailboxError:
        pass  # Antwort ist raus; Flag folgt beim nächsten Abgleich


async def create_draft(
    app_settings, session: AsyncSession, account: MailAccountConfig, mail: Outgoing
) -> IncomingMessage:
    """Entwurf auf dem Server anlegen (JMAP-Import mit `$draft` bzw. IMAP APPEND) und spiegeln."""
    raw = _build_raw(account, mail, draft=True)
    drafts = await _drafts_box(session, account)
    proto, _client = _client_for(app_settings, account)
    parsed = parse_raw(raw)
    conf = conf_for(app_settings, account)
    if proto == "jmap" and account.protocol in ("auto", "jmap"):
        client = JmapClient(conf)
        blob_id = await asyncio.to_thread(client.upload_blob, raw)
        server_id = await asyncio.to_thread(
            client.import_email, blob_id, drafts.server_id if drafts else "", draft=True
        )
    else:
        folder = drafts.server_id if drafts else "Drafts"
        await asyncio.to_thread(ImapClient(conf).append, folder, raw, "\\Draft")
        server_id = f"draft:{parsed.dedupe_key}"
    msg, _neu = await _upsert_message(session, app_settings, account, drafts, parsed, server_id)
    return msg


async def record_sent(
    app_settings, session: AsyncSession, account: MailAccountConfig, raw: bytes, bcc: list[str]
) -> IncomingMessage:
    """Gesendete Mail sofort lokal spiegeln (der Abgleich gleicht die Server-ID später ab)."""
    parsed = parse_raw(raw)
    parsed.bcc_addrs = [a.lower() for a in bcc]
    parsed.seen = True
    sent_box = await session.scalar(
        select(MailboxFolder).where(
            MailboxFolder.account_id == account.id, MailboxFolder.role == "sent"
        )
    )
    msg, _neu = await _upsert_message(
        session, app_settings, account, sent_box, parsed, f"sent:{parsed.dedupe_key}"
    )
    msg.status = "read"
    return msg


async def destroy_draft(app_settings, session: AsyncSession, msg: IncomingMessage) -> None:
    """Entwurf nach dem Senden oder Verwerfen endgültig vom Server löschen (nicht Papierkorb)."""
    account = await session.get(MailAccountConfig, msg.account_id)
    assert account is not None
    proto, client = _client_for(app_settings, account)
    if proto == "imap":
        box = await session.get(MailboxFolder, msg.mailbox_id) if msg.mailbox_id else None
        if box is not None and msg.imap_uid is not None:
            await asyncio.to_thread(client.destroy, box.server_id, int(msg.imap_uid))
        elif box is not None and msg.message_id_header:
            await asyncio.to_thread(
                client.delete_by_message_id, box.server_id, msg.message_id_header
            )
    else:
        await asyncio.to_thread(client.destroy, [msg.server_id])
    await _delete_local(app_settings, session, account, ids=[msg.id])


async def attachment_counts(
    session: AsyncSession, message_ids: list[uuid.UUID]
) -> dict[uuid.UUID, int]:
    if not message_ids:
        return {}
    rows = await session.execute(
        select(IncomingAttachment.message_id, func.count(IncomingAttachment.id))
        .where(IncomingAttachment.message_id.in_(message_ids))
        .group_by(IncomingAttachment.message_id)
    )
    return dict(rows.all())


async def correspondence(
    session: AsyncSession, auth, party_id: uuid.UUID, scope: core_api.CorrespondenceScope
) -> list[core_api.CorrespondenceItem]:
    """Mails mit diesem Kunden aus dem eigenen Postfach, für die Kundenakte."""
    account = await get_account(session, auth.user_id)
    if account is None:
        return []
    stmt = (
        select(IncomingMessage)
        .outerjoin(MailboxFolder, MailboxFolder.id == IncomingMessage.mailbox_id)
        .where(
            IncomingMessage.account_id == account.id,
            IncomingMessage.party_id == party_id,
            func.coalesce(MailboxFolder.role, "").not_in(("drafts", "junk", "trash")),
        )
    )
    if scope.q:
        like = core_api.like_pattern(scope.q)
        stmt = stmt.where(
            or_(
                IncomingMessage.subject.ilike(like),
                IncomingMessage.body_text.ilike(like),
                IncomingMessage.sender_addr.ilike(like),
                IncomingMessage.sender_name.ilike(like),
            )
        )
    date = func.coalesce(IncomingMessage.received_at, IncomingMessage.created_at)
    rows = list(await session.scalars(stmt.order_by(date.desc()).limit(scope.limit)))
    counts = await attachment_counts(session, [m.id for m in rows])
    return [
        core_api.CorrespondenceItem(
            kind="posteingang.message",
            id=m.id,
            at=m.received_at or m.created_at,
            direction="out" if is_own(account, m) else "in",
            title=m.subject or "(ohne Betreff)",
            who=", ".join(m.to_addrs) if is_own(account, m) else m.sender_name or m.sender_addr,
            path=f"/posteingang/{m.id}",
            attachments=counts.get(m.id, 0),
            message_id=m.message_id_header,
        )
        for m in rows
    ]


THREAD_MAX = 200


async def thread(
    session: AsyncSession, account: MailAccountConfig, msg: IncomingMessage
) -> tuple[list[IncomingMessage], list[core_api.SentMail]]:
    """Die ganze Unterhaltung zu einer Mail: aus dem eigenen Postfach (ohne Entwürfe, Spam und
    Papierkorb) und aus dem Postausgang des ERP, z. B. die Rechnung, auf die geantwortet wurde."""
    hidden = select(MailboxFolder.id).where(
        MailboxFolder.account_id == account.id, MailboxFolder.role.in_(("drafts", "junk", "trash"))
    )

    def ids_of(m: IncomingMessage) -> set[str]:
        return {
            x
            for x in (m.message_id_header, m.in_reply_to, *reference_ids(m.references_header))
            if x
        }

    found = {msg.id: msg}
    known, ask = set(), ids_of(msg)
    while ask and len(found) < THREAD_MAX:
        known |= ask
        rows = await session.scalars(
            select(IncomingMessage)
            .where(
                IncomingMessage.account_id == account.id,
                or_(
                    IncomingMessage.message_id_header.in_(ask),
                    IncomingMessage.in_reply_to.in_(ask),
                ),
                or_(
                    IncomingMessage.mailbox_id.is_(None), IncomingMessage.mailbox_id.not_in(hidden)
                ),
            )
            .order_by(IncomingMessage.received_at.desc())
            .limit(THREAD_MAX)
        )
        new = [m for m in rows if m.id not in found]
        found |= {m.id: m for m in new}
        ask = {i for m in new for i in ids_of(m)} - known
    # Aus dem ERP verschickte Mails; die Kopie im eigenen Postfach zählt nicht doppelt
    have = {m.message_id_header for m in found.values()}
    sent = [
        m for m in await core_api.sent_mails(session, sorted(known)) if m.message_id not in have
    ]
    unique: dict[str, IncomingMessage] = {}
    for m in found.values():
        key = m.message_id_header or str(m.id)
        if key not in unique or m.id == msg.id:
            unique[key] = m
    return list(unique.values()), sent


# ---------- Aufräumen ----------


async def purge(session: AsyncSession, settings) -> int:
    """Zugeordnete Mails nach der Geschäftsbrief-Frist löschen, übrige nach der kürzeren."""
    mod = await core_api.module_settings(session, settings, PosteingangSettings)
    total = 0
    for years, assigned in (
        (mod.retention_years_assigned, True),
        (mod.retention_years_unassigned, False),
    ):
        cutoff = core_api.retention_cutoff(years)
        stmt = select(IncomingMessage).where(
            func.coalesce(IncomingMessage.received_at, IncomingMessage.created_at) < cutoff
        )
        stmt = (
            stmt.where(IncomingMessage.party_id.is_not(None))
            if assigned
            else stmt.where(IncomingMessage.party_id.is_(None))
        )
        msgs = (await session.scalars(stmt)).all()
        for msg in msgs:
            atts = (
                await session.scalars(
                    select(IncomingAttachment).where(IncomingAttachment.message_id == msg.id)
                )
            ).all()
            file_ids = [a.file_id for a in atts]
            if msg.raw_file_id:
                file_ids.append(msg.raw_file_id)
            await session.delete(msg)
            await session.flush()
            for fid in file_ids:
                await core_api.delete_file(session, fid)
            total += 1
    return total
