"""Add suppliers catalog table and supplier attribution on stock movements.

Revision ID: 0005_suppliers_and_receipt_comments
Revises: 0004_sqlite_autoincrement
Create Date: 2026-12-17 23:25:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_suppliers_and_receipt_comments"
down_revision: str | Sequence[str] | None = "0004_sqlite_autoincrement"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "suppliers" not in existing_tables:
        op.create_table(
            "suppliers",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("name", sa.String(length=120, collation="NOCASE"), nullable=False),
            sa.Column("contact", sa.Text(), server_default="", nullable=False),
            sa.Column("notes", sa.Text(), server_default="", nullable=False),
            sa.Column("created_at", sa.Text(), nullable=False),
            sa.Column("updated_at", sa.Text(), nullable=False),
            sa.PrimaryKeyConstraint("id", name=op.f("pk_suppliers")),
            sa.UniqueConstraint("name", name=op.f("uq_suppliers_name")),
            sqlite_autoincrement=True,
        )

    sm_cols = {c["name"] for c in inspector.get_columns("stock_movements")}
    sm_indexes = {idx["name"] for idx in inspector.get_indexes("stock_movements")}
    with op.batch_alter_table("stock_movements") as batch_op:
        if "supplier_id" not in sm_cols:
            batch_op.add_column(sa.Column("supplier_id", sa.Integer(), nullable=True))
            batch_op.create_foreign_key(
                op.f("fk_stock_movements_supplier_id_suppliers"),
                "suppliers",
                ["supplier_id"],
                ["id"],
                ondelete="SET NULL",
            )
        if "supplier_name_snapshot" not in sm_cols:
            batch_op.add_column(sa.Column("supplier_name_snapshot", sa.Text(), nullable=True))
        if "idx_stock_movements_supplier" not in sm_indexes:
            batch_op.create_index("idx_stock_movements_supplier", ["supplier_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("stock_movements") as batch_op:
        batch_op.drop_index("idx_stock_movements_supplier")
        batch_op.drop_constraint(op.f("fk_stock_movements_supplier_id_suppliers"), type_="foreignkey")
        batch_op.drop_column("supplier_name_snapshot")
        batch_op.drop_column("supplier_id")

    op.drop_table("suppliers")
