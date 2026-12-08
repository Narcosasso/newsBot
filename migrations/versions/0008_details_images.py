"""dettagli delle carte possedute (condizione, gradazione, acquisto) e foto personali

Solo aggiunte: le carte già in collezione prendono condizione NM e restano invariate per il resto.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-08
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: Union[str, None] = "0007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("collection_items") as b:
        b.add_column(sa.Column("condition", sa.String(length=4), server_default="NM", nullable=False))
        b.add_column(sa.Column("grading_company", sa.String(length=16), nullable=True))
        b.add_column(sa.Column("grade", sa.String(length=8), nullable=True))
        b.add_column(sa.Column("purchase_price", sa.Float(), nullable=True))
        b.add_column(sa.Column("purchase_date", sa.Date(), nullable=True))
    op.create_table(
        "custom_images",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("catalog_lang", sa.String(length=8), nullable=False),
        sa.Column("card_id", sa.String(length=64), nullable=False),
        sa.Column("url", sa.String(length=500), nullable=True),
        sa.Column("data", sa.LargeBinary(), nullable=True),
        sa.Column("content_type", sa.String(length=32), nullable=True),
        sa.Column("token", sa.String(length=32), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "catalog_lang", "card_id", name="uq_custom_image_card"),
        sa.UniqueConstraint("token"),
    )
    op.create_index("ix_custom_images_user_id", "custom_images", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_custom_images_user_id", table_name="custom_images")
    op.drop_table("custom_images")
    with op.batch_alter_table("collection_items") as b:
        for col in ("purchase_date", "purchase_price", "grade", "grading_company", "condition"):
            b.drop_column(col)
