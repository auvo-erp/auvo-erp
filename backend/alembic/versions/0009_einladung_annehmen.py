"""Mitgliedschaften: Einladung bestehender Konten muss angenommen werden

Revision ID: 0009_einladung_annehmen
Revises: 0008_mail
"""

import sqlalchemy as sa
from alembic import op

revision = "0009_einladung_annehmen"
down_revision = "0008_mail"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Bestehende Mitgliedschaften gelten als angenommen
    op.add_column("memberships", sa.Column("accepted_at", sa.DateTime(timezone=True)))
    op.execute("UPDATE memberships SET accepted_at = created_at")
    op.add_column(
        "memberships", sa.Column("invite_expires_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("memberships", sa.Column("invited_by", sa.UUID(), nullable=True))
    op.create_foreign_key(
        "fk_memberships_invited_by_users",
        "memberships",
        "users",
        ["invited_by"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("fk_memberships_invited_by_users", "memberships", type_="foreignkey")
    op.drop_column("memberships", "invited_by")
    op.drop_column("memberships", "invite_expires_at")
    op.drop_column("memberships", "accepted_at")
