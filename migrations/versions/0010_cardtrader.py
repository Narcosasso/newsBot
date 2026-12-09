"""prezzi CardTrader: espansioni, mappa blueprint -> prodotto Cardmarket, letture dei prezzi

Solo tabelle nuove: nessuna tabella esistente cambia.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-09
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: Union[str, None] = "0009"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "ct_expansions",
        sa.Column("id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("blueprints", sa.Integer(), nullable=False),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "ct_blueprints",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("blueprint_id", sa.Integer(), nullable=False),
        sa.Column("expansion_id", sa.Integer(), nullable=False),
        sa.Column("id_product", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("number", sa.String(length=32), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("blueprint_id", "id_product", name="uq_ct_blueprint_product"),
    )
    for col in ("blueprint_id", "expansion_id", "id_product"):
        op.create_index(f"ix_ct_blueprints_{col}", "ct_blueprints", [col])
    op.create_table(
        "ct_prices",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("blueprint_id", sa.Integer(), nullable=False),
        sa.Column("lang", sa.String(length=8), nullable=False),
        sa.Column("condition", sa.String(length=4), nullable=False),
        sa.Column("reverse", sa.Boolean(), nullable=False),
        sa.Column("zero", sa.Boolean(), nullable=False),
        sa.Column("period", sa.String(length=4), nullable=False),
        sa.Column("taken_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("low", sa.Float(), nullable=False),
        sa.Column("median", sa.Float(), nullable=False),
        sa.Column("offers", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("blueprint_id", "lang", "condition", "reverse", "zero", "taken_at",
                            name="uq_ct_price_reading"),
    )
    op.create_index("ix_ct_prices_blueprint_id", "ct_prices", ["blueprint_id"])
    op.create_index("ix_ct_prices_taken_at", "ct_prices", ["taken_at"])


def downgrade() -> None:
    op.drop_index("ix_ct_prices_taken_at", table_name="ct_prices")
    op.drop_index("ix_ct_prices_blueprint_id", table_name="ct_prices")
    op.drop_table("ct_prices")
    for col in ("id_product", "expansion_id", "blueprint_id"):
        op.drop_index(f"ix_ct_blueprints_{col}", table_name="ct_blueprints")
    op.drop_table("ct_blueprints")
    op.drop_table("ct_expansions")
