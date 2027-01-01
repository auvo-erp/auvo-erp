"""Posteingang: Blindkopie, Mails an Belegen, Message-IDs und Verweise berichtigen

Bis 0.75 wurde die Message-ID aus JMAP als Listentext ("['id']") und `References` aus IMAP
zerstückelt gespeichert. Beides wird hier berichtigt.

Revision ID: p003_schriftverkehr
Revises: p002_signatur
Create Date: 2026-12-27
"""

import re
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from auvo_erp.migration_utils import enable_rls, tenant_column

revision: str = "p003_schriftverkehr"
down_revision: str | Sequence[str] | None = "p002_signatur"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# "['id']" -> "id"
CLEAN_ID = r"regexp_replace({0}, '^\[''(.*)''\]$', '\1')"


def broken_references(value: str) -> str | None:
    """Aus "[ ' < a @ b > ' ]" (jedes Zeichen mit Leerzeichen dahinter) wieder die IDs."""
    return " ".join(dict.fromkeys(re.findall(r"<([^<>\s]+)>", value[::2]))) or None


def _repair(conn) -> None:
    clean = CLEAN_ID.format("m.dedupe_key")
    # Schlüssel nur berichtigen, wenn es dieselbe Mail nicht schon richtig gibt
    conn.execute(
        sa.text(
            f"UPDATE posteingang_messages m SET dedupe_key = {clean}"
            " WHERE m.dedupe_key LIKE '[''%'']' AND NOT EXISTS (SELECT 1 FROM"
            " posteingang_messages o WHERE o.account_id = m.account_id"
            f" AND o.dedupe_key = {clean})"
        )
    )
    conn.execute(
        sa.text(
            f"UPDATE posteingang_messages SET message_id_header = "
            f"{CLEAN_ID.format('message_id_header')} WHERE message_id_header LIKE '[''%'']'"
        )
    )
    rows = conn.execute(
        sa.text(
            "SELECT id, references_header FROM posteingang_messages"
            " WHERE references_header LIKE '[ %'"
        )
    ).all()
    for id_, value in rows:
        conn.execute(
            sa.text("UPDATE posteingang_messages SET references_header = :r WHERE id = :i"),
            {"r": broken_references(value), "i": id_},
        )


def upgrade() -> None:
    op.add_column(
        "posteingang_messages",
        sa.Column(
            "bcc_addrs",
            sa.ARRAY(sa.String(254)),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_posteingang_messages_message_id",
        "posteingang_messages",
        ["account_id", "message_id_header"],
    )
    op.create_index(
        "ix_posteingang_messages_in_reply_to", "posteingang_messages", ["account_id", "in_reply_to"]
    )
    op.create_table(
        "posteingang_links",
        sa.Column("id", sa.Uuid(), primary_key=True),
        tenant_column(),
        sa.Column(
            "message_id",
            sa.Uuid(),
            sa.ForeignKey("posteingang_messages.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(60), nullable=False),
        sa.Column("doc_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("message_id", "kind", "doc_id", name="uq_posteingang_links"),
    )
    enable_rls("posteingang_links")
    op.create_index(
        "ix_posteingang_links_doc", "posteingang_links", ["tenant_id", "kind", "doc_id"]
    )
    conn = op.get_bind()
    # Daten je Mandant ändern (RLS mit FORCE gilt auch für die Eigentümerin)
    for tenant_id in conn.execute(sa.text("SELECT id FROM tenants")).scalars().all():
        conn.execute(sa.text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)})
        _repair(conn)
    conn.execute(sa.text("SELECT set_config('app.tenant_id', '', true)"))


def downgrade() -> None:
    op.drop_table("posteingang_links")
    op.drop_index("ix_posteingang_messages_in_reply_to", "posteingang_messages")
    op.drop_index("ix_posteingang_messages_message_id", "posteingang_messages")
    op.drop_column("posteingang_messages", "bcc_addrs")
