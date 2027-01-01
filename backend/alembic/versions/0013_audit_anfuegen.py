"""Audit-Log: anfügen nur in den gebundenen Mandanten

Bisher durfte jede Sitzung Einträge für jeden Mandanten anfügen (`WITH CHECK (true)`). Jetzt
gilt: Ist ein Mandant gebunden (jede normale Anfrage), nur für diesen. Ohne gebundenen
Mandanten (Anmeldung, Fehlversuche, CLI) bleibt es frei, weil der Mandant dort noch nicht
feststeht oder es keinen gibt (unbekannte E-Mail). Schützt vor Programmfehlern, nicht vor
einer übernommenen App (die kann `app.tenant_id` selbst setzen).

Revision ID: 0013_audit_anfuegen
Revises: 0012_audit_lesen
Create Date: 2026-12-04
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0013_audit_anfuegen"
down_revision: str | Sequence[str] | None = "0012_audit_lesen"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _insert_policy(check: str) -> None:
    op.execute("DROP POLICY audit_insert ON audit_log")
    op.execute(f"CREATE POLICY audit_insert ON audit_log FOR INSERT WITH CHECK ({check})")


def upgrade() -> None:
    _insert_policy(
        "tenant_id IS NOT DISTINCT FROM auvo_current_tenant() OR auvo_current_tenant() IS NULL"
    )


def downgrade() -> None:
    _insert_policy("true")
