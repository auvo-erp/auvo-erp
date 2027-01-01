"""Test-Infrastruktur des Kerns: Fixtures und Hilfen kommen aus dem Plugin `auvo_erp.testing`.

Die Namen werden hier erneut bereitgestellt, damit Tests `from conftest import …` nutzen.
"""

import pytest

# Vor dem Import, damit pytest die asserts im Plugin auswertbar umschreibt
pytest.register_assert_rewrite("auvo_erp.testing")

from auvo_erp.testing import (  # noqa: E402, F401
    ADMIN_EMAIL,
    ADMIN_PASSWORD,
    CSRF,
    SECRET_KEY,
    TEST_DB,
    TOTP_SECRET,
    MaskedUrl,
    activate_modules,
    add_tenant,
    add_user,
    assign_role,
    enable_mfa,
    login,
    make_app,
    reset_tenants,
    settings_for,
)

pytest_plugins = ["auvo_erp.testing"]
