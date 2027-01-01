"""Artikel: Produktionseigenschaften (Rohmaterial/Endprodukt und die vier Schalter)

Bestehende Produkt-Artikel bleiben bestellbar, verkaufbar und verarbeitbar; Leistungen sind nicht
bestellbar und nicht verarbeitbar (weiter verkaufbar). Einstufung Rohmaterial/Endprodukt und
produzierbar starten aus (wird je Artikel gesetzt).

Revision ID: a005_produktion_eigenschaften
Revises: a004_gruppen_je_art
Create Date: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a005_produktion_eigenschaften"
down_revision: str | Sequence[str] | None = "a004_gruppen_je_art"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COLUMNS = (
    "is_raw_material",
    "is_finished_product",
    "can_order",
    "can_produce",
    "can_sell",
    "can_process",
)


def upgrade() -> None:
    defaults = {
        "is_raw_material": "false",
        "is_finished_product": "false",
        "can_order": "true",
        "can_produce": "false",
        "can_sell": "true",
        "can_process": "true",
    }
    for name, default in defaults.items():
        op.add_column(
            "artikel_items",
            sa.Column(name, sa.Boolean(), server_default=sa.text(default), nullable=False),
        )
    op.execute(
        "UPDATE artikel_items SET can_order = false, can_process = false WHERE kind = 'service'"
    )


def downgrade() -> None:
    for name in reversed(COLUMNS):
        op.drop_column("artikel_items", name)
