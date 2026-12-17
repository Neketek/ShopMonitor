"""Round 2 hardening: receipt sale_price reversal tracking and Cyrillic pos_name_mappings dedup.

Revision ID: 0003_round2_hardening
Revises: 0002_integrity_hardening
Create Date: 2026-12-17 13:20:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_round2_hardening"
down_revision: str | Sequence[str] | None = "0002_integrity_hardening"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    sm_cols = {c["name"] for c in inspector.get_columns("stock_movements")}
    need_prev_sale = "previous_sale_price" not in sm_cols
    need_sale_applied = "sale_price_applied" not in sm_cols
    if need_prev_sale or need_sale_applied:
        with op.batch_alter_table("stock_movements") as batch_op:
            if need_prev_sale:
                batch_op.add_column(sa.Column("previous_sale_price", sa.Float(), nullable=True))
                batch_op.create_check_constraint(
                    "ck_stock_movements_previous_sale_price",
                    "previous_sale_price IS NULL OR previous_sale_price >= 0",
                )
            if need_sale_applied:
                batch_op.add_column(
                    sa.Column("sale_price_applied", sa.Integer(), nullable=False, server_default="0")
                )
                batch_op.create_check_constraint(
                    "ck_stock_movements_sale_price_applied",
                    "sale_price_applied IN (0, 1)",
                )

    # Deduplicate pre-existing Cyrillic case-variant duplicates in pos_name_mappings
    # (keep the latest id per folded key, matching prior ORDER BY id ASC lookup precedence)
    rows = bind.execute(sa.text("SELECT id, pos_name FROM pos_name_mappings ORDER BY id ASC")).fetchall()
    latest_by_key: dict[str, int] = {}
    to_delete: list[int] = []
    for row in rows:
        row_id = int(row[0])
        key = str(row[1]).strip().lower()
        if key in latest_by_key:
            to_delete.append(latest_by_key[key])
        latest_by_key[key] = row_id
    for dup_id in to_delete:
        bind.execute(sa.text("DELETE FROM pos_name_mappings WHERE id = :id"), {"id": dup_id})


def downgrade() -> None:
    with op.batch_alter_table("stock_movements") as batch_op:
        batch_op.drop_constraint("ck_stock_movements_sale_price_applied", type_="check")
        batch_op.drop_constraint("ck_stock_movements_previous_sale_price", type_="check")
        batch_op.drop_column("sale_price_applied")
        batch_op.drop_column("previous_sale_price")
