"""Datenschutz: Anfragen, Löschliste, Sperre von Kunden, Schwärzen im Protokoll (seit 0.70)

`auvo_audit_redact` ist der einzige Weg, Werte aus dem Audit-Log zu entfernen: nur im eigenen
Mandanten und nur in der Transaktion, in der auch der Eintrag in der Löschliste entsteht. Wer,
wann und welche Aktion bleiben stehen.

Revision ID: 0031_datenschutz
Revises: 0030_dateizweck_posteingang
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "0031_datenschutz"
down_revision: str | Sequence[str] | None = "0030_dateizweck_posteingang"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PURGE = "current_setting('auvo.audit_purge', true) = 'on'"
REDACT = "current_setting('auvo.audit_redact', true) = 'on'"


def _trigger_function(extra: str = "") -> str:
    return f"""
        CREATE OR REPLACE FUNCTION auvo_audit_append_only() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' AND {PURGE} THEN
                RETURN OLD;
            END IF;
            {extra}
            RAISE EXCEPTION 'Audit-Log ist unveränderbar (%)', TG_OP;
        END
        $$
        """


def upgrade() -> None:
    op.add_column("parties", sa.Column("locked_at", sa.DateTime(timezone=True)))
    op.add_column("parties", sa.Column("locked_until", sa.Date()))

    op.create_table(
        "privacy_requests",
        tenant_column(),
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("party_id", sa.Uuid(), sa.ForeignKey("parties.id", ondelete="SET NULL")),
        sa.Column("requester", sa.String(200)),
        sa.Column("received_on", sa.Date(), nullable=False),
        sa.Column("due_on", sa.Date(), nullable=False),
        sa.Column("note", sa.Text()),
        sa.Column("done_on", sa.Date()),
        sa.Column("result", sa.String(200)),
        sa.Column("created_by", sa.Uuid()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "kind IN ('access', 'erasure', 'rectification', 'objection', 'other')",
            name="ck_privacy_requests_kind",
        ),
        sa.CheckConstraint("due_on >= received_on", name="ck_privacy_requests_due"),
    )
    op.create_index("ix_privacy_requests_party_id", "privacy_requests", ["party_id"])
    enable_rls("privacy_requests")

    op.create_table(
        "privacy_erasures",
        tenant_column(),
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("party_id", sa.Uuid(), nullable=False),
        sa.Column("contact_id", sa.Uuid()),
        sa.Column("party_number", sa.String(32), nullable=False),
        sa.Column("dolibarr_id", sa.Integer()),
        sa.Column("counts", JSONB(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("places", JSONB(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("created_by", sa.Uuid()),
        # now() = Beginn der Transaktion; daran erkennt auvo_audit_redact die laufende Löschung
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "kind IN ('deleted', 'locked', 'contact')", name="ck_privacy_erasures_kind"
        ),
        sa.CheckConstraint(
            "(kind = 'contact') = (contact_id IS NOT NULL)", name="ck_privacy_erasures_contact"
        ),
    )
    op.create_index("ix_privacy_erasures_party_id", "privacy_erasures", ["party_id"])
    enable_rls("privacy_erasures")
    op.execute(
        """
        CREATE FUNCTION auvo_privacy_erasures_guard() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'UPDATE'
               AND (to_jsonb(NEW) - 'places') IS NOT DISTINCT FROM (to_jsonb(OLD) - 'places') THEN
                RETURN NEW;
            END IF;
            RAISE EXCEPTION 'Die Löschliste ist unveränderbar (%)', TG_OP;
        END
        $$
        """
    )
    op.execute(
        "CREATE TRIGGER privacy_erasures_guard BEFORE UPDATE OR DELETE ON privacy_erasures "
        "FOR EACH ROW EXECUTE FUNCTION auvo_privacy_erasures_guard()"
    )

    op.create_table(
        "privacy_settings",
        sa.Column(
            "tenant_id",
            sa.Uuid(),
            sa.ForeignKey("tenants.id"),
            server_default=sa.text("auvo_current_tenant()"),
            primary_key=True,
        ),
        sa.Column("recipients", sa.Text(), nullable=False),
        sa.Column("authority", sa.Text(), nullable=False),
        sa.Column("places", JSONB(), nullable=False),
    )
    enable_rls("privacy_settings")

    # ---------- Schwärzen im Audit-Log ----------
    op.execute(
        _trigger_function(
            f"""IF TG_OP = 'UPDATE' AND {REDACT}
               AND (to_jsonb(NEW) - ARRAY['summary', 'changes'])
                   IS NOT DISTINCT FROM (to_jsonb(OLD) - ARRAY['summary', 'changes']) THEN
                RETURN NEW;
            END IF;"""
        )
    )
    op.execute(
        f"CREATE POLICY audit_redact ON audit_log FOR UPDATE "
        f"USING (tenant_id = auvo_current_tenant() AND {REDACT}) "
        f"WITH CHECK (tenant_id = auvo_current_tenant() AND {REDACT})"
    )
    op.execute(
        """
        CREATE FUNCTION auvo_audit_redact(p_erasure uuid, p_ids uuid[], p_fields text[])
        RETURNS integer
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
        DECLARE
            n integer;
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM privacy_erasures
                 WHERE id = p_erasure AND created_at = now()
                   AND tenant_id = auvo_current_tenant()
            ) THEN
                RAISE EXCEPTION 'Schwärzen nur zusammen mit einem Eintrag in der Löschliste';
            END IF;
            PERFORM set_config('auvo.audit_redact', 'on', true);
            IF p_fields IS NULL THEN
                UPDATE audit_log
                   SET summary = 'Personenbezogene Daten entfernt (Datenschutz)', changes = NULL
                 WHERE id = ANY(p_ids) AND tenant_id = auvo_current_tenant();
            ELSE
                UPDATE audit_log a
                   SET changes = (
                       SELECT jsonb_object_agg(e.key, e.value)
                         FROM jsonb_each(a.changes) e
                        WHERE split_part(e.key, '.', 1) <> ALL(p_fields)
                   )
                 WHERE id = ANY(p_ids) AND tenant_id = auvo_current_tenant()
                   AND jsonb_typeof(a.changes) = 'object';
            END IF;
            GET DIAGNOSTICS n = ROW_COUNT;
            PERFORM set_config('auvo.audit_redact', '', true);
            RETURN n;
        END
        $$
        """
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION auvo_audit_redact(uuid, uuid[], text[])")
    op.execute("DROP POLICY audit_redact ON audit_log")
    op.execute(_trigger_function())
    op.drop_table("privacy_settings")
    op.drop_table("privacy_erasures")
    op.execute("DROP FUNCTION auvo_privacy_erasures_guard()")
    op.drop_table("privacy_requests")
    op.drop_column("parties", "locked_until")
    op.drop_column("parties", "locked_at")
