"""Integrity hardening: previous_unit_cost on stock_movements and composite PK on imported_fiscal_receipts.

Revision ID: 0002_integrity_hardening
Revises: 0001_initial_schema
Create Date: 2026-12-17 12:30:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_integrity_hardening"
down_revision: str | Sequence[str] | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    sm_cols = {c["name"] for c in inspector.get_columns("stock_movements")}
    if "previous_unit_cost" not in sm_cols:
        with op.batch_alter_table("stock_movements") as batch_op:
            batch_op.add_column(sa.Column("previous_unit_cost", sa.Float(), nullable=True))

    with op.batch_alter_table("imported_fiscal_receipts", recreate="always") as batch_op:
        batch_op.drop_constraint("pk_imported_fiscal_receipts", type_="primary")
        batch_op.create_primary_key("pk_imported_fiscal_receipts", ["num_fiscal", "batch_id"])
    op.create_index("idx_imported_fiscal_num", "imported_fiscal_receipts", ["num_fiscal"], unique=False)


def downgrade() -> None:
    op.drop_index("idx_imported_fiscal_num", table_name="imported_fiscal_receipts")

    # Deduplicate overlapping fiscal receipts before restoring single-column PK
    op.execute(
        """
        DELETE FROM imported_fiscal_receipts
        WHERE rowid NOT IN (
            SELECT MIN(rowid) FROM imported_fiscal_receipts GROUP BY num_fiscal
        )
        """
    )

    with op.batch_alter_table("imported_fiscal_receipts", recreate="always") as batch_op:
        batch_op.drop_constraint("pk_imported_fiscal_receipts", type_="primary")
        batch_op.create_primary_key("pk_imported_fiscal_receipts", ["num_fiscal"])

    with op.batch_alter_table("stock_movements") as batch_op:
        batch_op.drop_column("previous_unit_cost")
