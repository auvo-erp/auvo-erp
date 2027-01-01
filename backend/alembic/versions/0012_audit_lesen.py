"""Audit-Log: Lesen über alle Mandanten nur beim Aufräumen als Eigentümerin

Bisher machte `auvo.audit_purge = on` die Einträge aller Mandanten sichtbar, für jede Rolle.
Die Einstellung kann jede Sitzung setzen, also auch die Laufzeit-Rolle `auvo_app`. Seit
0011 räumt nur noch die Eigentümerin auf; die Ausnahme gilt daher nicht mehr für `auvo_app`.

Revision ID: 0012_audit_lesen
Revises: 0011_datenbankrollen
Create Date: 2026-12-04
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0012_audit_lesen"
down_revision: str | Sequence[str] | None = "0011_datenbankrollen"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PURGE = "current_setting('auvo.audit_purge', true) = 'on'"


def _select_policy(using: str) -> None:
    op.execute("DROP POLICY tenant_isolation ON audit_log")
    op.execute(f"CREATE POLICY tenant_isolation ON audit_log FOR SELECT USING ({using})")


def upgrade() -> None:
    _select_policy(f"tenant_id = auvo_current_tenant() OR ({PURGE} AND current_user <> 'auvo_app')")


def downgrade() -> None:
    _select_policy(f"tenant_id = auvo_current_tenant() OR {PURGE}")
