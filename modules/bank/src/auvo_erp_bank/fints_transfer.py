"""Überweisen über FinTS mit Empfängerprüfung: einzeln (HKCCS, seit 0.88) oder als Sammelauftrag
(HKCCM, seit 0.95). Ohne Datenbank.

Die Bank gleicht vor der Freigabe Name und IBAN des Empfängers ab (Verification of Payee). Der
Ablauf folgt der Spezifikation „FinTS 3.0 Verification of Payee“ V1.02, Kapitel E.8.1: Maßgeblich
sind die Rückmeldungscodes der Bank, nicht nur das Prüfergebnis.

- 3040/Polling-ID: Ergebnis kommt später, HKVPP allein wiederholen.
- 3945: Der Auftrag ruht. Erst HKVPA mit demselben Auftrag und neuem HKTAN gibt ihn frei.
- 3091: HKVPA nicht senden. 3076: keine Freigabe nötig.

Beim Sammelauftrag nennt der Prüfbericht (pain.002) nur Abweichungen einzeln, Treffer nur als
Anzahl. Wer im Bericht fehlt, gilt deshalb nur als Treffer, wenn die Anzahl dazu passt.

python-fints 5.0.1 kennt nur das sofortige Ergebnis, deshalb steht der Ablauf hier.

Geld fließt höchstens einmal: Jede Nachricht geht genau einmal hinaus. Vor jeder Nachricht, die
den Auftrag ausführen kann, hält der Ablauf mit `Ask("ready")` an, damit der Aufrufer das vorher
speichert. Fehlt danach eine eindeutige Antwort, endet er mit `Unclear`, nie mit einem neuen
Versuch.
"""

import base64
import logging
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable, Generator
from dataclasses import dataclass, field
from decimal import Decimal

from .fints_client import Ask, FintsError, open_account, prepare

POLL_SECONDS = 40  # so lange auf das Ergebnis der Empfängerprüfung warten
FORMATS = ("pain.001.001.09", "pain.001.001.03")
URN = "urn:iso:std:iso:20022:tech:xsd:"

log = logging.getLogger("auvo_erp.bank.fints")


class Rejected(FintsError):
    """Sicher nicht ausgeführt."""


class Unclear(FintsError):
    """Der Auftrag war bei der Bank, eine eindeutige Antwort fehlt."""


@dataclass(frozen=True)
class Payee:
    """Ergebnis der Empfängerprüfung. result: `match`, `close` (ähnlich), `none` (passt nicht),
    `unknown` (nicht prüfbar)."""

    result: str
    name: str | None = None  # Name laut Bank des Empfängers, nur bei `close`
    notice: str = ""  # Hinweis der Bank, muss angezeigt werden


@dataclass(frozen=True)
class Done:
    payee: Payee | None
    text: str  # Rückmeldung der Bank


@dataclass(frozen=True)
class Batch:
    """Sammelauftrag: Empfänger je Ende-zu-Ende-Referenz und Summe."""

    recipients: dict[str, str]
    total: Decimal


@dataclass
class Progress:
    """Stand für den Aufrufer. `risk`: Der Auftrag kann ausgeführt sein oder noch werden."""

    risk: bool = False
    payee: Payee | None = None  # beim Sammelauftrag das ungünstigste Ergebnis
    payees: dict[str, Payee] = field(default_factory=dict)  # Sammelauftrag: je Referenz
    codes: list[str] = field(default_factory=list)
    order_hash: str | None = None  # Prüfsumme des Auftrags
    partial: bool = False  # Sammelauftrag: Teilausführung möglich


RESULTS = {"RCVC": "match", "RVMC": "close", "RVNM": "none", "RVNA": "unknown"}
PENDING = ("PDNG", "PNDG")  # beide Schreibweisen kommen vor
# Bei Fehlern mit diesen Codes ist offen, ob die Bank ausgeführt hat
INDIFFERENT = ("9000",)
# Sammelauftrag: einzelne Posten fehlerhaft, die übrigen können ausgeführt sein
PARTIAL = ("3210", "3220", "9220")


def _codes(response, *segments) -> list:
    """Rückmeldungen zu den Segmenten; ohne Segmente alle zu Aufträgen (HIRMS)."""
    from fints.segments.dialog import HIRMS2

    if segments:
        return [r for s in segments for r in response.responses(s)]
    return [r for s in response.find_segments(HIRMS2) for r in s.responses]


def _global_codes(response) -> list:
    from fints.segments.dialog import HIRMG2

    return [r for s in response.find_segments(HIRMG2) for r in s.responses]


def _text(codes) -> str:
    return "; ".join(dict.fromkeys(f"{r.text} ({r.code})"[:200] for r in codes))[:1000]


def _confirmed(response, ignored: set[int]) -> bool:
    from fints.segments.dialog import HIRMS2

    return any(
        r.code in ("0010", "0020")
        for s in response.find_segments(HIRMS2)
        if s.header.reference not in ignored
        for r in s.responses
    )


def _check_errors(progress: Progress, response, *checks) -> None:
    """Fehler der Bank: abgelehnt, oder unklar, wenn die Meldungen das nicht hergeben. `checks`:
    Segmente der Empfängerprüfung, deren Erfolg nichts über den Auftrag sagt."""
    codes = _codes(response)
    errors = [r for r in codes if r.code.startswith("9")]
    if not errors:
        errors = [r for r in _global_codes(response) if r.code.startswith("9")]
    if not errors:
        return
    text = "Die Bank meldet: " + _text(errors)
    ignored = {s.header.number for s in checks}
    maybe_done = any(
        r.code in INDIFFERENT
        or (progress.partial and r.code in PARTIAL)
        or "bereits" in (r.text or "").lower()
        for r in errors
    ) or _confirmed(response, ignored)
    if maybe_done and progress.risk:
        raise Unclear(text)
    progress.risk = False
    raise Rejected(text)


def _root(data: bytes) -> ET.Element | None:
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        return None
    try:
        return ET.fromstring(data)
    except ET.ParseError:
        return None


def _local(e: ET.Element) -> str:
    return e.tag.rsplit("}", 1)[-1]


def _first(parent: ET.Element, name: str) -> str | None:
    for e in parent.iter():
        if _local(e) == name and (e.text or "").strip():
            return (e.text or "").strip()
    return None


def parse_report(data: bytes) -> tuple[str | None, str | None]:
    """Status und gemeldeter Name aus pain.002: je Überweisung vor Zahlungsblock vor Datei."""
    root = _root(data)
    if root is None:
        return None, None
    for tag, status in (
        ("TxInfAndSts", "TxSts"),
        ("OrgnlPmtInfAndSts", "PmtInfSts"),
        ("OrgnlGrpInfAndSts", "GrpSts"),
    ):
        for block in (e for e in root.iter() if _local(e) == tag):
            found = _first(block, status)
            if found:
                name = _first(block, "AddtlInf") if tag == "TxInfAndSts" else None
                return found, name
    return None, None


@dataclass
class BatchReport:
    """Prüfbericht zum Sammelauftrag: Status und gemeldeter Name je Ende-zu-Ende-Referenz (nur
    Abweichungen), Anzahl je Status und Status über den ganzen Auftrag."""

    items: dict[str, tuple[str, str | None]] = field(default_factory=dict)
    counts: dict[str, int] = field(default_factory=dict)
    status: str | None = None


def parse_batch_report(data: bytes) -> BatchReport | None:
    root = _root(data)
    if root is None:
        return None
    report = BatchReport()
    for e in root.iter():
        if _local(e) == "TxInfAndSts":
            ref, found = _first(e, "OrgnlEndToEndId"), _first(e, "TxSts")
            if ref and found:
                report.items[ref.lower()] = (found, _first(e, "AddtlInf"))
    # die Anzahlen stehen für die Datei und wortgleich noch einmal für den Zahlungsblock
    for tag, status in (("OrgnlGrpInfAndSts", "GrpSts"), ("OrgnlPmtInfAndSts", "PmtInfSts")):
        block = next((e for e in root.iter() if _local(e) == tag), None)
        if block is None:
            continue
        report.status = report.status or _first(block, status)
        for e in block.iter() if not report.counts else ():
            if _local(e) == "NbOfTxsPerSts":
                number, found = _first(e, "DtldNbOfTxs"), _first(e, "DtldSts")
                if found and (number or "").isdigit():
                    report.counts[found] = int(number)
    return report


def batch_payees(reports: list, recipients: dict[str, str], confirmed: bool) -> dict[str, Payee]:
    """Ergebnis je Empfänger. `confirmed`: Die Bank meldet „keine Abweichung“ ohne Bericht."""
    items: dict[str, tuple[str, str | None]] = {}
    counts: dict[str, int] = {}
    status = None
    rest_of_report = b""
    for hivpp in reports:  # schrittweise oder fortgeschrieben: Die letzte Angabe gilt
        if not hivpp.payment_status_report:
            continue
        # große Berichte kommen in Stücken, die erst zusammen lesbar sind
        rest_of_report += bytes(hivpp.payment_status_report)
        report = parse_batch_report(rest_of_report)
        if report is None:
            continue
        rest_of_report = b""
        items |= report.items
        counts, status = report.counts or counts, report.status or status
    if rest_of_report:
        raise Rejected("Das Ergebnis der Empfängerprüfung ließ sich nicht lesen")
    if not counts and not items and status in RESULTS:
        counts = {status: len(recipients)}  # nur ein Ergebnis für alle
    # vorläufige Angaben zählen nicht: Ein späterer Treffer wird nicht mehr einzeln genannt
    final = {
        ref: item for ref, item in items.items() if item[0] not in PENDING and ref in recipients
    }
    missing = [ref for ref in recipients if ref not in final]
    if counts:
        named = [code for code, _ in final.values()]
        rest = {code: n - named.count(code) for code, n in counts.items() if n - named.count(code)}
        if rest.get("RVNM"):
            raise Rejected(
                "Bei einem Empfänger passt der Name laut Bank nicht zur IBAN, die Bank nennt aber "
                "nicht, bei welchem. Bitte einzeln überweisen"
            )
        matched = rest == ({"RCVC": len(missing)} if missing else {})
    else:
        matched = confirmed and not items
    out = {}
    for ref in recipients:
        code, name = final.get(ref, ("RCVC" if matched else "RVNA", None))
        result = RESULTS.get(code, "unknown")
        out[ref] = Payee(result, name[:140] if name and result == "close" else None)
    return out


def _is_unfinished(hivpp) -> bool:
    """Noch kein Ergebnis: Die VOP-ID kommt erst mit der abschließenden Antwort."""
    single = hivpp.vop_single_result
    if single is not None and single.result in PENDING:
        return True
    return not hivpp.vop_id and not (single is not None and single.result)


def _payee(reports: list) -> Payee:
    code = name = None
    notice = ""
    for hivpp in reports:  # spätere Lieferungen ergänzen frühere
        notice = (hivpp.manual_authorization_notice or "").strip() or notice
        single = hivpp.vop_single_result
        if single is not None and single.result:
            code, name = single.result, (single.close_match_name or name)
        elif hivpp.payment_status_report:
            found, found_name = parse_report(bytes(hivpp.payment_status_report))
            code, name = (found or code), (found_name or name)
    result = RESULTS.get(code or "", "unknown")
    return Payee(result, name[:140] if name and result == "close" else None, notice[:4000])


class _Order:
    """Ein Auftrag im offenen Dialog."""

    def __init__(self, client, segment, progress: Progress, batch: Batch | None = None):
        from fints.segments.auth import HKVPA1, HKVPP1, PSRD1

        self.client = client
        self.dialog = client._standing_dialog
        self.segment = segment
        self.progress = progress
        self.batch = batch
        self._vpp = lambda **kw: HKVPP1(supported_reports=PSRD1(psrd=[self.report_format]), **kw)
        self._vpa = lambda vop_id: HKVPA1(vop_id=vop_id)
        self.report_format = client._find_vop_format_for_segment(segment)

    def _send(self, *segments):
        response = self.dialog.send(*segments)
        self.progress.codes += [r.code for r in _codes(response)]
        return response

    def _tan(self):
        return self.client._get_tan_segment(self.segment, "4")

    def run(self) -> Generator[Ask, str, str]:
        from fints.segments.auth import HIVPP1

        if not self.client._need_twostep_tan_for_segment(self.segment):
            # ohne Freigabe durch den Kontoinhaber wird hier nie überwiesen
            raise Rejected("Die Bank verlangt für Überweisungen keine Freigabe")
        tan = self._tan()
        yield Ask("ready")
        self.progress.risk = True
        check = [self._vpp()] if self.report_format else []
        response = self._send(*check, self.segment, tan)
        _check_errors(self.progress, response, *check)
        codes = {r.code for r in _codes(response)}
        if "3945" in codes:
            self.progress.risk = False  # der Auftrag ruht bis zum HKVPA
        vop_id = None
        if check:
            hivpp = response.find_segment_first(HIVPP1)
            reports = [hivpp] if hivpp is not None else []
            if reports:
                if _is_unfinished(hivpp) and "3091" not in codes:
                    reports += self._poll(response, hivpp)
                vop_id = reports[-1].vop_id
            if self.batch:
                self.progress.payee = self._batch_payee(reports, codes)
            elif reports:
                self.progress.payee = _payee(reports)
        payee = self.progress.payee
        if "3945" in codes:
            if not vop_id:
                raise Rejected("Die Bank hat kein Ergebnis der Empfängerprüfung geliefert")
            yield from self._ask_payee(payee)
            tan = self._tan()
            yield Ask("ready")
            self.progress.risk = True
            # derselbe Auftrag Byte für Byte, sonst lehnt die Bank ab
            confirm = self._vpa(vop_id)
            response = self._send(confirm, self.segment, tan)
            _check_errors(self.progress, response, confirm)
            if "3945" in {r.code for r in _codes(response)}:
                self.progress.risk = False
                raise Rejected("Die Bank nimmt den Auftrag trotz Bestätigung nicht an")
            return (yield from self._release(response, tan, None))

        # beim Sammelauftrag zählt eine genannte Abweichung auch mit 3091
        if payee is not None and payee.result != "match" and (self.batch or "3091" not in codes):
            yield from self._ask_payee(payee)
        confirm = vop_id if vop_id and "3091" not in codes else None
        return (yield from self._release(response, tan, confirm))

    def _batch_payee(self, reports: list, codes: set[str]) -> Payee:
        """Ergebnis je Empfänger merken und das ungünstigste liefern."""
        confirmed = bool(codes & {"0025", "3091"})
        try:
            payees = batch_payees(reports, self.batch.recipients, confirmed)
        except Rejected as exc:
            if self.progress.risk:
                raise Unclear(str(exc)) from None
            raise
        self.progress.payees = payees
        results = {p.result for p in payees.values()}
        worst = next((r for r in ("none", "close", "unknown") if r in results), "match")
        notice = next(
            (n for r in reversed(reports) if (n := (r.manual_authorization_notice or "").strip())),
            "",
        )
        return Payee(worst, None, notice[:4000])

    def _ask_payee(self, payee: Payee | None) -> Generator[Ask, str, None]:
        if payee is not None and payee.result == "match":
            return
        if payee is not None and payee.result == "none":
            text = (
                "Der Name passt laut Bank nicht zur IBAN. Die Überweisung wurde nicht freigegeben"
            )
            if self.batch:
                names = ", ".join(
                    self.batch.recipients[ref]
                    for ref, p in self.progress.payees.items()
                    if p.result == "none"
                )
                text = (
                    f"Der Name passt laut Bank nicht zur IBAN: {names}. Der ganze Sammelauftrag "
                    "wurde nicht freigegeben"
                )
            raise Unclear(text) if self.progress.risk else Rejected(text)
        answer = yield Ask("payee", payee.notice if payee else "", payee=payee)
        if answer != "ok":
            text = "Empfänger nicht bestätigt, nicht überwiesen"
            raise Unclear(text) if self.progress.risk else Rejected(text)

    def _poll(self, response, hivpp) -> list:
        """HKVPP allein wiederholen, mit Polling-ID und Aufsetzpunkt, bis die VOP-ID da ist."""
        from fints.segments.auth import HIVPP1

        reports = []
        deadline = time.monotonic() + POLL_SECONDS
        while True:
            touchdown = next(
                (p for r in _codes(response) if r.code == "3040" for p in r.parameters if p), None
            )
            if not touchdown and not hivpp.polling_id:
                return reports
            wait = min(max(int(hivpp.wait_for_seconds or 1), 1), 9)
            if time.monotonic() + wait > deadline:
                text = "Die Empfängerprüfung der Bank dauert zu lange, bitte später noch einmal"
                raise Unclear(text) if self.progress.risk else Rejected(text)
            time.sleep(wait)
            values = {}
            if hivpp.polling_id:
                values["polling_id"] = hivpp.polling_id
            if touchdown:
                values["aufsetzpunkt"] = touchdown
            segment = self._vpp(**values)
            response = self._send(segment)
            _check_errors(self.progress, response, segment)
            found = response.find_segment_first(HIVPP1)
            if found is None:
                return reports
            # die Bank schickt die Polling-ID nicht in jeder Antwort wieder mit
            if not found.polling_id:
                found.polling_id = hivpp.polling_id
            hivpp = found
            reports.append(hivpp)
            if not _is_unfinished(hivpp):
                return reports

    def _release(self, response, tan, vop_id) -> Generator[Ask, str, str]:
        """Freigabe einholen; `vop_id`: Prüfergebnis dabei mit HKVPA bestätigen (Abbildung 3)."""
        waiting = False
        proof = (self.segment,)  # Rückmeldungen dazu belegen die Ausführung
        while True:
            codes = _codes(response)
            numbers = {r.code for r in codes}
            pending = next((r.code for r in codes if r.code in ("0030", "3955", "3956")), None)
            if pending is None:
                if "3076" in numbers and vop_id:
                    # keine Freigabe nötig, die Bestätigung der Prüfung aber schon
                    confirm = self._vpa(vop_id)
                    vop_id = None
                    response = self._send(confirm)
                    _check_errors(self.progress, response)
                    proof = (confirm,)
                    continue
                if "3076" in numbers:
                    proof += (tan,)
                # die Meldung kann auch schon beim Einreichen gekommen sein
                if self.batch and set(PARTIAL) & set(self.progress.codes):
                    partial = _text([r for r in codes if r.code in PARTIAL])
                    raise Unclear(
                        "Die Bank hat den Sammelauftrag nur teilweise angenommen"
                        + (f": {partial}" if partial else "")
                    )
                done = [r for r in _codes(response, *proof) if r.code in ("0010", "0020")]
                if not done:
                    raise Unclear("Die Bank hat die Ausführung nicht bestätigt")
                self.progress.risk = False
                return _text(done)
            if pending != "3956":
                hitan = next((s for s in response.find_segments("HITAN") if s.task_reference), None)
                if hitan is None:
                    raise Unclear("Die Bank hat keine Freigabe angefordert")
                task = hitan
                decoupled = pending == "3955"
            answer = yield self._question(task, decoupled, waiting)
            if not decoupled and not answer:
                self.progress.risk = False
                raise Rejected("TAN fehlt, nicht überwiesen")
            tan = self.client._get_tan_segment(self.segment, "S" if decoupled else "2", task)
            if not decoupled:
                yield Ask("ready")
                self.client._pending_tan = answer
            confirm = [self._vpa(vop_id)] if vop_id else []
            vop_id = None  # nur einmal bestätigen
            self.progress.risk = True
            response = self._send(*confirm, tan)
            _check_errors(self.progress, response, *confirm)
            # die Bestätigung der Prüfung allein belegt noch keine Ausführung
            proof = (tan, self.segment)
            waiting = True

    def _question(self, task, decoupled: bool, waiting: bool) -> Ask:
        from fints.client import NeedTANResponse

        challenge = NeedTANResponse(
            self.segment, task, None, self.client.is_challenge_structured(), decoupled
        )
        text = (challenge.challenge or "").strip()
        if text.lower() == "nochallenge":
            text = ""
        if decoupled:
            return Ask("approve", text, waiting=waiting, payee=self.progress.payee)
        # die TAN geht erst mit der Antwort hinaus: ohne sie führt die Bank nichts aus
        self.progress.risk = False
        image = None
        if challenge.challenge_matrix:
            mime, data = challenge.challenge_matrix
            if mime in ("image/png", "image/jpeg", "image/gif"):
                image = f"data:{mime};base64,{base64.b64encode(data).decode()}"
        return Ask("tan", text, image=image, payee=self.progress.payee)


def _format(client) -> str:
    """Format der Überweisung laut Bank (HISPAS), neuestes zuerst."""
    segment = client.bpd.find_segment_first("HISPAS")
    offered = [str(f) for f in segment.parameter.supported_sepa_formats] if segment else []
    for name in FORMATS:
        if any(name in f for f in offered):
            return name
    raise Rejected("Die Bank nimmt keines der unterstützten Formate für Überweisungen an")


def _batch_command(client, batch: Batch):
    """Segment für den Sammelauftrag, wenn die Bank ihn mit Empfängerprüfung annimmt. Das
    Kennzeichen „Einzelbuchung erlaubt“ gilt laut Spezifikation nicht für pain.001 mit
    `BtchBookg`; ob einzeln gebucht wird, zeigt erst der Kontoauszug."""
    from fints.segments.transfer import HKCCM1

    params, command = client._find_highest_supported_command(HKCCM1, return_parameter_segment=True)
    check = client.bpd.find_segment_first("HIVPPS")
    if check is None or "HKCCM" not in [str(s) for s in check.parameter.payment_order_segment]:
        raise Rejected(
            "Die Bank bietet für Sammelaufträge keine Empfängerprüfung an. Bitte einzeln "
            "überweisen oder die SEPA-Datei nutzen"
        )
    limits = [params.parameter.max_transfer_count, check.parameter.max_trans]
    limit = min((int(n) for n in limits if n), default=None)
    if limit is not None and len(batch.recipients) > limit:
        raise Rejected(f"Die Bank nimmt höchstens {limit} Überweisungen je Sammelauftrag an")
    return command


def flow(
    client,
    iban: str,
    build: Callable[[str, str], bytes],
    progress: Progress,
    batch: Batch | None = None,
) -> Generator[Ask, str, Done]:
    """Überweisung vom Konto `iban`, mit `batch` als Sammelauftrag. `build(format, bic)` liefert
    den Auftrag (pain.001)."""
    from fints import exceptions as fe
    from fints.formals import Amount1
    from fints.segments.transfer import HKCCS1

    done = None
    progress.partial = batch is not None
    try:
        yield from prepare(client)
        with client:
            account = yield from open_account(client, iban)
            try:
                if batch:
                    command = _batch_command(client, batch)
                else:
                    command = client._find_highest_supported_command(HKCCS1)
            except fe.FinTSUnsupportedOperation:
                kind = "Sammelüberweisungen" if batch else "Überweisungen"
                raise Rejected(f"Die Bank bietet {kind} über FinTS nicht an") from None
            name = _format(client)
            segment = command(
                account=command._fields["account"].type.from_sepa_account(account),
                sepa_descriptor=URN + name,
                sepa_pain_message=build(name, account.bic or ""),
                **({"sum_amount": Amount1(batch.total, "EUR")} if batch else {}),
            )
            text = yield from _Order(client, segment, progress, batch).run()
            done = Done(progress.payee, text)
    except (Rejected, Unclear):
        raise
    except Exception as exc:
        if done is not None:  # nur das Abmelden ist gescheitert
            return done
        if progress.risk:
            log.warning("FinTS-Überweisung ohne eindeutige Antwort: %s", type(exc).__name__)
            raise Unclear("Die Verbindung zur Bank ist nach dem Senden abgebrochen") from None
        raise
    return done
