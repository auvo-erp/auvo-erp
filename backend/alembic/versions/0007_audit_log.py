"""Audit-Log: nur anfügbare Tabelle mit Row-Level Security

Lesen nur im eigenen Mandanten. Einfügen immer erlaubt (auch Ereignisse ohne Mandant).
UPDATE hat keine Policy (keine Zeile änderbar), DELETE nur beim Aufräumen nach den
Aufbewahrungsfristen (Einstellung auvo.audit_purge = on in derselben Transaktion).
Ein Trigger ist die zweite Schicht, falls RLS einmal abgeschaltet wird.

Revision ID: 0007_audit_log
Revises: 0006_zwei_faktor
Create Date: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0007_audit_log"
down_revision: str | Sequence[str] | None = "0006_zwei_faktor"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PURGE = "current_setting('auvo.audit_purge', true) = 'on'"


def upgrade() -> None:
    op.create_table(
        "audit_log",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id")),
        sa.Column(
            "occurred_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("category", sa.String(20), nullable=False),
        sa.Column("action", sa.String(60), nullable=False),
        sa.Column("actor_id", sa.Uuid()),
        sa.Column("actor_label", sa.String(254)),
        sa.Column("entity_type", sa.String(50)),
        sa.Column("entity_id", sa.String(64)),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("changes", JSONB()),
        sa.Column("ip", sa.String(45)),
        sa.CheckConstraint("category IN ('login', 'access', 'data')", name="ck_audit_log_category"),
    )
    op.create_index("ix_audit_log_tenant_occurred", "audit_log", ["tenant_id", "occurred_at"])
    op.create_index("ix_audit_log_entity", "audit_log", ["entity_type", "entity_id"])

    op.execute("ALTER TABLE audit_log ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE audit_log FORCE ROW LEVEL SECURITY")
    # Beim Aufräumen alle Mandanten sichtbar (DELETE mit WHERE prüft auch die SELECT-Policy)
    op.execute(
        "CREATE POLICY tenant_isolation ON audit_log FOR SELECT "
        f"USING (tenant_id = auvo_current_tenant() OR {PURGE})"
    )
    op.execute("CREATE POLICY audit_insert ON audit_log FOR INSERT WITH CHECK (true)")
    op.execute(f"CREATE POLICY audit_purge ON audit_log FOR DELETE USING ({PURGE})")

    op.execute(
        f"""
        CREATE FUNCTION auvo_audit_append_only() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' AND {PURGE} THEN
                RETURN OLD;
            END IF;
            RAISE EXCEPTION 'Audit-Log ist unveränderbar (%)', TG_OP;
        END
        $$
        """
    )
    op.execute(
        "CREATE TRIGGER audit_log_append_only BEFORE UPDATE OR DELETE ON audit_log "
        "FOR EACH ROW EXECUTE FUNCTION auvo_audit_append_only()"
    )


def downgrade() -> None:
    op.drop_table("audit_log")
    op.execute("DROP FUNCTION auvo_audit_append_only()")
