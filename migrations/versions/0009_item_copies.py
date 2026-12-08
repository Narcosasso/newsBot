"""una riga per copia: condizione e gradazione entrano nel vincolo unico delle carte possedute

Le carte non gradate hanno casa e voto vuoti ("") invece di NULL, così il vincolo vale anche per loro.
Gli scambi ricordano quale copia passa di mano. Nessuna riga cambia: le collezioni si leggono come prima.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-08
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: Union[str, None] = "0008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OLD_KEY = ["collection_id", "catalog_lang", "card_id", "variant", "lang"]
NEW_KEY = OLD_KEY + ["condition", "grading_company", "grade"]


def upgrade() -> None:
    op.execute("UPDATE collection_items SET grading_company = '' WHERE grading_company IS NULL")
    op.execute("UPDATE collection_items SET grade = '' WHERE grade IS NULL")
    with op.batch_alter_table("collection_items") as b:
        b.alter_column("grading_company", existing_type=sa.String(16), nullable=False, server_default="")
        b.alter_column("grade", existing_type=sa.String(8), nullable=False, server_default="")
        b.drop_constraint("uq_item_card_variant_lang", type_="unique")
        b.create_unique_constraint("uq_item_copy", NEW_KEY)
    with op.batch_alter_table("trade_items") as b:
        b.add_column(sa.Column("condition", sa.String(length=4), server_default="NM", nullable=False))
        b.add_column(sa.Column("grading_company", sa.String(length=16), server_default="", nullable=False))
        b.add_column(sa.Column("grade", sa.String(length=8), server_default="", nullable=False))


def downgrade() -> None:
    # Tornando a una riga per carta, le copie diverse della stessa carta si fondono nella prima (quantità sommate):
    # condizione, gradazione e acquisto restano quelli della prima riga.
    conn = op.get_bind()
    keys = ", ".join(OLD_KEY)
    dupes = conn.execute(sa.text(
        f"SELECT {keys}, MIN(id), SUM(quantity) FROM collection_items GROUP BY {keys} HAVING COUNT(*) > 1")).all()
    for *key, keep, total in dupes:
        where = " AND ".join(f"{k} = :{k}" for k in OLD_KEY)
        params = dict(zip(OLD_KEY, key)) | {"keep": keep, "total": total}
        conn.execute(sa.text(f"DELETE FROM collection_items WHERE {where} AND id <> :keep"), params)
        conn.execute(sa.text("UPDATE collection_items SET quantity = :total WHERE id = :keep"), params)
    with op.batch_alter_table("trade_items") as b:
        for col in ("grade", "grading_company", "condition"):
            b.drop_column(col)
    with op.batch_alter_table("collection_items") as b:
        b.drop_constraint("uq_item_copy", type_="unique")
        b.create_unique_constraint("uq_item_card_variant_lang", OLD_KEY)
        b.alter_column("grading_company", existing_type=sa.String(16), nullable=True, server_default=None)
        b.alter_column("grade", existing_type=sa.String(8), nullable=True, server_default=None)
    op.execute("UPDATE collection_items SET grading_company = NULL WHERE grading_company = ''")
    op.execute("UPDATE collection_items SET grade = NULL WHERE grade = ''")
