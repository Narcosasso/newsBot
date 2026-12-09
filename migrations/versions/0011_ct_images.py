"""foto CardTrader: indirizzo dell'anteprima nel blueprint e foto scaricate (piccola e grande)

Solo aggiunte: una colonna facoltativa in ct_blueprints e una tabella nuova.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-09
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: Union[str, None] = "0010"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("ct_blueprints") as batch:
        batch.add_column(sa.Column("image_url", sa.String(length=300), nullable=True))
    op.create_table(
        "ct_images",
        sa.Column("blueprint_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("status", sa.String(length=8), nullable=False),
        sa.Column("small", sa.LargeBinary(), nullable=True),
        sa.Column("large", sa.LargeBinary(), nullable=True),
        sa.Column("content_type", sa.String(length=32), nullable=True),
        sa.Column("source", sa.String(length=300), nullable=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("blueprint_id"),
    )


def downgrade() -> None:
    op.drop_table("ct_images")
    with op.batch_alter_table("ct_blueprints") as batch:
        batch.drop_column("image_url")
