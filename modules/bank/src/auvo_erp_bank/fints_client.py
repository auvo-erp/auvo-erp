"""Umsätze über FinTS abrufen (seit 0.63), mit der Bibliothek python-fints. Ohne Datenbank.

Ein Abruf braucht meist eine Freigabe in der Banking-App oder eine TAN. Deshalb ist er ein
Generator (`flow`), der bei jeder Rückfrage anhält; `Session` hält ihn zwischen zwei Anfragen im
Speicher des API-Prozesses. Die PIN steht nur dort, nie in Datenbank, Log oder Antwort, und ist
nach dem Ende oder nach `TTL` weg. Das setzt genau einen API-Prozess voraus (docs/betrieb.md).

Nur CAMT (HKCAZ): dieselben Prüfsummen wie beim Hochladen, eine schon eingelesene Buchung wird
wiedererkannt. Nach jeder Fehlermeldung der Bank (Code 9…) ist Schluss; mit derselben PIN wird
nie ein zweites Mal versucht, sonst sperrt die Bank den Zugang.
"""

import base64
import ipaddress
import logging
import secrets
import threading
import time
import uuid
from collections.abc import Generator
from dataclasses import dataclass, field
from datetime import date
from urllib.parse import urlsplit

TIMEOUT = 30  # Sekunden je Anfrage an die Bank
TTL = 300  # Sekunden, die ein Abruf auf die Freigabe wartet
MAX_SESSIONS = 20

log = logging.getLogger("auvo_erp.bank.fints")
# Die Bibliothek protokolliert Antworten der Bank (mit Kontodaten): nicht ins Log der App
logging.getLogger("fints").setLevel(logging.CRITICAL)


class FintsError(Exception):
    """Abruf nicht möglich; Text auf Deutsch, ohne Zugangsdaten."""


class Busy(FintsError):
    """Eine andere Anfrage wartet gerade auf die Bank."""


@dataclass(frozen=True)
class Option:
    id: str
    label: str


@dataclass(frozen=True)
class Ask:
    """Rückfrage an den Benutzer. kind: `method` (TAN-Verfahren wählen), `medium` (Gerät
    wählen), `approve` (in der Banking-App freigeben), `tan` (TAN eingeben); bei Überweisungen
    (seit 0.88) `payee` (Empfänger bestätigen) und intern `ready` (siehe `fints_transfer`)."""

    kind: str
    text: str = ""
    options: list[Option] = field(default_factory=list)
    image: str | None = None  # Bild zum Abfotografieren (data:-URL)
    waiting: bool = False  # Freigabe geprüft, aber noch nicht erteilt
    payee: object | None = None  # Ergebnis der Empfängerprüfung (`fints_transfer.Payee`)


@dataclass(frozen=True)
class Access:
    blz: str
    url: str
    user: str
    customer: str | None
    iban: str
    product_id: str
    version: str


def check_url(value: str) -> str:
    """FinTS-Adresse der Bank prüfen: nur https auf dem üblichen Port, keine IP-Adressen und
    keine Namen im eigenen Netz. ValueError mit deutschem Text."""
    problem = ValueError("Bitte die FinTS-Adresse der Bank angeben, sie beginnt mit https://")
    try:
        url = urlsplit(value.strip())
        port = url.port
    except ValueError:
        raise problem from None
    host = (url.hostname or "").rstrip(".")
    if url.scheme != "https" or port not in (None, 443) or url.username or "." not in host:
        raise problem
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise problem
    if host.rsplit(".", 1)[-1] in ("local", "localhost", "internal", "lan", "home", "box", "arpa"):
        raise problem
    return value.strip()


def make_client(access: Access, pin: str, state: bytes | None):
    """Client der Bibliothek; sammelt Fehlermeldungen der Bank in `bank_errors`."""
    from fints.client import FinTS3PinTanClient
    from fints.segments.dialog import HIRMG2, HIRMS2

    class Client(FinTS3PinTanClient):
        def __init__(self, *args, **kwargs):
            self.bank_errors: list[str] = []
            self.statements_seen = False
            super().__init__(*args, **kwargs)

        def process_response_message(self, dialog, message, internal_send=True):
            for kind in (HIRMG2, HIRMS2):
                for segment in message.find_segments(kind):
                    for r in segment.responses:
                        if r.code.startswith("9"):
                            self.bank_errors.append(f"{r.text} ({r.code})")
            if any(True for _ in message.find_segments("HICAZ")):
                self.statements_seen = True
            return super().process_response_message(dialog, message, internal_send)

    client = Client(
        access.blz,
        access.user,
        pin,
        access.url,
        customer_id=access.customer or None,
        product_id=access.product_id,
        product_version=access.version[:5],
        from_data=state,
    )
    # die Bibliothek setzt kein Zeitlimit und folgt Umleitungen; mit einer PIN beides nicht
    http = client.connection.session
    send = http.request

    def request(method, url, **kwargs):
        return send(method, url, **(kwargs | {"timeout": TIMEOUT, "allow_redirects": False}))

    http.request = request
    return client


def _check(client) -> None:
    """Abbrechen, sobald die Bank einen Fehler gemeldet hat (Meldung der Bank anzeigen)."""
    if client.bank_errors:
        # HIRMG meldet oft nur „teilweise fehlerhaft“, die Ursache steht in HIRMS
        texts = list(dict.fromkeys(client.bank_errors))
        raise FintsError("Die Bank meldet: " + "; ".join(t[:200] for t in texts[:4]))


def _method_name(parameter) -> str:
    return (parameter.name or parameter.technical_id or parameter.security_function).strip()


def _choose_method(client) -> Generator[Ask, str, None]:
    methods = {
        key: p
        for key, p in client.get_tan_mechanisms().items()
        if key != "999" and p.tan_process == "2"
    }
    if not methods:
        raise FintsError("Die Bank bietet für diesen Zugang kein unterstütztes TAN-Verfahren an")
    if len(methods) == 1:
        client.set_tan_mechanism(next(iter(methods)))
        return
    answer = yield Ask(
        "method",
        "Welches TAN-Verfahren nutzt du?",
        [Option(key, _method_name(p)) for key, p in methods.items()],
    )
    if answer not in methods:
        raise FintsError("Unbekanntes TAN-Verfahren")
    client.set_tan_mechanism(answer)


def _choose_medium(client) -> Generator[Ask, str, None]:
    if client.selected_tan_medium or not client.is_tan_media_required():
        return
    _, media = client.get_tan_media() or (None, [])
    if not media:
        _check(client)
    client.bank_errors.clear()
    named = {m.tan_medium_name: m for m in media if m.tan_medium_name}
    if not named:
        return
    if len(named) == 1:
        client.set_tan_medium(next(iter(named.values())))
        return
    answer = yield Ask(
        "medium", "Mit welchem Gerät gibst du frei?", [Option(name, name) for name in named]
    )
    if answer not in named:
        raise FintsError("Unbekanntes Gerät")
    client.set_tan_medium(named[answer])


def _approve(client, response) -> Generator[Ask, str, object]:
    """Solange die Bank eine TAN oder Freigabe verlangt, nachfragen; liefert das Ergebnis."""
    from fints.client import NeedTANResponse

    waiting = False
    while isinstance(response, NeedTANResponse):
        text = (response.challenge or "").strip()
        if text.lower() == "nochallenge":
            text = ""
        if response.decoupled:
            yield Ask("approve", text, waiting=waiting)
            response = client.send_tan(response, "")
        else:
            image = None
            if response.challenge_matrix:
                mime, data = response.challenge_matrix
                if mime in ("image/png", "image/jpeg", "image/gif"):
                    image = f"data:{mime};base64,{base64.b64encode(data).decode()}"
            tan = yield Ask("tan", text, image=image)
            if not tan:
                raise FintsError("TAN fehlt")
            response = client.send_tan(response, tan)
        _check(client)
        waiting = True
    return response


def _camt_formats(client) -> list[str]:
    segment = client.bpd.find_segment_first("HICAZS")
    formats = list(segment.parameter.supported_camt_formats) if segment else []
    camt = [str(f) for f in formats if "camt.052" in str(f)]
    if not camt:
        raise FintsError(
            "Die Bank liefert die Umsätze über FinTS nicht im Format CAMT. Bitte weiter den "
            "Kontoauszug als Datei einlesen"
        )
    return camt


def prepare(client) -> Generator[Ask, str, None]:
    """TAN-Verfahren und Gerät klären, bevor der Dialog beginnt."""
    if client.get_current_tan_mechanism() in (None, "999") or not client.get_tan_mechanisms():
        client.fetch_tan_mechanisms()
        # beim Kennenlernen (Ein-Schritt-Verfahren) melden manche Banken Fehler und liefern die
        # Verfahren trotzdem; entscheidend ist nur, ob sie da sind
        if any(key != "999" for key in client.get_tan_mechanisms()):
            client.bank_errors.clear()
        _check(client)
        yield from _choose_method(client)
    yield from _choose_medium(client)


def open_account(client, iban: str) -> Generator[Ask, str, object]:
    """Im offenen Dialog: Anmeldung freigeben lassen und das Konto suchen."""
    _check(client)
    yield from _approve(client, client.init_tan_response)
    accounts = yield from _approve(client, client.get_sepa_accounts())
    _check(client)
    account = next((a for a in accounts or [] if (a.iban or "").upper() == iban), None)
    if account is None:
        raise FintsError(f"Das Konto {iban} gehört nicht zu diesem Zugang")
    return account


def flow(client, iban: str, start: date, end: date) -> Generator[Ask, str, list[bytes]]:
    """Abruf der gebuchten Umsätze eines Kontos: hält bei Rückfragen an, liefert CAMT-Dateien."""
    yield from prepare(client)
    with client:
        account = yield from open_account(client, iban)
        result = yield from _approve(
            client, client.get_transactions_xml(account, start, end, _camt_formats(client))
        )
        _check(client)
    booked, _pending = result
    if not booked and client.statements_seen:
        # nie still „keine Umsätze“ melden, wenn die Bank welche geschickt hat
        raise FintsError("Die Umsätze der Bank ließen sich nicht zuordnen")
    return [bytes(b) for b in booked if b]


class Session:
    """Laufender Abruf eines Benutzers, an Konto und Mandant gebunden. Bei einer Überweisung
    (seit 0.88) mit `transfer_ids` und ihrem Stand (`fints_transfer.Progress`), beim
    Sammelauftrag (seit 0.95) mit mehreren."""

    def __init__(
        self, client, generator, *, user_id, tenant_id, account_id, transfer_ids=(), progress=None
    ):
        self.token = secrets.token_urlsafe(32)
        self.client = client
        self.user_id: uuid.UUID = user_id
        self.tenant_id: uuid.UUID = tenant_id
        self.account_id: uuid.UUID = account_id
        self.transfer_ids: tuple[uuid.UUID, ...] = tuple(transfer_ids)
        self.progress = progress
        self.order_ids: list[uuid.UUID] = []  # Aufträge in `bank_transfers`
        self.lock = threading.Lock()
        self.expires = time.monotonic() + TTL
        self.ask: Ask | None = None
        self._generator = generator
        self._started = False

    @property
    def busy(self) -> bool:
        """Überweisung, die bei der Bank liegt: nicht durch einen neuen Abruf beenden."""
        return self.progress is not None and self.progress.risk

    def step(self, answer: str | None = None):
        """Weiter bis zur nächsten Rückfrage oder zum Ende (blockiert, im Thread aufrufen)."""
        if not self.lock.acquire(blocking=False):
            raise Busy("Die Bank wird gerade gefragt, bitte kurz warten")
        try:
            self.ask = self._generator.send(answer if self._started else None)
            self._started = True
            self.expires = time.monotonic() + TTL
            return self.ask
        except StopIteration as done:
            if done.value is None:  # von außen beendet
                raise FintsError("Die Sitzung mit der Bank wurde beendet") from None
            return done.value
        except FintsError:
            raise
        except Exception as exc:  # noqa: BLE001 – Texte der Bibliothek können Kontodaten enthalten
            raise self._translate(exc) from None
        finally:
            self.lock.release()

    def _translate(self, exc: Exception) -> FintsError:
        from fints import exceptions as fe

        log.warning("FinTS-Abruf gescheitert: %s", type(exc).__name__)
        try:
            _check(self.client)
        except FintsError as bank:
            if isinstance(exc, fe.FinTSClientPINError):
                return FintsError(
                    f"{bank}. PIN und Zugangsdaten prüfen; nach mehreren falschen Versuchen "
                    "sperrt die Bank den Zugang"
                )
            return bank
        if isinstance(exc, fe.FinTSClientTemporaryAuthError):
            return FintsError("Der Zugang ist bei der Bank gesperrt")
        if isinstance(exc, fe.FinTSConnectionError):
            return FintsError("Die Bank ist unter der FinTS-Adresse nicht erreichbar")
        if isinstance(exc, fe.FinTSUnsupportedOperation):
            return FintsError("Die Bank bietet diesen Abruf über FinTS nicht an")
        return FintsError("Die Antwort der Bank ließ sich nicht verarbeiten")

    def state(self) -> bytes | None:
        """Kennung und Bankparameter für den nächsten Abruf (ohne PIN)."""
        try:
            if not self.client.system_id or str(self.client.system_id) == "0":
                return None
            return self.client.deconstruct(including_private=True)
        except Exception:  # noqa: BLE001 – ohne gespeicherten Stand fragt der nächste Abruf neu
            return None

    def close(self) -> None:
        """Abruf beenden und PIN vergessen; meldet sich, wenn möglich, bei der Bank ab."""
        with self.lock:
            try:
                self._generator.close()
            except Exception:  # noqa: BLE001 – Abmelden ist nur höflich
                pass
            self.client.pin = None
            self.client = None


class Sessions:
    """Offene Abrufe im Speicher des Prozesses."""

    def __init__(self) -> None:
        self._open: dict[str, Session] = {}
        self._lock = threading.Lock()

    def add(self, session: Session) -> None:
        with self._lock:
            old = [t for t, s in self._open.items() if s.account_id == session.account_id]
            if any(self._open[t].busy for t in old):
                raise FintsError("Auf diesem Konto läuft gerade eine Überweisung")
            if any(set(s.transfer_ids) & set(session.transfer_ids) for s in self._open.values()):
                raise FintsError("Diese Überweisung wird gerade gesendet")
            closed = [self._open.pop(t) for t in old]
            full = len(self._open) >= MAX_SESSIONS
            if not full:
                self._open[session.token] = session
        for s in closed:
            _close_later(s)
        if full:
            raise FintsError("Zu viele offene Abrufe, bitte später noch einmal")
        timer = threading.Timer(TTL + 5, self._expire, (session.token,))
        timer.daemon = True
        timer.start()

    def _expire(self, token: str) -> None:
        with self._lock:
            session = self._open.get(token)
            if session is None:
                return
            left = session.expires - time.monotonic()
            if left <= 0:
                del self._open[token]
        if left > 0:
            timer = threading.Timer(left + 1, self._expire, (token,))
            timer.daemon = True
            timer.start()
        else:
            session.close()

    def get(self, token: str, user_id: uuid.UUID, tenant_id: uuid.UUID) -> Session | None:
        with self._lock:
            s = self._open.get(token)
        if s is None or s.expires < time.monotonic():
            return None
        return s if (s.user_id, s.tenant_id) == (user_id, tenant_id) else None

    def transfer_open(self, transfer_id: uuid.UUID) -> bool:
        with self._lock:
            return any(
                transfer_id in s.transfer_ids and s.expires >= time.monotonic()
                for s in self._open.values()
            )

    def remove(self, session: Session) -> None:
        with self._lock:
            self._open.pop(session.token, None)
        _close_later(session)


def _close_later(session: Session) -> None:
    # Abmelden bei der Bank kann dauern: nicht auf die Antwort warten
    threading.Thread(target=session.close, daemon=True).start()


SESSIONS = Sessions()
