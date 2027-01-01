"""Nachgebildete Bank für FinTS 3.0 (PIN/TAN) auf 127.0.0.1, erfundene Daten. Sie spricht das echte
Protokoll, die Bibliothek läuft also unverändert dagegen. Aufbau angelehnt an den Testserver von
python-fints."""

import base64
import http.server
import re
import threading

from fints.formals import (
    BankIdentifier,
    EncryptionAlgorithm,
    KeyName,
    SecurityDateTime,
    SecurityIdentificationDetails,
    SecurityProfile,
)
from fints.segments.message import HNHBK3, HNHBS1, HNVSD1, HNVSK3
from fints.types import SegmentSequence

BLZ = "37040044"
IBAN2 = "DE75512108001245126199"
FORMAT = "urn?:iso?:std?:iso?:20022?:tech?:xsd?:camt.052.001.08"
PUSH = "946:2:PUSH:Decoupled::SecureGo plus:6:1:Freigabe:999:N:1:N:0:0:N:N:00:0:N:1:60:2:2:J:J"
PAIN002 = "urn?:iso?:std?:iso?:20022?:tech?:xsd?:pain.002.001.10"
SMS = "942:2:MTAN2:mobileTAN::mobile TAN:6:1:SMS:999:N:1:N:0:0:N:N:00:0:N:1"


class FakeBank:
    """`polls`: so oft ist die Freigabe noch nicht da; `init_sca`: Freigabe bei der Anmeldung,
    `fetch_sca`: beim Abruf; `methods`: Verfahren des Benutzers; `fail`: Fehler beim Abruf."""

    def __init__(self, iban: str, statements: list[bytes]):
        self.iban = iban
        self.statements = statements
        self.methods = ["946"]
        self.polls = 1
        self.init_sca = True
        self.fetch_sca = False
        self.camt = True
        self.fail: str | None = None
        self.pin = "98765"
        self.messages: list[bytes] = []
        self.logins = 0
        self.product = b""
        self.reference: str | None = None  # falscher Bezug der Umsätze (Fehler der Bank)
        self._segment = ""
        self._dialogs = 0
        self._pending: dict[str, dict] = {}
        # Überweisungen: Ergebnis der Empfängerprüfung (None = Bank ohne Prüfung), `vop_style`
        # inline (Ergebnis sofort), async (Ergebnis später: Polling-ID, Aufsetzpunkt, pain.002),
        # `vop_polls` Zwischenstände, `held` Auftrag ruht (3945), `waive` keine Freigabe (3076),
        # `drop` Verbindung bricht bei diesem Schritt ab: order, confirm oder release
        self.vop: str | None = "RCVC"
        self.vop_style = "async"
        self.vop_polls = 1
        self.vop_name = "Textil Grosshandel Nord GmbH & Co KG"
        self.waive = False
        self.drop: str | None = None
        self.release: str | None = None  # Fehler nach der Freigabe
        self.transfers = True
        self.formats = ["pain.001.001.03", "pain.001.001.09"]
        self.executed: list[bytes] = []
        # Sammelauftrag: Ergebnis je IBAN (sonst Treffer), `batch_report` vollständig („V“) oder
        # schrittweise („S“), „kaputt“ oder „ohne Anzahl“; `batch_vop` Prüfung für HKCCM angeboten
        self.batch = True
        self.batch_vop = True
        self.batch_max = 100
        self.batch_results: dict[str, str] = {}
        self.batch_report = "V"
        self.batch_done = "0020::Auftrag ausgeführt"
        self.batch_note: str | None = None  # Hinweis schon beim Einreichen
        self._held: bytes | None = None
        handler = type("Handler", (_Handler,), {"bank": self})
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def seen(self, segment: str) -> int:
        return sum(m.count(f"'{segment}:".encode()) for m in self.messages)

    def _bpd(self) -> str:
        camt = f"HICAZS:10:1:4+1+1+1+365:J:N:{FORMAT}'" if self.camt else ""
        formats = ":".join(f"urn?:iso?:std?:iso?:20022?:tech?:xsd?:{f}" for f in self.formats)
        pay = "HICCSS:11:1:4+1+1+1'" if self.transfers else ""
        if self.batch:
            pay += f"HICCMS:13:1:4+1+1+1+{self.batch_max}:J:N'"
        if self.vop:
            orders = "HKCCS:HKCCM" if self.batch_vop else "HKCCS"
            pay += f"HIVPPS:12:1:4+1+1+1+0:N:V:N:N:{PAIN002}:{orders}'"
        return (
            f"HIBPA:6:3:4+78+280:{BLZ}+Testbank+1+1+300+500'"
            f"HISPAS:9:1:4+1+1+1+J:J:N:{formats}'{pay}"
            f"{camt}HITANS:53:7:4+1+1+1+J:N:0:{PUSH}:{SMS}'"
            "HIPINS:54:1:4+1+1+1+5:20:6:Benutzer ID::HKSPA:N:HKTAN:N:HKCAZ:J:HKCCS:J:HKCCM:J'"
        )

    def _challenge(self, version: str, number: str, ref: str, push: bool, kind: str) -> str:
        self._pending[ref] = {"polls": self.polls, "kind": kind, "segment": self._segment}
        code, text = ("3955", "Bitte in der App freigeben") if push else ("0030", "TAN aus der SMS")
        return (
            f"HIRMS::2:{number}+{code}::Auftrag empfangen'"
            f"HITAN::{version}:{number}+4++{ref}+{text}'"
        )

    def _camt_segment(self, segment: str) -> str:
        docs = ":".join(f"@{len(s)}@{s.decode('latin-1')}" for s in self.statements)
        return f"HICAZ::1:{segment}+{self.iban}:GENODE23X42:1::280:{BLZ}+{FORMAT}+{docs}'"

    def _batch_hivpp(self, number: str, final: bool) -> str:
        """Prüfbericht zum Sammelauftrag: nur Abweichungen einzeln, Treffer nur als Anzahl."""
        xml = self._checked.decode()
        refs = re.findall(r"<EndToEndId>(.*?)</EndToEndId>.*?<IBAN>(.*?)</IBAN>", xml, re.S)
        codes = {ref: self.batch_results.get(iban, "RCVC") for ref, iban in refs}
        if not final:
            codes = dict.fromkeys(codes, "PNDG")
        numbers = {c: list(codes.values()).count(c) for c in codes.values()}
        counts = "".join(
            f"<NbOfTxsPerSts><DtldNbOfTxs>{n}</DtldNbOfTxs><DtldSts>{c}</DtldSts></NbOfTxsPerSts>"
            for c, n in numbers.items()
        )
        if self.batch_report == "ohne Anzahl":
            counts = ""
        details = "".join(
            f"<TxInfAndSts><OrgnlEndToEndId>{ref}</OrgnlEndToEndId><TxSts>{code}</TxSts>"
            + (
                f"<StsRsnInf><AddtlInf>{self.vop_name}</AddtlInf></StsRsnInf>"
                if code == "RVMC"
                else ""
            )
            + "</TxInfAndSts>"
            for ref, code in codes.items()
            if code != "RCVC"
        )
        report = (
            '<Document xmlns="urn:iso:std:iso:20022:tech:xsd:pain.002.001.10"><CstmrPmtStsRpt>'
            f"<OrgnlGrpInfAndSts><OrgnlNbOfTxs>{len(codes)}</OrgnlNbOfTxs>{counts}"
            f"</OrgnlGrpInfAndSts><OrgnlPmtInfAndSts>{counts}{details}</OrgnlPmtInfAndSts>"
            "</CstmrPmtStsRpt></Document>"
        ).replace("&", "&amp;")
        if self.batch_report == "kaputt":
            report = report[:-20]
        polling, vop_id = ("", "@4@VOP1") if final else ("@4@POLL", "")
        notice = "Bitte Empfaenger pruefen" if final and self.batch_results else ""
        return f"HIVPP::1:{number}+{vop_id}++{polling}+{PAIN002}+@{len(report)}@{report}++{notice}'"

    def _hivpp(self, number: str, final: bool) -> str:
        """Prüfergebnis: Segment HIVPP mit Bezug auf HKVPP."""
        if self._is_batch:
            return self._batch_hivpp(number, final)
        if not final:
            return f"HIVPP::1:{number}+++@4@POLL++++++2'"
        notice = "" if self.vop == "RCVC" else "Bitte Empfaenger pruefen"
        if self.vop_style == "inline":
            name = self.vop_name if self.vop == "RVMC" else ""
            return f"HIVPP::1:{number}+@4@VOP1+++++{IBAN2}::{name}::{self.vop}+{notice}'"
        info = f"<AddtlInf>{self.vop_name}</AddtlInf>" if self.vop == "RVMC" else ""
        report = (
            '<Document xmlns="urn:iso:std:iso:20022:tech:xsd:pain.002.001.10"><CstmrPmtStsRpt>'
            "<OrgnlGrpInfAndSts><StsRsnInf><AddtlInf>Legende</AddtlInf></StsRsnInf>"
            "</OrgnlGrpInfAndSts><OrgnlPmtInfAndSts><TxInfAndSts>"
            f"<TxSts>{self.vop}</TxSts><StsRsnInf>{info}</StsRsnInf>"
            "</TxInfAndSts></OrgnlPmtInfAndSts></CstmrPmtStsRpt></Document>"
        ).replace("&", "&amp;")
        return f"HIVPP::1:{number}+@4@VOP1+++{PAIN002}+@{len(report)}@{report}++{notice}'"

    def _transfer(self, dialog: str, message: bytes, text: str, hktan, push: bool) -> str:
        """HKVPP, HKVPA und HKCCS nach der Spezifikation VOP 1.02, Kapitel E.8.1."""
        order = re.search(rb"'HKCC[SM]:(\d+):1\+(.*?)\+@(\d+)@", message)
        vpp = re.search(r"'HKVPP:(\d+):1", text)
        vpa = re.search(r"'HKVPA:(\d+):1\+@4@VOP1", text)
        out = []
        if order is None:
            if vpp:  # Ergebnis nachfragen: nur mit Polling-ID und Aufsetzpunkt
                if "@4@POLL" not in text or "scroll" not in text:
                    return f"HIRMS::2:{vpp[1]}+9210::VOP-Auftrag ungültig'"
                self._vop_left -= 1
                if self._vop_left > 0:
                    out.append(f"HIRMS::2:{vpp[1]}+3040::Weitere Informationen:scroll'")
                else:
                    out.append(f"HIRMS::2:{vpp[1]}+0020::Auftrag ausgeführt'")
                out.append(self._hivpp(vpp[1], self._vop_left <= 0))
            return "".join(out)
        number = order[1].decode()
        xml = message[order.end() : order.end() + int(order[3])]
        self._is_batch = b"'HKCCM:" in message
        self._checked = xml
        clean = not self.batch_results if self._is_batch else self.vop == "RCVC"
        if vpa:
            if self.drop == "confirm":
                raise ConnectionError
            if xml != self._held:
                return f"HIRMS::2:{number}+9010::Auftrag weicht vom Ursprungsauftrag ab'"
            out.append(f"HIRMS::2:{vpa[1]}+0020::Ausführungsbestätigung erhalten'")
        elif self.vop and not vpp:
            return f"HIRMS::2:{number}+9076::Namensabgleich erforderlich'"
        elif self.vop:
            if self.drop == "order":
                raise ConnectionError
            later = self.vop_style == "async"
            if later:
                self._vop_left = self.vop_polls
                out.append(f"HIRMS::2:{vpp[1]}+3040::Weitere Informationen:scroll'")
            out.append(self._hivpp(vpp[1], not later))
            if later or not clean:
                self._held = xml
                out.append(f"HIRMS::2:{hktan[1]}+3905::Keine Challenge+3945::Keine Freigabe'")
                return "".join(out)
            out.append(f"HIRMS::2:{vpp[1]}+3091::VOP-Ausführungsauftrag nicht benötigt'")
        if self.fail:
            return "".join(out) + f"HIRMS::2:{number}+{self.fail}'"
        if self.waive:
            self.executed.append(xml)
            out.append(f"HIRMS::2:{number}+0010::Auftrag entgegengenommen'")
            out.append(f"HIRMS::2:{hktan[1]}+3076::Keine starke Authentifizierung nötig'")
            return "".join(out)
        self._held = xml
        if self._is_batch and self.batch_note:
            out.append(f"HIRMS::2:{number}+{self.batch_note}'")
        out.append(self._challenge(hktan[2], hktan[1], f"pay{dialog}", push, "pay"))
        return "".join(out)

    def answer(self, dialog: str, message: bytes) -> str:
        text = message.decode("latin-1")
        login = re.search(r"HNSHA:\d+:\d+\+[^+]*\+[^+]*\+([^:+?']+)(?::([^:+?']+))?'", text)
        if login is None or login[1] != self.pin:
            return "HIRMG::2+9910::PIN ungültig'"
        tan = login[2]
        push = "HNVSK" in text and "PIN:2+946" in text or self.methods == ["946"]
        out = ["HIRMG::2+0010::Nachricht entgegengenommen'"]
        two_step = "PIN:2" in text
        hktan = re.search(r"'HKTAN:(\d+):(\d+)(?::\d+)?\+([24S])(?:\+([A-Z]*))?", text)
        if m := re.search(r"'HKVVB:(\d+):3\+(\d+)\+(\d+)\+\d\+([^+]*)\+", text):
            self.product = m[4].encode()
            allowed = ":".join(self.methods)
            out.append(f"HIRMS::2:{m[1]}+3920::Zugelassene Verfahren:{allowed}+0901::PIN gültig'")
            if m[2] != "78":
                out.append(self._bpd())
            out.append(
                f"HIUPA:57:4:4+test1+3+0'HIUPD:58:6:4+1::280:{BLZ}+{self.iban}+test1++EUR+Muster"
                "++Girokonto++HKSPA:1+HKCAZ:1+HKCCS:1+HKCCM:1'"
            )
            if two_step:
                self.logins += 1
                if hktan and self.init_sca:
                    out.append(self._challenge(hktan[2], hktan[1], f"init{dialog}", push, "init"))
        if "'HKSYN:" in text:
            out.append("HISYN::4:5+SYSTEM0001'")
        if "'HKSPA:" in text:
            out.append(f"HISPA::1:4+J:{self.iban}:GENODE23X42:1::280:{BLZ}'")
        if m := re.search(r"'HKCAZ:(\d+):1", text):
            self._segment = m[1]
            if self.fail:
                out.append(f"HIRMS::2:{m[1]}+{self.fail}'")
            elif self.fetch_sca and hktan:
                out.append(self._challenge(hktan[2], hktan[1], f"fetch{dialog}", push, "fetch"))
            elif self.statements:
                out.append(self._camt_segment(self.reference or m[1]))
            else:
                out.append(f"HIRMS::2:{m[1]}+3010::Keine Umsätze'")
        if re.search(r"'HK(CCS|CCM|VPP|VPA):", text) and not (hktan and hktan[3] in "2S"):
            out.append(self._transfer(dialog, message, text, hktan, push))
        if hktan and hktan[3] in "2S":
            ref = re.search(r"'HKTAN:[^']*?((?:init|fetch|pay)\w+)", text)[1]
            task = self._pending[ref]
            if hktan[3] == "S" and task["polls"] > 0:
                task["polls"] -= 1
                out.append(f"HIRMS::2:{hktan[1]}+3956::Freigabe steht noch aus'")
                out.append(f"HITAN::{hktan[2]}:{hktan[1]}+S++{ref}'")
            elif hktan[3] == "2" and tan != "123456":
                out.append(f"HIRMS::2:{hktan[1]}+9941::TAN ungültig'")
            elif task["kind"] == "pay" and self.release:
                out.append(f"HIRMS::2:{hktan[1]}+0900::Freigabe erfolgreich+{self.release}'")
            else:
                if task["kind"] == "pay":
                    self.executed.append(self._held)
                    if self.drop == "release":
                        raise ConnectionError
                paid = task["kind"] == "pay" and self._is_batch
                result = self.batch_done if paid else "0020::Auftrag ausgeführt"
                out.append(f"HIRMS::2:{hktan[1]}+{result}'")
                out.append(f"HITAN::{hktan[2]}:{hktan[1]}+{hktan[3]}++{ref}'")
                if task["kind"] == "fetch":
                    out.append(self._camt_segment(task["segment"]))
        return "".join(out)

    def process(self, message: bytes) -> bytes:
        self.messages.append(message)
        dialog = re.match(rb"HNHBK:1:3\+\d+\+300\+([^+]+)\+(\d+)", message)
        name, number = dialog[1].decode(), int(dialog[2])
        if name == "0":
            self._dialogs += 1
            name = f"D{self._dialogs:04d}"
        reply = SegmentSequence(
            [
                HNHBK3(hbci_version=300, dialog_id=name, message_number=number),
                HNVSK3(
                    SecurityProfile("PIN", "1"),
                    "998",
                    "1",
                    SecurityIdentificationDetails("1", None, "0"),
                    SecurityDateTime("1"),
                    EncryptionAlgorithm("2", "2", "13", None, "5", "1"),
                    KeyName(BankIdentifier("280", BLZ), "0", "S", 0, 0),
                    "0",
                ),
                HNVSD1(),
                HNHBS1(message_number=number),
            ]
        )
        reply.segments[2].data = self.answer(name, message).encode("latin-1")
        kept = reply.find_segments(callback=lambda s: s.header.type not in ("HNVSK", "HNVSD"))
        for i, segment in enumerate(kept):
            segment.header.number = i
        return reply.render_bytes()


class _Handler(http.server.BaseHTTPRequestHandler):
    bank: FakeBank

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        try:
            data = base64.b64encode(self.bank.process(base64.b64decode(body)))
        except ConnectionError:  # Abbruch ohne Antwort
            self.close_connection = True
            self.connection.close()
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass
