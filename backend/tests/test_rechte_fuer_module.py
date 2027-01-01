"""core_api.has_permission: Rechteprüfung innerhalb einer Route (Kern 0.23)."""

import uuid

from auvo_erp import core_api
from auvo_erp.auth.deps import AuthContext


def _auth(*permissions: str) -> AuthContext:
    return AuthContext(
        user_id=uuid.uuid4(),
        email="a@example.com",
        display_name="A",
        tenant_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        mfa_state="ok",
        permissions=frozenset(permissions),
    )


def test_has_permission_mit_mustern():
    assert core_api.has_permission(_auth("*"), "parties.write")
    assert core_api.has_permission(_auth("parties.*"), "parties.write")
    assert core_api.has_permission(_auth("parties.write"), "parties.write")
    assert not core_api.has_permission(_auth("*.read"), "parties.write")
    assert core_api.has_permission(_auth("*.read"), "parties.read")
    assert not core_api.has_permission(_auth("bank.import"), "parties.write")
    assert not core_api.has_permission(_auth(), "parties.read")
