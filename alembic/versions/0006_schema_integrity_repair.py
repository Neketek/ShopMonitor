"""Repair schema parity: restore NOCASE collations, normalize 0003 CHECK names, and guard sequence/FK integrity.

Revision ID: 0006_schema_integrity_repair
Revises: 0005_suppliers_and_receipt_comments
Create Date: 2026-12-18 00:55:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_schema_integrity_repair"
down_revision: str | Sequence[str] | None = "0005_suppliers_and_receipt_comments"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


def _snapshot_metadata(*, double_prefixed_0003: bool = False) -> sa.MetaData:
    md = sa.MetaData(naming_convention=_NAMING_CONVENTION)

    sa.Table("categories", md, sa.Column("id", sa.Integer(), primary_key=True))
    sa.Table("item_packages", md, sa.Column("id", sa.Integer(), primary_key=True))
    sa.Table("suppliers", md, sa.Column("id", sa.Integer(), primary_key=True))
    sa.Table("sales_batches", md, sa.Column("id", sa.Integer(), primary_key=True))

    sa.Table(
        "items",
        md,
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(length=120, collation="NOCASE"), nullable=False),
        sa.Column("item_type", sa.Text(), nullable=False),
        sa.Column("category_id", sa.Integer(), sa.ForeignKey("categories.id", ondelete="SET NULL"), nullable=True),
        sa.Column("unit", sa.Text(), nullable=False),
        sa.Column("track_stock", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("current_stock", sa.Float(), nullable=False, server_default="0"),
        sa.Column("purchase_price", sa.Float(), nullable=False, server_default="0"),
        sa.Column("sale_price", sa.Float(), nullable=True),
        sa.Column("min_stock", sa.Float(), nullable=False, server_default="0"),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("is_active", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.UniqueConstraint("name"),
        sa.CheckConstraint("item_type IN ('ingredient', 'consumable', 'resale', 'utility')", name="item_type"),
        sa.CheckConstraint("track_stock IN (0, 1)", name="track_stock"),
        sa.CheckConstraint("purchase_price >= 0", name="purchase_price"),
        sa.CheckConstraint("sale_price IS NULL OR sale_price >= 0", name="sale_price"),
        sa.CheckConstraint("min_stock >= 0", name="min_stock"),
        sa.CheckConstraint("is_active IN (0, 1)", name="is_active"),
        sa.Index("idx_items_type", "item_type"),
        sa.Index("idx_items_category", "category_id"),
        sqlite_autoincrement=True,
    )

    sa.Table(
        "recipes",
        md,
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(length=120, collation="NOCASE"), nullable=False),
        sa.Column("category_id", sa.Integer(), sa.ForeignKey("categories.id", ondelete="SET NULL"), nullable=True),
        sa.Column("sale_price", sa.Float(), nullable=False, server_default="0"),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("is_active", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.UniqueConstraint("name"),
        sa.CheckConstraint("sale_price >= 0", name="sale_price"),
        sa.CheckConstraint("is_active IN (0, 1)", name="is_active"),
        sa.Index("idx_recipes_category", "category_id"),
        sqlite_autoincrement=True,
    )

    prev_sale_ck = "ck_stock_movements_previous_sale_price" if double_prefixed_0003 else "previous_sale_price"
    sale_applied_ck = "ck_stock_movements_sale_price_applied" if double_prefixed_0003 else "sale_price_applied"

    sa.Table(
        "stock_movements",
        md,
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("item_id", sa.Integer(), sa.ForeignKey("items.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("movement_type", sa.Text(), nullable=False),
        sa.Column("quantity_delta", sa.Float(), nullable=False),
        sa.Column("unit_cost", sa.Float(), nullable=False, server_default="0"),
        sa.Column("total_cost", sa.Float(), nullable=False, server_default="0"),
        sa.Column("previous_unit_cost", sa.Float(), nullable=True),
        sa.Column("sale_price_snapshot", sa.Float(), nullable=True),
        sa.Column("previous_sale_price", sa.Float(), nullable=True),
        sa.Column("sale_price_applied", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("package_id", sa.Integer(), sa.ForeignKey("item_packages.id", ondelete="SET NULL"), nullable=True),
        sa.Column("package_name_snapshot", sa.Text(), nullable=True),
        sa.Column("package_quantity", sa.Float(), nullable=True),
        sa.Column("package_size_snapshot", sa.Float(), nullable=True),
        sa.Column("supplier_id", sa.Integer(), sa.ForeignKey("suppliers.id", ondelete="SET NULL"), nullable=True),
        sa.Column("supplier_name_snapshot", sa.Text(), nullable=True),
        sa.Column("reference_type", sa.Text(), nullable=True),
        sa.Column("reference_id", sa.Integer(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("is_reversed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("occurred_at", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "movement_type IN ('receipt', 'sale', 'writeoff', 'inventory_adjust', 'reversal')",
            name="movement_type",
        ),
        sa.CheckConstraint("unit_cost >= 0", name="unit_cost"),
        sa.CheckConstraint("total_cost >= 0", name="total_cost"),
        sa.CheckConstraint("sale_price_snapshot IS NULL OR sale_price_snapshot >= 0", name="sale_price_snapshot"),
        sa.CheckConstraint("previous_sale_price IS NULL OR previous_sale_price >= 0", name=prev_sale_ck),
        sa.CheckConstraint("sale_price_applied IN (0, 1)", name=sale_applied_ck),
        sa.CheckConstraint("is_reversed IN (0, 1)", name="is_reversed"),
        sa.Index("idx_stock_movements_item", "item_id"),
        sa.Index("idx_stock_movements_type_date", "movement_type", "occurred_at"),
        sa.Index("idx_stock_movements_ref", "reference_type", "reference_id"),
        sa.Index("idx_stock_movements_supplier", "supplier_id"),
    )

    return md


def _read_sqlite_sequences(bind: sa.Connection) -> dict[str, int]:
    has_seq = bind.execute(
        sa.text("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'sqlite_sequence'")
    ).fetchone()
    if not has_seq:
        return {}
    rows = bind.execute(sa.text("SELECT name, seq FROM sqlite_sequence")).fetchall()
    return {str(r[0]): int(r[1]) for r in rows}


def _restore_sqlite_sequence(bind: sa.Connection, table_name: str, prior_seq: int | None) -> None:
    if prior_seq is None or prior_seq <= 0:
        return
    has_seq = bind.execute(
        sa.text("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'sqlite_sequence'")
    ).fetchone()
    if not has_seq:
        return
    row = bind.execute(sa.text("SELECT seq FROM sqlite_sequence WHERE name = :n"), {"n": table_name}).fetchone()
    if row is None:
        bind.execute(
            sa.text("INSERT INTO sqlite_sequence (name, seq) VALUES (:n, :s)"),
            {"n": table_name, "s": prior_seq},
        )
    elif int(row[0]) < prior_seq:
        bind.execute(
            sa.text("UPDATE sqlite_sequence SET seq = :s WHERE name = :n"),
            {"n": table_name, "s": prior_seq},
        )


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    prior_seqs = _read_sqlite_sequences(bind)

    # 1. Clean up any orphaned temp table and repair imported_fiscal_receipts if a prior 0002 run left imported_at
    existing_tables = set(inspector.get_table_names())
    if "_alembic_tmp_imported_fiscal_receipts" in existing_tables:
        op.drop_table("_alembic_tmp_imported_fiscal_receipts")

    if "imported_fiscal_receipts" in existing_tables:
        ifr_cols = {c["name"] for c in inspector.get_columns("imported_fiscal_receipts")}
        if "created_at" not in ifr_cols and "imported_at" in ifr_cols:
            op.execute(
                """
                CREATE TABLE _alembic_tmp_imported_fiscal_receipts (
                    num_fiscal TEXT NOT NULL,
                    batch_id INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    CONSTRAINT pk_imported_fiscal_receipts PRIMARY KEY (num_fiscal, batch_id),
                    CONSTRAINT fk_imported_fiscal_receipts_batch_id_sales_batches
                        FOREIGN KEY(batch_id) REFERENCES sales_batches (id) ON DELETE CASCADE
                )
                """
            )
            op.execute(
                """
                INSERT INTO _alembic_tmp_imported_fiscal_receipts (num_fiscal, batch_id, created_at)
                SELECT num_fiscal, batch_id, imported_at FROM imported_fiscal_receipts
                """
            )
            op.execute("DROP TABLE imported_fiscal_receipts")
            op.execute("ALTER TABLE _alembic_tmp_imported_fiscal_receipts RENAME TO imported_fiscal_receipts")
            op.create_index("idx_imported_fiscal_num", "imported_fiscal_receipts", ["num_fiscal"], unique=False)

    # 2. Rebuild items, recipes, and stock_movements from canonical metadata snapshot:
    #    - Restores COLLATE "NOCASE" on items.name & recipes.name (stripped by 0004 reflection)
    #    - Restores single-prefixed CHECK constraint names on stock_movements (double-prefixed by 0003)
    #    - Ensures ON DELETE SET NULL / ON DELETE RESTRICT FKs and sqlite_autoincrement match app/models.py
    md = _snapshot_metadata(double_prefixed_0003=False)

    with op.batch_alter_table(
        "items",
        recreate="always",
        copy_from=md.tables["items"],
        table_kwargs={"sqlite_autoincrement": True},
    ):
        pass
    _restore_sqlite_sequence(bind, "items", prior_seqs.get("items"))

    with op.batch_alter_table(
        "recipes",
        recreate="always",
        copy_from=md.tables["recipes"],
        table_kwargs={"sqlite_autoincrement": True},
    ):
        pass
    _restore_sqlite_sequence(bind, "recipes", prior_seqs.get("recipes"))

    with op.batch_alter_table(
        "stock_movements",
        recreate="always",
        copy_from=md.tables["stock_movements"],
    ):
        pass


def downgrade() -> None:
    # Restore 0003's double-prefixed CHECK names on stock_movements so downgrading across 0003 succeeds cleanly
    md = _snapshot_metadata(double_prefixed_0003=True)
    with op.batch_alter_table(
        "stock_movements",
        recreate="always",
        copy_from=md.tables["stock_movements"],
    ):
        pass
