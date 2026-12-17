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

    pk_info = inspector.get_pk_constraint("imported_fiscal_receipts")
    pk_cols = pk_info.get("constrained_columns") or []
    pk_name = pk_info.get("name")
    if pk_cols != ["num_fiscal", "batch_id"]:
        if pk_name:
            with op.batch_alter_table("imported_fiscal_receipts", recreate="always") as batch_op:
                batch_op.drop_constraint(pk_name, type_="primary")
                batch_op.create_primary_key("pk_imported_fiscal_receipts", ["num_fiscal", "batch_id"])
        else:
            # Legacy pre-Alembic DBs may have an unnamed SQLite primary key
            op.execute(
                """
                CREATE TABLE _alembic_tmp_imported_fiscal_receipts (
                    num_fiscal TEXT NOT NULL,
                    batch_id INTEGER NOT NULL,
                    imported_at TEXT NOT NULL,
                    CONSTRAINT pk_imported_fiscal_receipts PRIMARY KEY (num_fiscal, batch_id),
                    CONSTRAINT fk_imported_fiscal_receipts_batch_id_sales_batches
                        FOREIGN KEY(batch_id) REFERENCES sales_batches (id) ON DELETE CASCADE
                )
                """
            )
            op.execute(
                """
                INSERT INTO _alembic_tmp_imported_fiscal_receipts (num_fiscal, batch_id, imported_at)
                SELECT num_fiscal, batch_id, imported_at FROM imported_fiscal_receipts
                """
            )
            op.execute("DROP TABLE imported_fiscal_receipts")
            op.execute("ALTER TABLE _alembic_tmp_imported_fiscal_receipts RENAME TO imported_fiscal_receipts")

    existing_idx = {idx["name"] for idx in inspector.get_indexes("imported_fiscal_receipts")}
    if "idx_imported_fiscal_num" not in existing_idx:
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
