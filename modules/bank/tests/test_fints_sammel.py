"""Bank 0.95: Sammelüberweisung über FinTS, gegen eine nachgebildete Bank (echtes Protokoll)."""

import json
import xml.etree.ElementTree as ET
from types import SimpleNamespace

import pytest

pytest.importorskip("auvo_erp_eingangsrechnungen")

from auvo_erp.testing import CSRF, add_user, assign_role, login, make_app  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from test_ausgaenge import booked, module_candidates, supplier  # noqa: E402, F401
from test_bank import company, sql  # noqa: E402, F401
from test_fints import bank, setup  # noqa: E402, F401
from test_fints_ueberweisung import BT, EI, reply, schnell  # noqa: E402, F401

from auvo_erp_bank.fints_transfer import Rejected, batch_payees  # noqa: E402

BB = "/api/bank/transfer-batches"
IBANS = ["DE75512108001245126199", "DE12500105170648489890", "DE02120300000000202051"]
NAMES = ["Textil Nord GmbH", "Druckfarben Süd GmbH", "Kartonagen West GmbH"]


@pytest.fixture
def fall(api, bank, company):  # noqa: F811
    """Drei Lieferanten mit je einer gebuchten Rechnung und ein vorbereiteter Sammelauftrag."""
    bank.init_sca, bank.polls = False, 0
    invoices = []
    for n, (name, iban) in enumerate(zip(NAMES, IBANS, strict=True)):
        p = supplier(api, company_name=name, bank_accounts=[{"iban": iban}])
        invoices.append(booked(api, p, supplier_number=f"S-{n}"))
    account = setup(api)
    return SimpleNamespace(account=account, invoices=invoices, batch=prepare(api, invoices))


def prepare(api, invoices, code=201) -> dict:
    body = {"transfers": [{"items": [{"invoice_id": i["id"]}]} for i in invoices]}
    r = api.post(f"{EI}/batches", json=body)
    assert r.status_code == code, r.text
    return r.json()


def ids(fall) -> list[str]:
    return [t["id"] for t in fall.batch["transfers"]]


def send(api, fall, code=200, transfer_ids=None) -> dict:
    body = {
        "pin": "98765",
        "account_id": fall.account["id"],
        "transfer_ids": transfer_ids or ids(fall),
    }
    r = api.post(f"{BB}/{fall.batch['id']}/start", json=body)
    assert r.status_code == code, r.text
    return r.json()


def view(api, fall) -> dict:
    r = api.get(f"{BB}/{fall.batch['id']}")
    assert r.status_code == 200, r.text
    return r.json()


def states(api, fall) -> list:
    return [
        t["order_state"] for t in api.get(f"{EI}/batches/{fall.batch['id']}").json()["transfers"]
    ]


def results(step) -> list[str]:
    return [o["payee"]["result"] for o in step["orders"]]


@pytest.mark.parametrize("style", ["async", "inline"])
def test_eine_freigabe_fuer_alle(api, bank, db_url, fall, style):  # noqa: F811
    bank.vop_style, bank.vop_polls, bank.polls = style, 2, 1
    state = view(api, fall)
    assert state["ready"] and [i["problem"] for i in state["items"]] == [None] * 3
    assert [i["recipient"] for i in state["items"]] == NAMES

    step = send(api, fall)
    assert step["ask"] == "approve" and results(step) == ["match"] * 3
    assert bank.executed == [] and states(api, fall) == ["pending"] * 3
    step = reply(api, step)
    assert step["waiting"] is True
    done = reply(api, step)
    assert [o["status"] for o in done["orders"]] == ["accepted"] * 3
    assert states(api, fall) == ["accepted"] * 3

    [xml] = bank.executed
    ns = {"p": "urn:iso:std:iso:20022:tech:xsd:pain.001.001.09"}
    pmt = ET.fromstring(xml).find("p:CstmrCdtTrfInitn/p:PmtInf", ns)
    assert pmt.findtext("p:ReqdExctnDt/p:Dt", namespaces=ns) == "1999-01-01"
    assert pmt.findtext("p:BtchBookg", namespaces=ns) == "false"  # einzeln im Kontoauszug
    assert pmt.findtext("p:NbOfTxs", namespaces=ns) == "3"
    assert pmt.findtext("p:CtrlSum", namespaces=ns) == fall.batch["amount"]
    txs = pmt.findall("p:CdtTrfTxInf", ns)
    assert [t.findtext("p:CdtrAcct/p:Id/p:IBAN", namespaces=ns) for t in txs] == IBANS
    total = fall.batch["amount"].replace(".", ",").rstrip("0").rstrip(",")
    assert bank.seen("HKCCS") == 0 and any(
        f"+{total}:EUR++urn".encode() in m for m in bank.messages
    )

    assert "schon gesendet" in send(api, fall, 409)["detail"]
    assert api.delete(f"{EI}/batches/{fall.batch['id']}").status_code == 409
    rows = sql(db_url, "SELECT batch_id::text, count(*) FROM bank_transfers GROUP BY batch_id")
    assert [tuple(r) for r in rows] == [(fall.batch["id"], 3)]
    log = json.dumps(api.get("/api/audit?limit=100").json(), ensure_ascii=False)
    assert log.count("Sammelauftrag, Überweisung über FinTS") >= 3 and "98765" not in log


@pytest.mark.parametrize("style", ["async", "inline"])
def test_abweichungen_einmal_bestaetigen(api, bank, fall, style):  # noqa: F811
    bank.vop_style = style
    bank.batch_results = {IBANS[1]: "RVMC", IBANS[2]: "RVNA"}
    step = send(api, fall)
    assert step["ask"] == "payee" and step["text"] == "Bitte Empfaenger pruefen"
    assert results(step) == ["match", "close", "unknown"]
    assert step["orders"][1]["payee"]["name"] == bank.vop_name
    assert bank.executed == [] and states(api, fall) == [None] * 3
    step = reply(api, step, "ok")
    assert step["ask"] == "approve"
    assert [o["status"] for o in reply(api, step)["orders"]] == ["accepted"] * 3
    assert len(bank.executed) == 1


@pytest.mark.parametrize("style", ["async", "inline"])
def test_falscher_name_sperrt_alle(api, bank, fall, style):  # noqa: F811
    bank.vop_style, bank.batch_results = style, {IBANS[1]: "RVNM"}
    step = send(api, fall)
    assert step["ask"] is None and {o["status"] for o in step["orders"]} == {"rejected"}
    assert NAMES[1] in step["order"]["message"] and NAMES[0] not in step["order"]["message"]
    assert results(step) == ["match", "none", "match"]
    assert bank.executed == [] and bank.seen("HKVPA") == 0 and states(api, fall) == [None] * 3

    # ohne diesen Lieferanten neu senden
    rest = [ids(fall)[0], ids(fall)[2]]
    step = send(api, fall, transfer_ids=rest)
    assert step["ask"] == "approve" and len(step["orders"]) == 2
    reply(api, step)
    assert (
        bank.executed[0].count(b"<CdtTrfTxInf>") == 2 and IBANS[1].encode() not in bank.executed[0]
    )
    assert states(api, fall) == ["accepted", None, "accepted"]


@pytest.mark.parametrize(
    ("report", "ask"), [("ohne Anzahl", "payee"), ("kaputt", None), ("V", "approve")]
)
def test_bericht_ohne_klares_ergebnis(api, bank, fall, report, ask):  # noqa: F811
    """Wer im Bericht fehlt, ist nur mit passender Anzahl ein Treffer."""
    bank.batch_report = report
    step = send(api, fall)
    assert step["ask"] == ask
    if report == "ohne Anzahl":
        assert results(step) == ["unknown"] * 3
    if report == "kaputt":
        assert "ließ sich nicht lesen" in step["order"]["message"]
        assert step["order"]["status"] == "rejected"


def _report(items: str = "", counts: dict | None = None, status: str = "") -> SimpleNamespace:
    numbers = "".join(
        f"<NbOfTxsPerSts><DtldNbOfTxs>{n}</DtldNbOfTxs><DtldSts>{c}</DtldSts></NbOfTxsPerSts>"
        for c, n in (counts or {}).items()
    )
    group = f"<GrpSts>{status}</GrpSts>" if status else ""
    xml = f"<D><OrgnlGrpInfAndSts>{group}{numbers}</OrgnlGrpInfAndSts>{items}</D>"
    return SimpleNamespace(payment_status_report=xml.encode())


def _tx(ref: str, code: str) -> str:
    return (
        f"<TxInfAndSts><OrgnlEndToEndId>{ref}</OrgnlEndToEndId><TxSts>{code}</TxSts></TxInfAndSts>"
    )


def test_bericht_auswerten():
    who = {"a": "A", "b": "B"}

    def run(*reports, confirmed=False):
        return [p.result for p in batch_payees(list(reports), who, confirmed).values()]

    # schrittweise: erst offen, dann nur noch die Abweichung; der Treffer steht nur in der Anzahl
    first = _report(_tx("a", "PNDG") + _tx("b", "PNDG"), {"PNDG": 2})
    assert run(first, _report(_tx("b", "RVNA"), {"RCVC": 1, "RVNA": 1})) == ["match", "unknown"]
    assert run(first, _report(counts={"RCVC": 2})) == ["match", "match"]
    assert run(first) == ["unknown", "unknown"]
    # Anzahl passt nicht
    assert run(_report(counts={"RCVC": 1})) == ["unknown", "unknown"]
    assert run(_report(_tx("fremd", "RVMC"), {"RCVC": 1, "RVMC": 1})) == ["unknown", "unknown"]
    with pytest.raises(Rejected, match="nennt aber nicht"):
        run(_report(counts={"RCVC": 1, "RVNM": 1}))
    # nur ein Ergebnis für den ganzen Auftrag, oder keines
    assert run(_report(status="RCVC")) == ["match", "match"]
    with pytest.raises(Rejected):
        run(_report(status="RVNM"))
    assert run() == ["unknown", "unknown"] and run(confirmed=True) == ["match", "match"]
    # großer Bericht in Stücken
    whole = _report(_tx("a", "RVMC"), {"RCVC": 1, "RVMC": 1}).payment_status_report
    parts = [SimpleNamespace(payment_status_report=x) for x in (whole[:60], whole[60:])]
    assert run(*parts) == ["close", "match"]


@pytest.mark.parametrize("drop", ["confirm", "release"])
def test_abbruch_ist_fuer_alle_unklar(api, bank, fall, drop):  # noqa: F811
    bank.drop = drop
    step = send(api, fall)
    if drop == "release":
        step = reply(api, step)
    assert {o["status"] for o in step["orders"]} == {"unclear"}
    assert states(api, fall) == ["pending"] * 3
    bank.drop = None
    sent = bank.seen("HKCCM")
    assert "schon gesendet" in send(api, fall, 409)["detail"]
    r = api.post(
        f"{BT}/{ids(fall)[0]}/start", json={"pin": "98765", "account_id": fall.account["id"]}
    )
    assert r.status_code == 409 and bank.seen("HKCCM") == sent

    # eine einzeln klären, den Rest zusammen
    r = api.post(f"{BT}/{ids(fall)[0]}/resolve", json={"executed": True})
    assert r.json()["status"] == "accepted"
    path = f"{BB}/{fall.batch['id']}/resolve"
    r = api.post(path, json={"executed": False})
    assert [i["order"]["status"] for i in r.json()["items"]] == ["accepted", "rejected", "rejected"]
    assert states(api, fall) == ["accepted", None, None]
    assert api.post(path, json={"executed": False}).status_code == 409
    # nur die nicht ausgeführten noch einmal
    assert send(api, fall, transfer_ids=ids(fall)[1:])["ask"] == "approve"


@pytest.mark.parametrize(
    ("change", "status", "text"),
    [
        (
            {"batch_done": "3220::Auftrag ausgeführt, fehlerhafte Einzelpositionen"},
            "unclear",
            "teil",
        ),
        ({"batch_note": "3210::fehlerhafte Einzelpositionen"}, "unclear", "teilweise"),
        ({"release": "9220::Einzelauftrag Nr. 2 nicht ausgeführt"}, "unclear", "Nr. 2"),
        ({"release": "9210::Disposition fehlerhaft"}, "rejected", "Disposition"),
        ({"batch": False}, "rejected", "bietet Sammelüberweisungen"),
        ({"batch_vop": False}, "rejected", "keine Empfängerprüfung"),
        ({"vop": None}, "rejected", "keine Empfängerprüfung"),
        ({"batch_max": 2}, "rejected", "höchstens 2"),
    ],
)
def test_antworten_der_bank(api, bank, fall, change, status, text):  # noqa: F811
    for key, value in change.items():
        setattr(bank, key, value)
    step = send(api, fall)
    late = bool({"release", "batch_done", "batch_note"} & set(change))
    if late:
        step = reply(api, step)
    assert {o["status"] for o in step["orders"]} == {status}, step
    assert text in step["order"]["message"]
    if not late:
        assert bank.seen("HKCCM") == 0


def test_abbrechen_und_doppelt(api, bank, fall):  # noqa: F811
    step = send(api, fall)
    # solange der Auftrag läuft, geht keine der Überweisungen ein zweites Mal hinaus
    assert "gerade gesendet" in send(api, fall, 409)["detail"]
    r = api.delete(f"{BT}/sessions/{step['session']}")
    assert r.json()["status"] == "unclear" and states(api, fall) == ["pending"] * 3


def test_hindernisse(api, bank, fall):  # noqa: F811
    path = "/api/modules/bank/settings"
    for values, text in (
        ({"fints_batch_limit": "20"}, "Höchstbetrag je Sammelauftrag"),
        ({"fints_batch_limit": "0"}, "Sammelaufträge über FinTS sind abgeschaltet"),
        ({"fints_transfer_limit": "5"}, f"{NAMES[0]}: Der Betrag liegt über"),
    ):
        api.put(path, json={"values": {"fints_batch_limit": "3000"} | values})
        assert text in send(api, fall, 422)["detail"]
    api.put(path, json={"values": {"fints_transfer_limit": "1000", "fints_batch_limit": "3000"}})
    send(api, fall, 422, transfer_ids=ids(fall)[:1])
    assert (
        "geändert"
        in send(api, fall, 409, transfer_ids=[ids(fall)[0], fall.account["id"]])["detail"]
    )
    # eine Rechnung ist inzwischen bezahlt: keine geht hinaus
    r = api.post(
        f"/api/eingangsrechnungen/invoices/{fall.invoices[1]['id']}/payments",
        json={"amount": "1.00", "paid_on": "2026-12-01", "method": "transfer"},
    )
    assert r.status_code in (200, 201), r.text
    detail = send(api, fall, 409)["detail"]
    assert detail.startswith(NAMES[1]) and "hat sich geändert" in detail
    assert [bool(i["problem"]) for i in view(api, fall)["items"]] == [False, True, False]
    assert bank.messages == []


def test_vorbereiten_und_entfernen(api, bank, fall):  # noqa: F811
    assert len(prepare(api, fall.invoices[:1] * 2, 409)["detail"]) > 0  # derselbe Beleg
    prepare(api, fall.invoices[:1], 422)
    assert all(t["batch_id"] == fall.batch["id"] for t in api.get(EI).json())
    assert api.delete(f"{EI}/batches/{fall.batch['id']}").status_code == 204
    assert api.get(EI).json() == []
    assert api.get(f"{BB}/{fall.batch['id']}").status_code == 404


def test_rechte(api, bank, fall, db_url, tenant_id, module_candidates):  # noqa: F811
    user = add_user(db_url, tenant_id, "lesen@example.com")
    assign_role(db_url, tenant_id, user, "readonly")
    with TestClient(make_app(db_url, module_candidates), headers=CSRF) as reader:
        login(reader, "lesen@example.com")
        base = f"{BB}/{fall.batch['id']}"
        assert reader.get(base).status_code == 403
        body = {"pin": "98765", "account_id": fall.account["id"], "transfer_ids": ids(fall)}
        assert reader.post(f"{base}/start", json=body).status_code == 403
        assert reader.post(f"{base}/resolve", json={"executed": True}).status_code == 403
        assert reader.delete(f"{EI}/batches/{fall.batch['id']}").status_code == 403
