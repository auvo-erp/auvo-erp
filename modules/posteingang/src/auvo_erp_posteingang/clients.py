"""Mailserver-Zugriff: JMAP (RFC 8620/8621, z. B. Stalwart) und IMAP (RFC 9051).

Beide Clients liefern dieselben Strukturen an den Abgleich: Ordnerlisten, Nachrichten als
`ParsedMail` und Änderungsstände. JMAP läuft über HTTPS mit Basic-Auth (E-Mail + App-Passwort
des Servers), IMAP über TLS mit Zertifikatsprüfung; `imaplib` blockiert und läuft im Thread
des Aufrufers. Für Tests lassen sich Transport (`JmapClient._send`) und Verbindung
(`imap_connect`) ersetzen.
"""

import base64
import imaplib
import logging
import re
import ssl
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from .parse import ParsedAttachment, ParsedMail, clean_message_id, html_to_text

TIMEOUT = 60
MAIL_CAPABILITY = "urn:ietf:params:jmap:mail"
JMAP_ROLES = {
    "inbox": "inbox",
    "sent": "sent",
    "drafts": "drafts",
    "trash": "trash",
    "archive": "archive",
    "spam": "junk",
    "junk": "junk",
}


@dataclass(frozen=True)
class ConnConf:
    host: str
    username: str
    password: str
    imap_port: int = 993
    jmap_url: str | None = None


# httpx meldet sonst jede Anfrage (alle 5 Minuten, mit Download-Adressen der Mails) im Journal
logging.getLogger("httpx").setLevel(logging.WARNING)


class MailboxError(RuntimeError):
    """Verbindung oder Abgleich zum Mailserver ist gescheitert (deutsche Meldung)."""


# ---------- JMAP ----------


class JmapClient:
    def __init__(self, conf: ConnConf):
        self.conf = conf
        self._session: dict[str, Any] | None = None

    # Transport: in Tests ersetzt (Signatur wie unten)
    def _send(
        self, method: str, url: str, payload: dict[str, Any] | None, *, binary: bool = False
    ) -> Any:
        import httpx

        auth = (self.conf.username, self.conf.password)
        try:
            with httpx.Client(auth=auth, timeout=TIMEOUT, follow_redirects=True) as client:
                resp = client.request(method, url, json=payload)
                resp.raise_for_status()
                return resp.content if binary else resp.json()
        except Exception as exc:  # noqa: BLE001 – als deutsche Meldung weitergeben
            raise MailboxError(
                f"Verbindung zum Mailserver {self.conf.host} gescheitert: {exc}"
            ) from exc

    def session(self) -> dict[str, Any]:
        if self._session is None:
            url = self.conf.jmap_url or f"https://{self.conf.host}/.well-known/jmap"
            session = self._send("GET", url, None)
            if not isinstance(session, dict) or "apiUrl" not in session:
                raise MailboxError("Der Server antwortet nicht als JMAP-Server")
            self._session = session
        return self._session

    @property
    def account_id(self) -> str:
        session = self.session()
        primary = (session.get("primaryAccounts") or {}).get(MAIL_CAPABILITY)
        if primary:
            return str(primary)
        accounts = session.get("accounts") or {}
        for acc in accounts.values():
            if MAIL_CAPABILITY in (acc.get("accountCapabilities") or {}):
                return str(acc.get("accountId") or "")
        return ""

    def call(self, calls: list[list[Any]]) -> list[Any]:
        """Mehrere JMAP-Methoden in einem Rumpf aufrufen; Antwortliste je Aufruf."""
        session = self.session()
        api_url = session["apiUrl"]
        if api_url.startswith("/"):
            base = self.conf.jmap_url or f"https://{self.conf.host}"
            api_url = base.rstrip("/").removesuffix("/.well-known/jmap") + api_url
        using = ["urn:ietf:params:jmap:core", MAIL_CAPABILITY]
        resp = self._send("POST", api_url, {"using": using, "methodCalls": calls})
        out = []
        for item in resp.get("methodResponses") or []:
            name, payload = item[0], item[1]
            if name == "error":
                detail = payload.get("description") or payload.get("type") or payload
                raise MailboxError(f"JMAP-Fehler: {detail}")
            out.append(payload)
        return out

    def mailboxes(self) -> list[dict[str, Any]]:
        [payload] = self.call([["Mailbox/get", {"accountId": self.account_id, "limit": 500}, "0"]])
        return list(payload.get("list") or [])

    def query_ids(self, mailbox_id: str, limit: int = 200, position: int = 0) -> list[str]:
        [payload] = self.call(
            [
                [
                    "Email/query",
                    {
                        "accountId": self.account_id,
                        "filter": {"inMailbox": mailbox_id},
                        # Neuste zuerst: Beim Erstabgleich sind die wichtigen Mails zuerst da
                        "sort": [{"property": "receivedAt", "isAscending": False}],
                        "limit": limit,
                        "position": position,
                    },
                    "0",
                ]
            ]
        )
        return [str(i) for i in (payload.get("ids") or [])]

    def query_all_ids(self, mailbox_id: str, batch: int = 200, cap: int = 3000) -> list[str]:
        """Alle IDs eines Ordners seitenweise holen (neuste zuerst), bis `cap` erreicht ist."""
        out: list[str] = []
        position = 0
        while len(out) < cap:
            ids = self.query_ids(mailbox_id, limit=batch, position=position)
            if not ids:
                break
            out.extend(ids)
            position += len(ids)
            if len(ids) < batch:
                break
        return out[:cap]

    def current_state(self) -> str:
        """Aktuellen Änderungsstand holen (Antwort auf ein leeres Email/get).

        Manche Server (Stalwart) lehnen `Email/changes` mit `sinceState: null` ab; der Stand
        steht aber in jeder get-Antwort.
        """
        [payload] = self.call(
            [["Email/get", {"accountId": self.account_id, "ids": [], "properties": ["id"]}, "0"]]
        )
        state = payload.get("state")
        if not state:
            raise MailboxError("Der Server meldet keinen Änderungsstand")
        return str(state)

    def changes(self, since_state: str | None, max_changes: int = 500) -> dict[str, Any]:
        [payload] = self.call(
            [
                [
                    "Email/changes",
                    {
                        "accountId": self.account_id,
                        "sinceState": since_state,
                        "maxChanges": max_changes,
                    },
                    "0",
                ]
            ]
        )
        return payload

    def get_emails(self, ids: list[str]) -> list[dict[str, Any]]:
        if not ids:
            return []
        [payload] = self.call(
            [
                [
                    "Email/get",
                    {
                        "accountId": self.account_id,
                        "ids": ids,
                        "properties": [
                            "id",
                            "mailboxIds",
                            "keywords",
                            "messageId",
                            "inReplyTo",
                            "references",
                            "subject",
                            "receivedAt",
                            "from",
                            "to",
                            "cc",
                            "bcc",
                            "textBody",
                            "htmlBody",
                            "attachments",
                            "bodyValues",
                            "size",
                        ],
                    },
                    "0",
                ]
            ]
        )
        return list(payload.get("list") or [])

    def download_blob(self, url_template: str, blob_id: str, name: str) -> bytes:
        url = url_template.replace("{accountId}", self.account_id)
        url = url.replace("{blobId}", blob_id).replace("{name}", name)
        url = url.replace("{type}", "download")
        data = self._send("GET", url, None, binary=True)
        return data if isinstance(data, bytes) else b""

    def set_keywords(self, ids: list[str], *, add: dict[str, bool] | None = None) -> None:
        if not ids:
            return
        patch = {}
        for key, value in (add or {}).items():
            patch[key] = value if value else None
        self.call(
            [["Email/set", {"accountId": self.account_id, "update": {i: patch for i in ids}}, "0"]]
        )

    def move(self, ids: list[str], mailbox_id: str) -> None:
        if not ids:
            return
        # Erst Stand holen, dann je Mail die Zielmailbox setzen (andere behalten)
        current = {e["id"]: list((e.get("mailboxIds") or {}).keys()) for e in self.get_emails(ids)}
        updates = {}
        for mail_id in ids:
            boxes = current.get(mail_id) or []
            boxes = [b for b in boxes if b != mailbox_id] + [mailbox_id]
            updates[mail_id] = {"mailboxIds": {b: True for b in boxes}}
        self.call([["Email/set", {"accountId": self.account_id, "update": updates}, "0"]])

    def destroy(self, ids: list[str]) -> None:
        if ids:
            self.call([["Email/set", {"accountId": self.account_id, "destroy": ids}, "0"]])

    def create_mailbox(self, name: str, parent_server_id: str | None) -> str:
        [payload] = self.call(
            [
                [
                    "Mailbox/set",
                    {
                        "accountId": self.account_id,
                        "create": {"neu": {"name": name, "parentId": parent_server_id}},
                    },
                    "0",
                ]
            ]
        )
        created = payload.get("created") or {}
        if "neu" not in created:
            raise MailboxError("Ordner konnte auf dem Server nicht angelegt werden")
        return str(created["neu"]["id"])

    def rename_mailbox(self, server_id: str, patch: dict[str, Any]) -> None:
        [payload] = self.call(
            [
                [
                    "Mailbox/set",
                    {"accountId": self.account_id, "update": {server_id: patch}},
                    "0",
                ]
            ]
        )
        failed = (payload.get("notUpdated") or {}).get(server_id)
        if failed:
            raise MailboxError(
                "Ordner konnte auf dem Server nicht geändert werden: " + _failed_detail(failed)
            )

    def destroy_mailbox(self, server_id: str) -> None:
        [payload] = self.call(
            [
                [
                    "Mailbox/set",
                    {
                        "accountId": self.account_id,
                        "destroy": [server_id],
                        "onDestroyRemoveEmails": False,
                    },
                    "0",
                ]
            ]
        )
        failed = (payload.get("notDestroyed") or {}).get(server_id)
        if failed:
            raise MailboxError(
                "Ordner konnte auf dem Server nicht gelöscht werden: " + _failed_detail(failed)
            )

    # ----- Senden über EmailSubmission (Entwurf importieren, dann absenden) -----

    def _upload(self, url: str, data: bytes) -> dict[str, Any]:
        import httpx

        auth = (self.conf.username, self.conf.password)
        try:
            with httpx.Client(auth=auth, timeout=TIMEOUT, follow_redirects=True) as client:
                resp = client.post(
                    url,
                    content=data,
                    headers={"Content-Type": "application/octet-stream"},
                )
                resp.raise_for_status()
                return resp.json()
        except Exception as exc:  # noqa: BLE001 – als deutsche Meldung weitergeben
            raise MailboxError(
                f"Verbindung zum Mailserver {self.conf.host} gescheitert: {exc}"
            ) from exc

    def upload_blob(self, data: bytes) -> str:
        session = self.session()
        url = str(session.get("uploadUrl") or "")
        if not url:
            raise MailboxError("Der Server bietet keinen Blob-Upload an")
        url = url.replace("{accountId}", self.account_id)
        result = self._upload(url, data)
        blob_id = result.get("blobId")
        if not blob_id:
            raise MailboxError("Der Server hat den Anhang nicht angenommen")
        return str(blob_id)

    def import_email(self, blob_id: str, mailbox_id: str, *, draft: bool) -> str:
        body: dict[str, Any] = {"blobId": blob_id, "mailboxIds": {mailbox_id: True}}
        if draft:
            body["keywords"] = {"$draft": True}
        [payload] = self.call([["Email/import", {"accountId": self.account_id, **body}, "0"]])
        created = payload.get("created") or {}
        for key, value in created.items():
            return str((value or {}).get("id") or key)
        failed = payload.get("notCreated") or payload
        raise MailboxError(
            "Die Mail konnte auf dem Server nicht angelegt werden: "
            + _failed_detail(failed if isinstance(failed, dict) else {})
        )

    def identity_id(self, email_address: str) -> str:
        using = ["urn:ietf:params:jmap:core", "urn:ietf:params:jmap:submission"]
        session = self.session()
        api_url = session["apiUrl"]
        if api_url.startswith("/"):
            base = self.conf.jmap_url or f"https://{self.conf.host}"
            api_url = base.rstrip("/").removesuffix("/.well-known/jmap") + api_url
        resp = self._send(
            "POST",
            api_url,
            {
                "using": using,
                "methodCalls": [["Identity/get", {"accountId": self.account_id, "ids": None}, "0"]],
            },
        )
        for item in resp.get("methodResponses") or []:
            if item[0] == "Identity/get":
                identities = item[1].get("list") or []
                for identity in identities:
                    if str(identity.get("email") or "").lower() == email_address.lower():
                        return str(identity["id"])
                if identities:
                    return str(identities[0]["id"])
        raise MailboxError("Der Server kennt keine Absender-Identität für dieses Konto")

    def submit(self, email_id: str, identity_id: str, mail_from: str, rcpts: list[str]) -> None:
        using = ["urn:ietf:params:jmap:core", MAIL_CAPABILITY, "urn:ietf:params:jmap:submission"]
        session = self.session()
        api_url = session["apiUrl"]
        if api_url.startswith("/"):
            base = self.conf.jmap_url or f"https://{self.conf.host}"
            api_url = base.rstrip("/").removesuffix("/.well-known/jmap") + api_url
        resp = self._send(
            "POST",
            api_url,
            {
                "using": using,
                "methodCalls": [
                    [
                        "EmailSubmission/set",
                        {
                            "accountId": self.account_id,
                            "create": {
                                "s1": {
                                    "identityId": identity_id,
                                    "emailId": email_id,
                                    "envelope": {"mailFrom": mail_from, "rcpts": rcpts},
                                }
                            },
                        },
                        "0",
                    ]
                ],
            },
        )
        for item in resp.get("methodResponses") or []:
            if item[0] == "error":
                payload = item[1]
                raise MailboxError("Senden fehlgeschlagen: " + _failed_detail(payload))
            if item[0] == "EmailSubmission/set":
                payload = item[1]
                if "s1" in (payload.get("created") or {}):
                    return
                failed = (payload.get("notCreated") or {}).get("s1") or payload
                raise MailboxError(
                    "Senden fehlgeschlagen: "
                    + str(failed.get("description") or failed.get("type") or failed)
                )

    def test(self) -> int:
        return len(self.mailboxes())


def _failed_detail(failed: dict) -> str:
    return str(failed.get("description") or failed.get("type") or failed)


def _jmap_dt(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(UTC)
    except ValueError:
        return None


def _jmap_addrs(value: Any) -> tuple[str | None, str | None, list[str]]:
    people = value if isinstance(value, list) else []
    addrs = [str(p.get("email")).lower() for p in people if p.get("email")]
    first = people[0] if people else {}
    return (addrs[0] if addrs else None), (first.get("name") or None), addrs


def jmap_to_parsed(
    client: JmapClient, email: dict[str, Any], *, download_url: str, max_attachment_bytes: int
) -> tuple[ParsedMail, str | None]:
    """Ein JMAP-Email-Objekt in ParsedMail wandeln; Anhänge als Blobs herunterladen.

    Liefert (Mail, Server-Mailbox-ID der ersten Mailbox)."""
    sender_addr, sender_name, _ = _jmap_addrs(email.get("from"))
    _, _, to_addrs = _jmap_addrs(email.get("to"))
    _, _, cc_addrs = _jmap_addrs(email.get("cc"))
    _, _, bcc_addrs = _jmap_addrs(email.get("bcc"))
    values = email.get("bodyValues") or {}

    def body(parts: Any) -> str | None:
        for part in parts or []:
            v = values.get(part.get("partId") or "")
            if v and v.get("value"):
                return str(v["value"])
            # Manche Server (Stalwart) liefern bodyValues leer mit: Blob direkt herunterladen
            blob_id = part.get("blobId")
            size = int(part.get("size") or 0)
            if blob_id and size <= 2_000_000:
                data = client.download_blob(
                    download_url, str(blob_id), str(part.get("name") or "body")
                )
                charset = str(part.get("charset") or "utf-8")
                try:
                    return data.decode(charset)
                except (LookupError, UnicodeDecodeError):
                    return data.decode("utf-8", errors="replace")
        return None

    keywords = email.get("keywords") or {}
    # `messageId` ist wie `inReplyTo` und `references` eine Liste (RFC 8621, 4.1.2.3)
    ids = email.get("messageId") or []
    message_id = clean_message_id(ids if isinstance(ids, str) else next(map(str, ids), None))
    parsed = ParsedMail(
        dedupe_key=message_id or f"jmap:{email.get('id')}",
        message_id_header=message_id,
        in_reply_to=clean_message_id(next(map(str, email.get("inReplyTo") or []), None)),
        references_header=" ".join(str(x) for x in (email.get("references") or [])) or None,
        sender_addr=sender_addr,
        sender_name=sender_name,
        to_addrs=to_addrs,
        cc_addrs=cc_addrs,
        bcc_addrs=bcc_addrs,
        subject=" ".join(str(email.get("subject") or "").split()) or None,
        received_at=_jmap_dt(email.get("receivedAt")),
        body_text=body(email.get("textBody")) or "",
        body_html=body(email.get("htmlBody")),
        size=int(email.get("size") or 0),
        seen="$seen" in keywords,
        flagged="$flagged" in keywords,
    )
    if not parsed.body_text and parsed.body_html:
        parsed.body_text = html_to_text(parsed.body_html)
    for part in email.get("attachments") or []:
        blob_id = part.get("blobId")
        size = int(part.get("size") or 0)
        if not blob_id or size > max_attachment_bytes:
            continue
        data = client.download_blob(download_url, str(blob_id), str(part.get("name") or "anhang"))
        parsed.attachments.append(
            ParsedAttachment(
                filename=str(part.get("name") or "anhang"),
                content_type=str(part.get("type") or "application/octet-stream"),
                data=data,
                is_inline=bool(part.get("related")),
                cid=str(part["cid"]).strip("<>") if part.get("cid") else None,
            )
        )
    boxes = list((email.get("mailboxIds") or {}).keys())
    return parsed, (str(boxes[0]) if boxes else None)


# ---------- IMAP ----------


def _imap_connect(host: str, port: int) -> imaplib.IMAP4:
    return imaplib.IMAP4_SSL(host, port, ssl_context=ssl.create_default_context(), timeout=TIMEOUT)


# in Tests ersetzt
imap_connect: Callable[[str, int], imaplib.IMAP4] = _imap_connect


def encode_folder(name: str) -> str:
    """Ordnername für IMAP: modifiziertes UTF-7 (RFC 3501) und in Anführungszeichen."""
    out: list[str] = []
    buf: list[str] = []

    def flush() -> None:
        if buf:
            raw = "".join(buf).encode("utf-16-be")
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


def decode_folder(name: str) -> str:
    """Modifiziertes UTF-7 (IMAP) zurück in Unicode wandeln."""
    out: list[str] = []
    i = 0
    while i < len(name):
        if name[i] == "&":
            end = name.find("-", i)
            if end == -1:
                out.append(name[i:])
                break
            chunk = name[i + 1 : end]
            if chunk:
                b64 = chunk.replace(",", "/")
                b64 += "=" * (-len(b64) % 4)
                try:
                    out.append(base64.b64decode(b64).decode("utf-16-be"))
                except Exception:  # noqa: BLE001 – unbekannte Kodierung bleibt sichtbar
                    out.append(name[i : end + 1])
            i = end + 1
        else:
            out.append(name[i])
            i += 1
    return "".join(out)


def _ok(result: tuple, what: str):
    typ, data = result
    if typ != "OK":
        detail = b" ".join(d for d in data if isinstance(d, bytes)).decode(errors="replace")
        raise MailboxError(f"{what}: {detail or typ}")
    return data


IMAP_ROLES = {
    "\\inbox": "inbox",
    "\\sent": "sent",
    "\\drafts": "drafts",
    "\\trash": "trash",
    "\\archive": "archive",
    "\\junk": "junk",
}
IMAP_NAME_ROLES = {
    "inbox": "inbox",
    "sent": "sent",
    "drafts": "drafts",
    "trash": "trash",
    "archive": "archive",
    "junk": "junk",
    "spam": "junk",
    "postausgang": "sent",
    "entwürfe": "drafts",
    "papierkorb": "trash",
    "archiv": "archive",
}


def imap_role(name: str, attrs: str = "") -> str:
    low_attrs = attrs.lower()
    for key, role in IMAP_ROLES.items():
        if key in low_attrs:
            return role
    leaf = name.rsplit("/", 1)[-1].rsplit(".", 1)[-1].lower()
    return IMAP_NAME_ROLES.get(leaf, "user")


@dataclass
class ImapFolder:
    name: str
    role: str
    selectable: bool = True


@dataclass
class ImapFetched:
    uid: int
    flags: tuple[str, ...]
    raw: bytes | None


class ImapClient:
    def __init__(self, conf: ConnConf):
        self.conf = conf

    def _login(self) -> imaplib.IMAP4:
        try:
            m = imap_connect(self.conf.host, self.conf.imap_port)
        except (OSError, imaplib.IMAP4.error) as exc:
            raise MailboxError(f"Verbindung zu {self.conf.host} gescheitert: {exc}") from exc
        try:
            m.login(self.conf.username, self.conf.password)
        except imaplib.IMAP4.error as exc:
            self._logout(m)
            raise MailboxError("Anmeldung am Postfach gescheitert") from exc
        return m

    @staticmethod
    def _logout(m: imaplib.IMAP4) -> None:
        try:
            m.logout()
        except Exception:  # noqa: BLE001 – Verbindung ist ohnehin am Ende
            pass

    def folders(self) -> list[ImapFolder]:
        m = self._login()
        try:
            data = _ok(m.list(), "Ordner auflisten")
            pattern = re.compile(r"\(([^)]*)\)\s+(?:\"[^\"]*\"|NIL)\s+\"(.*)\"$")
            out = []
            for line in data:
                if not isinstance(line, bytes):
                    continue
                match = pattern.search(line.decode(errors="replace"))
                if not match:
                    continue
                attrs, raw_name = match.group(1), match.group(2)
                name = decode_folder(raw_name)
                out.append(
                    ImapFolder(
                        name=name,
                        role=imap_role(name, attrs),
                        selectable="\\noselect" not in attrs.lower(),
                    )
                )
            return out
        finally:
            self._logout(m)

    def test(self) -> int:
        return len(self.folders())

    def status_uidvalidity(self, m: imaplib.IMAP4, folder: str) -> int | None:
        try:
            data = _ok(m.status(encode_folder(folder), "(UIDVALIDITY)"), "Ordnerstand lesen")
            match = re.search(rb"UIDVALIDITY (\d+)", data[0] if data else b"")
            return int(match.group(1)) if match else None
        except MailboxError:
            return None

    def fetch_new(
        self, folder: str, since_uid: int, limit: int = 200
    ) -> tuple[int | None, list[ImapFetched]]:
        """Neue Mails (UID > since_uid) eines Ordners ohne Lesen-Markierung holen."""
        m = self._login()
        try:
            validity = self.status_uidvalidity(m, folder)
            _ok(m.select(encode_folder(folder), readonly=True), "Ordner öffnen")
            criterion = f"UID {since_uid + 1}:*" if since_uid else "ALL"
            uids = _ok(m.uid("SEARCH", None, criterion), "Suchen")[0].split()[:limit]
            out: list[ImapFetched] = []
            for uid in uids:
                data = _ok(m.uid("FETCH", uid, "(UID FLAGS BODY.PEEK[])"), "Mail lesen")
                raw = next((d[1] for d in data if isinstance(d, tuple) and len(d) > 1), None)
                flags = _flags_of(data)
                if raw:
                    out.append(ImapFetched(int(uid), flags, raw))
            return validity, out
        finally:
            self._logout(m)

    def fetch_flags(self, folder: str, uids: list[int]) -> dict[int, tuple[str, ...]]:
        if not uids:
            return {}
        m = self._login()
        try:
            _ok(m.select(encode_folder(folder), readonly=True), "Ordner öffnen")
            out: dict[int, tuple[str, ...]] = {}
            for uid in uids:
                data = _ok(m.uid("FETCH", str(uid), "(UID FLAGS)"), "Flags lesen")
                match = re.search(rb"UID (\d+)", b" ".join(d for d in data if isinstance(d, bytes)))
                if match:
                    out[int(match.group(1))] = _flags_of(data)
            return out
        finally:
            self._logout(m)

    def set_flags(
        self, folder: str, uid: int, *, seen: bool | None = None, flagged: bool | None = None
    ) -> None:
        m = self._login()
        try:
            _ok(m.select(encode_folder(folder)), "Ordner öffnen")
            if seen is not None:
                _ok(
                    m.uid("STORE", str(uid), "+FLAGS" if seen else "-FLAGS", "(\\Seen)"),
                    "Gelesen setzen",
                )
            if flagged is not None:
                _ok(
                    m.uid("STORE", str(uid), "+FLAGS" if flagged else "-FLAGS", "(\\Flagged)"),
                    "Markierung setzen",
                )
        finally:
            self._logout(m)

    def move(self, folder: str, uid: int, target: str) -> None:
        m = self._login()
        try:
            _ok(m.select(encode_folder(folder)), "Ordner öffnen")
            try:
                m.create(encode_folder(target))
            except imaplib.IMAP4.error:
                pass
            can_move = b"MOVE" in {c.encode() if isinstance(c, str) else c for c in m.capabilities}
            if can_move:
                _ok(m.uid("MOVE", str(uid), encode_folder(target)), "Verschieben")
            else:
                _ok(m.uid("COPY", str(uid), encode_folder(target)), "Kopieren")
                _ok(m.uid("STORE", str(uid), "+FLAGS", "(\\Deleted)"), "Löschen markieren")
                m.expunge()
        finally:
            self._logout(m)

    def create_folder(self, path: str) -> None:
        m = self._login()
        try:
            _ok(m.create(encode_folder(path)), "Ordner anlegen")
        finally:
            self._logout(m)

    def rename_folder(self, old_path: str, new_path: str) -> None:
        m = self._login()
        try:
            _ok(m.rename(encode_folder(old_path), encode_folder(new_path)), "Ordner umbenennen")
        finally:
            self._logout(m)

    def delete_folder(self, path: str) -> None:
        m = self._login()
        try:
            _ok(m.delete(encode_folder(path)), "Ordner löschen")
        finally:
            self._logout(m)

    def append(self, folder: str, raw: bytes, flags: str = "\\Seen") -> None:
        """Mail in einen Ordner legen (Entwurf oder Gesendet-Kopie)."""
        m = self._login()
        try:
            try:
                m.create(encode_folder(folder))
            except imaplib.IMAP4.error:
                pass
            _ok(m.append(encode_folder(folder), flags, None, raw), "Mail in Ordner legen")
        finally:
            self._logout(m)

    def delete_by_message_id(self, folder: str, message_id: str) -> None:
        """Mail über die Message-ID finden und endgültig löschen (z. B. IMAP-Entwurf)."""
        m = self._login()
        try:
            _ok(m.select(encode_folder(folder)), "Ordner öffnen")
            uids = _ok(m.uid("SEARCH", None, "HEADER", "Message-ID", f"<{message_id}>"), "Suchen")[
                0
            ].split()
            for uid in uids:
                _ok(m.uid("STORE", uid, "+FLAGS", "(\\Deleted)"), "Löschen markieren")
            if uids:
                m.expunge()
        finally:
            self._logout(m)

    def empty_folder(self, folder: str) -> None:
        """Ordner endgültig leeren: alle Mails markieren und den Ordner expungen."""
        m = self._login()
        try:
            _ok(m.select(encode_folder(folder)), "Ordner öffnen")
            uids = _ok(m.uid("SEARCH", None, "ALL"), "Suchen")[0].split()
            if uids:
                _ok(
                    m.uid("STORE", b",".join(uids), "+FLAGS", "(\\Deleted)"),
                    "Löschen markieren",
                )
                m.expunge()
        finally:
            self._logout(m)

    def destroy(self, folder: str, uid: int) -> None:
        m = self._login()
        try:
            _ok(m.select(encode_folder(folder)), "Ordner öffnen")
            _ok(m.uid("STORE", str(uid), "+FLAGS", "(\\Deleted)"), "Löschen markieren")
            m.expunge()
        finally:
            self._logout(m)


def _flags_of(data: list) -> tuple[str, ...]:
    blob = b" ".join(d for d in data if isinstance(d, bytes))
    match = re.search(rb"FLAGS \(([^)]*)\)", blob)
    if not match:
        match = re.search(rb"\(UID \d+ ([^)]*)\)", blob)
    if not match:
        # Bei BODY.PEEK[] stehen die Flags im ersten Tupel-Anteil
        for item in data:
            if isinstance(item, tuple) and item:
                found = re.search(rb"FLAGS \(([^)]*)\)", item[0])
                if found:
                    return tuple(s.decode() for s in found.group(1).split())
        return ()
    return tuple(s.decode() for s in match.group(1).split())
