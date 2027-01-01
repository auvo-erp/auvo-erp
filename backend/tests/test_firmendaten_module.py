"""Kern 0.27: Firmendaten für Module (`core_api.company`) mit den Angaben für die E-Rechnung."""

from test_belege import COMPANY
from test_import_schnittstelle import run

from auvo_erp import core_api


def test_firmendaten_fuer_module(api, db_url, tenant_id):
    assert run(db_url, tenant_id, core_api.company) is None
    extra = {
        "phone": "+49 6772 1234",
        "website": "https://example.com",
        "register_court": "Amtsgericht Musterstadt",
        "register_number": "HRB 1234",
    }
    r = api.put("/api/company", json=COMPANY | extra | {"small_business": False})
    assert r.status_code == 200, r.text

    info = run(db_url, tenant_id, core_api.company)
    assert info.name == "Muster Werbetechnik" and info.vat_id == "DE123456789"
    assert info.iban == "DE02120300000000202051" and not info.small_business
    assert info.phone == "+49 6772 1234" and info.website == "https://example.com"
    assert info.managers == "Max Muster" and info.bank_name == "Musterbank"
    assert (info.register_court, info.register_number) == ("Amtsgericht Musterstadt", "HRB 1234")
