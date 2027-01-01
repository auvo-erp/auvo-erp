"""Rollen und Rechte: Rollen, Rechte je Rolle, Gruppen, Zuweisungen

Jeder bestehende Mandant bekommt die Systemrollen. Bisher durfte jeder angemeldete Benutzer
alles; damit niemand ausgesperrt wird, werden alle vorhandenen Benutzer Administratoren
ihrer Mandanten. Danach in der Oberfläche passende Rollen vergeben.

Revision ID: 0005_rollen
Revises: 0004_anmeldung
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_rollen"
down_revision: str | Sequence[str] | None = "0004_anmeldung"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ["roles", "role_permissions", "groups", "group_members", "role_assignments"]

# Stand der Systemrollen zum Zeitpunkt dieser Migration (bewusst kopiert, nicht importiert)
SYSTEM_ROLES = [
    (
        "admin",
        "Administrator",
        "Alle Rechte, auch künftiger Module. Zwei-Faktor-Anmeldung ist Pflicht.",
        ["*"],
    ),
    (
        "office",
        "Büro/Vertrieb",
        "Kunden und Lieferanten. Rechte für Angebote, Aufträge und Rechnungen hier ergänzen, "
        "sobald die Module aktiv sind.",
        ["parties.*"],
    ),
    (
        "production",
        "Produktion",
        "Kunden ansehen; später Aufträge lesen und Zeiten erfassen.",
        ["parties.read"],
    ),
    (
        "accounting",
        "Buchhaltung/Steuerberater",
        "Alles lesen; Exporte folgen mit den Buchhaltungsmodulen.",
        ["*.read"],
    ),
    ("readonly", "Nur lesen", "Alle Leserechte, auch künftiger Module.", ["*.read"]),
]


def _tenant_col() -> sa.Column:
    return sa.Column(
        "tenant_id",
        sa.Uuid(),
        sa.ForeignKey("tenants.id"),
        server_default=sa.text("auvo_current_tenant()"),
        nullable=False,
    )


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    ]


def enable_rls(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {table} "
        "USING (tenant_id = auvo_current_tenant()) "
        "WITH CHECK (tenant_id = auvo_current_tenant())"
    )


def upgrade() -> None:
    op.create_table(
        "roles",
        _tenant_col(),
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("key", sa.String(50), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("is_system", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        *_timestamps(),
        sa.UniqueConstraint("tenant_id", "key", name="uq_roles_tenant_key"),
    )
    op.create_table(
        "role_permissions",
        _tenant_col(),
        sa.Column(
            "role_id", sa.Uuid(), sa.ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("permission", sa.String(100), primary_key=True),
    )
    op.create_table(
        "groups",
        _tenant_col(),
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("description", sa.Text()),
        *_timestamps(),
        sa.UniqueConstraint("tenant_id", "name", name="uq_groups_tenant_name"),
    )
    op.create_table(
        "group_members",
        _tenant_col(),
        sa.Column(
            "group_id", sa.Uuid(), sa.ForeignKey("groups.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
        ),
    )
    op.create_index("ix_group_members_user_id", "group_members", ["user_id"])
    op.create_table(
        "role_assignments",
        _tenant_col(),
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "role_id", sa.Uuid(), sa.ForeignKey("roles.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE")),
        sa.Column("group_id", sa.Uuid(), sa.ForeignKey("groups.id", ondelete="CASCADE")),
        sa.CheckConstraint(
            "(user_id IS NULL) <> (group_id IS NULL)", name="ck_role_assignments_target"
        ),
        sa.UniqueConstraint("role_id", "user_id", name="uq_role_assignments_role_user"),
        sa.UniqueConstraint("role_id", "group_id", name="uq_role_assignments_role_group"),
    )
    op.create_index("ix_role_assignments_user_id", "role_assignments", ["user_id"])
    op.create_index("ix_role_assignments_group_id", "role_assignments", ["group_id"])
    for table in TABLES:
        enable_rls(table)

    # Systemrollen je Mandant; bisherige Benutzer werden Administratoren
    conn = op.get_bind()
    for (tenant_id,) in conn.execute(sa.text("SELECT id FROM tenants")).all():
        conn.execute(sa.text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)})
        for key, name, description, permissions in SYSTEM_ROLES:
            role_id = conn.execute(
                sa.text(
                    "INSERT INTO roles (id, key, name, description, is_system) "
                    "VALUES (gen_random_uuid(), :k, :n, :d, true) RETURNING id"
                ),
                {"k": key, "n": name, "d": description},
            ).scalar_one()
            for p in permissions:
                conn.execute(
                    sa.text("INSERT INTO role_permissions (role_id, permission) VALUES (:r, :p)"),
                    {"r": role_id, "p": p},
                )
            if key == "admin":
                conn.execute(
                    sa.text(
                        "INSERT INTO role_assignments (id, role_id, user_id) "
                        "SELECT gen_random_uuid(), :r, user_id FROM memberships "
                        "WHERE tenant_id = :t"
                    ),
                    {"r": role_id, "t": tenant_id},
                )
    conn.execute(sa.text("SELECT set_config('app.tenant_id', '', true)"))


def downgrade() -> None:
    for table in reversed(TABLES):
        op.drop_table(table)
