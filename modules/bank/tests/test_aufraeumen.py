"""Bank 0.3: Buchungen nach Ablauf der Aufbewahrungsfrist löschen (Haken des Kerns 0.24)."""

import asyncio

from auvo_erp.db import make_engine, make_sessionmaker
from auvo_erp.modules.purge import PURGES, run_purges
from auvo_erp.testing import settings_for
from camtdata import PRIVAT_IBAN, Tx, camt053
from test_bank import (  # noqa: F401 – company: Firmendaten für jede Prüfung
    TODAY,
    account,
    company,
    get_invoice,
    invoice,
    open_lines,
    party,
    sql,
    upload,
)


def _purge(db_url: str, dry_run: bool = False) -> int:
    async def go():
        engine = make_engine(db_url)
        try:
            results = await run_purges(
                make_sessionmaker(engine), settings_for(db_url), dry_run=dry_run
            )
        finally:
            await engine.dispose()
        assert all(r.error is None for r in results), results
        return sum(r.count for r in results if r.key == "bank.lines")

    return asyncio.run(go())


def test_buchungen_nach_frist_geloescht(api, db_url):
    assert "bank.lines" in PURGES
    p = party(api)
    inv = invoice(api, p)
    account(api)
    upload(
        api,
        camt053(
            [
                Tx("119.00", TODAY, text=f"Rechnung {inv['number']}"),
                Tx("50.00", TODAY, name="Oma Erna", iban=PRIVAT_IBAN, text="Geburtstag"),
                Tx("20.00", TODAY, text="Anzahlung"),
            ]
        ),
    )
    old = next(x for x in open_lines(api) if x["amount"] == "119.00")
    r = api.post(
        f"/api/bank/lines/{old['id']}/invoices",
        json={"allocations": [{"invoice_id": inv["id"], "amount": "119.00"}]},
    )
    assert r.status_code == 200, r.text
    year = TODAY.year
    # Buchungsjahr vor 9 Jahren: Frist (8 Jahre ab Jahresende) abgelaufen
    sql(db_url, f"UPDATE bank_lines SET booking_date = make_date({year - 9}, 12, 31) "
        "WHERE amount = 119.00")  # fmt: skip
    # private (nur Prüfsumme): nach dem Einlesen
    sql(db_url, f"UPDATE bank_lines SET created_at = make_date({year - 9}, 6, 1) "
        "WHERE status = 'private'")  # fmt: skip
    # vor 8 Jahren: noch bis Ende dieses Jahres aufzubewahren
    sql(db_url, f"UPDATE bank_lines SET booking_date = make_date({year - 8}, 12, 31) "
        "WHERE amount = 20.00")  # fmt: skip

    assert _purge(db_url, dry_run=True) == 2
    assert len(sql(db_url, "SELECT id FROM bank_lines")) == 3
    assert _purge(db_url) == 2
    assert [r[0] for r in sql(db_url, "SELECT amount FROM bank_lines")] == [20]
    assert sql(db_url, "SELECT count(*) FROM bank_line_payments")[0][0] == 0
    paid = get_invoice(api, inv)
    assert paid["status"] == "paid" and len(paid["payments"]) == 1  # Zahlung bleibt


def test_frist_mindestens_acht_jahre(api, db_url):
    r = api.put("/api/modules/bank/settings", json={"values": {"retention_years": 5}})
    assert r.status_code == 422, r.text
    r = api.put(
        "/api/modules/bank/settings",
        json={"values": {"date_tolerance_days": 3, "retention_years": 10}},
    )
    assert r.status_code == 200, r.text
    party(api)  # Gegenseite heißt wie der Kunde: geschäftlich
    account(api)
    upload(api, camt053([Tx("20.00", TODAY, text="Anzahlung")]))
    sql(db_url, f"UPDATE bank_lines SET booking_date = make_date({TODAY.year - 9}, 1, 1)")
    assert _purge(db_url) == 0  # 10 Jahre eingestellt
