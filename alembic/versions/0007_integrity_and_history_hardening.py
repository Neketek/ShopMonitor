"""Database integrity hardening: constraints, AUTOINCREMENT, reversed_at, manual price tracking, FK indexes, triggers, and timestamp normalization.

Revision ID: 0007_integrity_and_history_hardening
Revises: 0006_schema_integrity_repair
Create Date: 2026-12-18 02:50:00
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "0007_integrity_and_history_hardening"
down_revision: str | Sequence[str] | None = "0006_schema_integrity_repair"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

_TRIGGER_NAMES = (
    "trg_prevent_delete_sales_batch_with_movements",
    "trg_prevent_delete_stocktake_with_movements",
    "trg_prevent_delete_movement_with_reversals",
    "trg_prevent_delete_item_with_sales_lines",
    "trg_prevent_delete_recipe_with_sales_lines",
)


def _snapshot_metadata(*, version: str, include_orphan_current_packs: bool = False) -> sa.MetaData:
    """Self-contained schema snapshot for either 0006 (pre-upgrade) or 0007 (post-upgrade)."""
    md = sa.MetaData(naming_convention=_NAMING_CONVENTION)
    is_v7 = version == "0007"

    sa.Table("categories", md, sa.Column("id", sa.Integer(), primary_key=True))
    sa.Table("suppliers", md, sa.Column("id", sa.Integer(), primary_key=True))
    sa.Table("recipes", md, sa.Column("id", sa.Integer(), primary_key=True))

    # --- items ---
    item_cols: list[sa.SchemaItem] = [
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(length=120, collation="NOCASE"), nullable=False),
        sa.Column("item_type", sa.Text(), nullable=False),
        sa.Column("category_id", sa.Integer(), sa.ForeignKey("categories.id", ondelete="SET NULL"), nullable=True),
        sa.Column("unit", sa.Text(), nullable=False),
        sa.Column("track_stock", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("current_stock", sa.Float(), nullable=False, server_default="0"),
        sa.Column("purchase_price", sa.Float(), nullable=False, server_default="0"),
        sa.Column("sale_price", sa.Float(), nullable=True),
    ]
    if is_v7:
        item_cols.extend(
            [
                sa.Column("manual_purchase_price_at", sa.Text(), nullable=True),
                sa.Column("manual_sale_price_at", sa.Text(), nullable=True),
            ]
        )
    item_cols.extend(
        [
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
        ]
    )
    if is_v7:
        item_cols.append(
            sa.CheckConstraint(
                "(item_type = 'utility' AND track_stock = 0 AND current_stock = 0 AND min_stock = 0) "
                "OR (item_type != 'utility' AND track_stock = 1)",
                name="utility_track_stock",
            )
        )
    sa.Table("items", md, *item_cols, sqlite_autoincrement=True)

    # --- item_packages ---
    pkg_cols: list[sa.SchemaItem] = [
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("item_id", sa.Integer(), sa.ForeignKey("items.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(length=80, collation="NOCASE"), nullable=False),
        sa.Column("quantity_in_base", sa.Float(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
    ]
    if include_orphan_current_packs and not is_v7:
        pkg_cols.append(sa.Column("current_packs", sa.Float(), nullable=False, server_default="0"))
    pkg_cols.extend(
        [
            sa.CheckConstraint("quantity_in_base > 0", name="quantity_in_base"),
            sa.UniqueConstraint("item_id", "name", name="uq_item_package_name"),
            sa.Index("idx_item_packages_item", "item_id"),
        ]
    )
    sa.Table("item_packages", md, *pkg_cols, sqlite_autoincrement=is_v7)

    # --- stock_movements ---
    mv_cols: list[sa.SchemaItem] = [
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
        sa.CheckConstraint("previous_sale_price IS NULL OR previous_sale_price >= 0", name="previous_sale_price"),
        sa.CheckConstraint("sale_price_applied IN (0, 1)", name="sale_price_applied"),
        sa.CheckConstraint("is_reversed IN (0, 1)", name="is_reversed"),
        sa.Index("idx_stock_movements_item", "item_id"),
        sa.Index("idx_stock_movements_type_date", "movement_type", "occurred_at"),
        sa.Index("idx_stock_movements_ref", "reference_type", "reference_id"),
        sa.Index("idx_stock_movements_supplier", "supplier_id"),
    ]
    if is_v7:
        mv_cols.extend(
            [
                sa.CheckConstraint("previous_unit_cost IS NULL OR previous_unit_cost >= 0", name="previous_unit_cost"),
                sa.CheckConstraint("quantity_delta != 0", name="quantity_delta_nonzero"),
                sa.CheckConstraint("package_quantity IS NULL OR package_quantity > 0", name="package_quantity"),
                sa.CheckConstraint("package_size_snapshot IS NULL OR package_size_snapshot > 0", name="package_size_snapshot"),
                sa.CheckConstraint(
                    "reference_type IS NULL OR reference_type IN "
                    "('initial', 'receipt', 'writeoff', 'manual_edit', 'sale_batch', 'stocktake')",
                    name="reference_type",
                ),
                sa.CheckConstraint(
                    "movement_type != 'reversal' OR (is_reversed = 0 AND reference_type IS NOT NULL AND reference_id IS NOT NULL)",
                    name="reversal_invariants",
                ),
                sa.Index("idx_stock_movements_package", "package_id"),
            ]
        )
    sa.Table("stock_movements", md, *mv_cols, sqlite_autoincrement=is_v7)

    # --- sales_batches ---
    sb_cols: list[sa.SchemaItem] = [
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("source_filename", sa.Text(), nullable=False, server_default=""),
        sa.Column("occurred_at", sa.Text(), nullable=False),
        sa.Column("date_from", sa.Text(), nullable=True),
        sa.Column("date_to", sa.Text(), nullable=True),
        sa.Column("receipt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_revenue", sa.Float(), nullable=False, server_default="0"),
        sa.Column("total_cogs", sa.Float(), nullable=False, server_default="0"),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("is_reversed", sa.Integer(), nullable=False, server_default="0"),
    ]
    if is_v7:
        sb_cols.append(sa.Column("reversed_at", sa.Text(), nullable=True))
    sb_cols.extend(
        [
            sa.Column("created_at", sa.Text(), nullable=False),
            sa.CheckConstraint("source IN ('excel', 'manual')", name="source"),
            sa.CheckConstraint("is_reversed IN (0, 1)", name="is_reversed"),
            sa.Index("idx_sales_batches_date", "occurred_at"),
        ]
    )
    if is_v7:
        sb_cols.extend(
            [
                sa.CheckConstraint("receipt_count >= 0", name="receipt_count"),
                sa.CheckConstraint("total_revenue >= 0", name="total_revenue"),
                sa.CheckConstraint("total_cogs >= 0", name="total_cogs"),
                sa.CheckConstraint("date_from IS NULL OR date_to IS NULL OR date_from <= date_to", name="date_range"),
            ]
        )
    sa.Table("sales_batches", md, *sb_cols, sqlite_autoincrement=is_v7)

    # --- sales_lines ---
    sl_cols: list[sa.SchemaItem] = [
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("batch_id", sa.Integer(), sa.ForeignKey("sales_batches.id", ondelete="CASCADE"), nullable=False),
        sa.Column("pos_name", sa.Text(), nullable=False),
        sa.Column("target_type", sa.Text(), nullable=True),
        sa.Column("target_id", sa.Integer(), nullable=True),
        sa.Column("target_name", sa.Text(), nullable=False, server_default=""),
        sa.Column("quantity", sa.Float(), nullable=False),
        sa.Column("unit_price", sa.Float(), nullable=False),
        sa.Column("line_total", sa.Float(), nullable=False),
        sa.Column("unit_cogs", sa.Float(), nullable=False, server_default="0"),
        sa.Column("total_cogs", sa.Float(), nullable=False, server_default="0"),
        sa.CheckConstraint("target_type IS NULL OR target_type IN ('recipe', 'item')", name="target_type"),
        sa.CheckConstraint("quantity > 0", name="quantity"),
        sa.CheckConstraint("unit_price >= 0", name="unit_price"),
        sa.CheckConstraint("line_total >= 0", name="line_total"),
        sa.Index("idx_sales_lines_batch", "batch_id"),
    ]
    if is_v7:
        sl_cols.extend(
            [
                sa.CheckConstraint(
                    "(target_type IS NULL AND target_id IS NULL) OR (target_type IS NOT NULL AND target_id IS NOT NULL)",
                    name="target_pair",
                ),
                sa.CheckConstraint("unit_cogs >= 0", name="unit_cogs"),
                sa.CheckConstraint("total_cogs >= 0", name="total_cogs"),
                sa.Index("idx_sales_lines_target", "target_type", "target_id"),
            ]
        )
    sa.Table("sales_lines", md, *sl_cols)

    # --- stocktakes ---
    st_cols: list[sa.SchemaItem] = [
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("counted_at", sa.Text(), nullable=False),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("shortage_value", sa.Float(), nullable=False, server_default="0"),
        sa.Column("surplus_value", sa.Float(), nullable=False, server_default="0"),
        sa.Column("net_diff_value", sa.Float(), nullable=False, server_default="0"),
        sa.Column("is_reversed", sa.Integer(), nullable=False, server_default="0"),
    ]
    if is_v7:
        st_cols.append(sa.Column("reversed_at", sa.Text(), nullable=True))
    st_cols.extend(
        [
            sa.Column("created_at", sa.Text(), nullable=False),
            sa.CheckConstraint("is_reversed IN (0, 1)", name="is_reversed"),
            sa.Index("idx_stocktakes_date", "counted_at"),
        ]
    )
    if is_v7:
        st_cols.extend(
            [
                sa.CheckConstraint("shortage_value >= 0", name="shortage_value"),
                sa.CheckConstraint("surplus_value >= 0", name="surplus_value"),
            ]
        )
    sa.Table("stocktakes", md, *st_cols, sqlite_autoincrement=is_v7)

    # --- stocktake_lines ---
    stl_cols: list[sa.SchemaItem] = [
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("stocktake_id", sa.Integer(), sa.ForeignKey("stocktakes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("item_id", sa.Integer(), sa.ForeignKey("items.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("item_name", sa.Text(), nullable=False),
        sa.Column("item_unit", sa.Text(), nullable=False),
        sa.Column("expected_qty", sa.Float(), nullable=False),
        sa.Column("actual_qty", sa.Float(), nullable=False),
        sa.Column("diff_qty", sa.Float(), nullable=False),
        sa.Column("unit_cost", sa.Float(), nullable=False, server_default="0"),
        sa.Column("diff_value", sa.Float(), nullable=False, server_default="0"),
        sa.Column("count_breakdown", sa.Text(), nullable=False, server_default=""),
        sa.Index("idx_stocktake_lines_st", "stocktake_id"),
    ]
    if is_v7:
        stl_cols.extend(
            [
                sa.UniqueConstraint("stocktake_id", "item_id", name="uq_stocktake_line_item"),
                sa.CheckConstraint("actual_qty >= 0", name="actual_qty"),
                sa.CheckConstraint("unit_cost >= 0", name="unit_cost"),
                sa.Index("idx_stocktake_lines_item", "item_id", "stocktake_id"),
            ]
        )
    sa.Table("stocktake_lines", md, *stl_cols)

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


def _normalize_iso_timestamp(value: str | None) -> str | None:
    if value is None:
        return None
    raw = str(value).strip()
    if not raw:
        return value
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return value
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC).isoformat(timespec="microseconds")


def _normalize_table_timestamps(bind: sa.Connection, table: str, cols: tuple[str, ...]) -> None:
    col_list = ", ".join(cols)
    rows = bind.execute(sa.text(f"SELECT id, {col_list} FROM {table}")).fetchall()
    for r in rows:
        row_id = int(r[0])
        updates: dict[str, object] = {}
        for idx, col in enumerate(cols, start=1):
            orig = r[idx]
            norm = _normalize_iso_timestamp(orig)
            if norm != orig:
                updates[col] = norm
        if updates:
            set_sql = ", ".join(f"{c} = :{c}" for c in updates)
            updates["id"] = row_id
            bind.execute(sa.text(f"UPDATE {table} SET {set_sql} WHERE id = :id"), updates)


def _create_polymorphic_triggers() -> None:
    op.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_prevent_delete_sales_batch_with_movements
        BEFORE DELETE ON sales_batches
        WHEN EXISTS (
            SELECT 1 FROM stock_movements
            WHERE reference_type = 'sale_batch' AND reference_id = OLD.id
        )
        BEGIN
            SELECT RAISE(ABORT, 'Cannot delete sales_batches row referenced by stock_movements');
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_prevent_delete_stocktake_with_movements
        BEFORE DELETE ON stocktakes
        WHEN EXISTS (
            SELECT 1 FROM stock_movements
            WHERE reference_type = 'stocktake' AND reference_id = OLD.id
        )
        BEGIN
            SELECT RAISE(ABORT, 'Cannot delete stocktakes row referenced by stock_movements');
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_prevent_delete_movement_with_reversals
        BEFORE DELETE ON stock_movements
        WHEN EXISTS (
            SELECT 1 FROM stock_movements
            WHERE movement_type = 'reversal'
              AND reference_type IN ('receipt', 'writeoff', 'manual_edit')
              AND reference_id = OLD.id
        )
        BEGIN
            SELECT RAISE(ABORT, 'Cannot delete stock_movements row referenced by reversal movements');
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_prevent_delete_item_with_sales_lines
        BEFORE DELETE ON items
        WHEN EXISTS (
            SELECT 1 FROM sales_lines
            WHERE target_type = 'item' AND target_id = OLD.id
        )
        BEGIN
            SELECT RAISE(ABORT, 'Cannot delete items row referenced by sales_lines');
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_prevent_delete_recipe_with_sales_lines
        BEFORE DELETE ON recipes
        WHEN EXISTS (
            SELECT 1 FROM sales_lines
            WHERE target_type = 'recipe' AND target_id = OLD.id
        )
        BEGIN
            SELECT RAISE(ABORT, 'Cannot delete recipes row referenced by sales_lines');
        END;
        """
    )


def _drop_polymorphic_triggers() -> None:
    for name in _TRIGGER_NAMES:
        op.execute(f"DROP TRIGGER IF EXISTS {name};")


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    prior_seqs = _read_sqlite_sequences(bind)

    # Detect orphaned item_packages.current_packs column on existing live DBs (reverted exploration artifact)
    pkg_col_names = {c["name"] for c in inspector.get_columns("item_packages")}
    has_orphan_current_packs = "current_packs" in pkg_col_names

    # Sanitize utility item invariants before adding ck_items_utility_track_stock
    op.execute(
        """
        UPDATE items
        SET track_stock = 0, current_stock = 0, min_stock = 0
        WHERE item_type = 'utility'
          AND (track_stock != 0 OR current_stock != 0 OR min_stock != 0)
        """
    )
    op.execute("UPDATE items SET track_stock = 1 WHERE item_type != 'utility' AND track_stock != 1")

    md_v6 = _snapshot_metadata(version="0006", include_orphan_current_packs=has_orphan_current_packs)

    # 1. items: add manual_purchase_price_at, manual_sale_price_at, and utility_track_stock CHECK
    with op.batch_alter_table(
        "items",
        recreate="always",
        copy_from=md_v6.tables["items"],
        naming_convention=_NAMING_CONVENTION,
        table_kwargs={"sqlite_autoincrement": True},
    ) as batch_op:
        batch_op.add_column(sa.Column("manual_purchase_price_at", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("manual_sale_price_at", sa.Text(), nullable=True))
        batch_op.create_check_constraint(
            "utility_track_stock",
            "(item_type = 'utility' AND track_stock = 0 AND current_stock = 0 AND min_stock = 0) "
            "OR (item_type != 'utility' AND track_stock = 1)",
        )
    _restore_sqlite_sequence(bind, "items", prior_seqs.get("items"))

    # 2. item_packages: enable AUTOINCREMENT and drop orphaned current_packs if present
    with op.batch_alter_table(
        "item_packages",
        recreate="always",
        copy_from=md_v6.tables["item_packages"],
        naming_convention=_NAMING_CONVENTION,
        table_kwargs={"sqlite_autoincrement": True},
    ) as batch_op:
        if has_orphan_current_packs:
            batch_op.drop_column("current_packs")
    _restore_sqlite_sequence(bind, "item_packages", prior_seqs.get("item_packages"))

    # 3. stock_movements: enable AUTOINCREMENT, add domain CHECK constraints & package_id index
    with op.batch_alter_table(
        "stock_movements",
        recreate="always",
        copy_from=md_v6.tables["stock_movements"],
        naming_convention=_NAMING_CONVENTION,
        table_kwargs={"sqlite_autoincrement": True},
    ) as batch_op:
        batch_op.create_check_constraint("previous_unit_cost", "previous_unit_cost IS NULL OR previous_unit_cost >= 0")
        batch_op.create_check_constraint("quantity_delta_nonzero", "quantity_delta != 0")
        batch_op.create_check_constraint("package_quantity", "package_quantity IS NULL OR package_quantity > 0")
        batch_op.create_check_constraint(
            "package_size_snapshot", "package_size_snapshot IS NULL OR package_size_snapshot > 0"
        )
        batch_op.create_check_constraint(
            "reference_type",
            "reference_type IS NULL OR reference_type IN "
            "('initial', 'receipt', 'writeoff', 'manual_edit', 'sale_batch', 'stocktake')",
        )
        batch_op.create_check_constraint(
            "reversal_invariants",
            "movement_type != 'reversal' OR (is_reversed = 0 AND reference_type IS NOT NULL AND reference_id IS NOT NULL)",
        )
        batch_op.create_index("idx_stock_movements_package", ["package_id"], unique=False)
    _restore_sqlite_sequence(bind, "stock_movements", prior_seqs.get("stock_movements"))

    # 4. pos_name_mappings: add polymorphic target index
    op.create_index("idx_pos_mappings_target", "pos_name_mappings", ["target_type", "target_id"], unique=False)

    # 5. sales_batches: enable AUTOINCREMENT, add reversed_at & domain CHECKs, backfill reversed_at
    with op.batch_alter_table(
        "sales_batches",
        recreate="always",
        copy_from=md_v6.tables["sales_batches"],
        naming_convention=_NAMING_CONVENTION,
        table_kwargs={"sqlite_autoincrement": True},
    ) as batch_op:
        batch_op.add_column(sa.Column("reversed_at", sa.Text(), nullable=True))
        batch_op.create_check_constraint("receipt_count", "receipt_count >= 0")
        batch_op.create_check_constraint("total_revenue", "total_revenue >= 0")
        batch_op.create_check_constraint("total_cogs", "total_cogs >= 0")
        batch_op.create_check_constraint("date_range", "date_from IS NULL OR date_to IS NULL OR date_from <= date_to")
    _restore_sqlite_sequence(bind, "sales_batches", prior_seqs.get("sales_batches"))
    op.execute(
        """
        UPDATE sales_batches
        SET reversed_at = (
            SELECT MAX(m.occurred_at)
            FROM stock_movements m
            WHERE m.movement_type = 'reversal'
              AND m.reference_type = 'sale_batch'
              AND m.reference_id = sales_batches.id
        )
        WHERE is_reversed = 1 AND reversed_at IS NULL
        """
    )

    # 6. sales_lines: add pair/COGS CHECKs & polymorphic target index
    with op.batch_alter_table(
        "sales_lines",
        recreate="always",
        copy_from=md_v6.tables["sales_lines"],
        naming_convention=_NAMING_CONVENTION,
    ) as batch_op:
        batch_op.create_check_constraint(
            "target_pair",
            "(target_type IS NULL AND target_id IS NULL) OR (target_type IS NOT NULL AND target_id IS NOT NULL)",
        )
        batch_op.create_check_constraint("unit_cogs", "unit_cogs >= 0")
        batch_op.create_check_constraint("total_cogs", "total_cogs >= 0")
        batch_op.create_index("idx_sales_lines_target", ["target_type", "target_id"], unique=False)

    # 7. imported_fiscal_receipts: drop redundant idx_imported_fiscal_num, add idx_imported_fiscal_batch
    ifr_indexes = {ix["name"] for ix in inspector.get_indexes("imported_fiscal_receipts")}
    if "idx_imported_fiscal_num" in ifr_indexes:
        op.drop_index("idx_imported_fiscal_num", table_name="imported_fiscal_receipts")
    op.create_index("idx_imported_fiscal_batch", "imported_fiscal_receipts", ["batch_id"], unique=False)

    # 8. stocktakes: enable AUTOINCREMENT, add reversed_at & domain CHECKs, backfill reversed_at
    with op.batch_alter_table(
        "stocktakes",
        recreate="always",
        copy_from=md_v6.tables["stocktakes"],
        naming_convention=_NAMING_CONVENTION,
        table_kwargs={"sqlite_autoincrement": True},
    ) as batch_op:
        batch_op.add_column(sa.Column("reversed_at", sa.Text(), nullable=True))
        batch_op.create_check_constraint("shortage_value", "shortage_value >= 0")
        batch_op.create_check_constraint("surplus_value", "surplus_value >= 0")
    _restore_sqlite_sequence(bind, "stocktakes", prior_seqs.get("stocktakes"))
    op.execute(
        """
        UPDATE stocktakes
        SET reversed_at = (
            SELECT MAX(m.occurred_at)
            FROM stock_movements m
            WHERE m.movement_type = 'reversal'
              AND m.reference_type = 'stocktake'
              AND m.reference_id = stocktakes.id
        )
        WHERE is_reversed = 1 AND reversed_at IS NULL
        """
    )

    # 9. stocktake_lines: add UNIQUE(stocktake_id, item_id), CHECKs, and item_id index
    with op.batch_alter_table(
        "stocktake_lines",
        recreate="always",
        copy_from=md_v6.tables["stocktake_lines"],
        naming_convention=_NAMING_CONVENTION,
    ) as batch_op:
        batch_op.create_unique_constraint("uq_stocktake_line_item", ["stocktake_id", "item_id"])
        batch_op.create_check_constraint("actual_qty", "actual_qty >= 0")
        batch_op.create_check_constraint("unit_cost", "unit_cost >= 0")
        batch_op.create_index("idx_stocktake_lines_item", ["item_id", "stocktake_id"], unique=False)

    # 10. daily_revenues: drop redundant idx_daily_revenues_date (covered by UNIQUE revenue_date)
    dr_indexes = {ix["name"] for ix in inspector.get_indexes("daily_revenues")}
    if "idx_daily_revenues_date" in dr_indexes:
        op.drop_index("idx_daily_revenues_date", table_name="daily_revenues")

    # 11. Normalize stored chronological timestamps to fixed-width 6-microsecond UTC strings
    _normalize_table_timestamps(bind, "stock_movements", ("occurred_at", "created_at"))
    _normalize_table_timestamps(bind, "sales_batches", ("occurred_at", "created_at", "reversed_at"))
    _normalize_table_timestamps(bind, "stocktakes", ("counted_at", "created_at", "reversed_at"))

    # 12. Add SQLite BEFORE DELETE triggers guarding polymorphic references
    _create_polymorphic_triggers()


def downgrade() -> None:
    bind = op.get_bind()
    prior_seqs = _read_sqlite_sequences(bind)

    _drop_polymorphic_triggers()

    op.create_index("idx_daily_revenues_date", "daily_revenues", ["revenue_date"], unique=False)

    md_v7 = _snapshot_metadata(version="0007")

    with op.batch_alter_table(
        "stocktake_lines",
        recreate="always",
        copy_from=md_v7.tables["stocktake_lines"],
        naming_convention=_NAMING_CONVENTION,
    ) as batch_op:
        batch_op.drop_index("idx_stocktake_lines_item")
        batch_op.drop_constraint("uq_stocktake_line_item", type_="unique")
        batch_op.drop_constraint("actual_qty", type_="check")
        batch_op.drop_constraint("unit_cost", type_="check")

    with op.batch_alter_table(
        "stocktakes",
        recreate="always",
        copy_from=md_v7.tables["stocktakes"],
        naming_convention=_NAMING_CONVENTION,
    ) as batch_op:
        batch_op.drop_constraint("shortage_value", type_="check")
        batch_op.drop_constraint("surplus_value", type_="check")
        batch_op.drop_column("reversed_at")

    op.drop_index("idx_imported_fiscal_batch", table_name="imported_fiscal_receipts")
    op.create_index("idx_imported_fiscal_num", "imported_fiscal_receipts", ["num_fiscal"], unique=False)

    with op.batch_alter_table(
        "sales_lines",
        recreate="always",
        copy_from=md_v7.tables["sales_lines"],
        naming_convention=_NAMING_CONVENTION,
    ) as batch_op:
        batch_op.drop_index("idx_sales_lines_target")
        batch_op.drop_constraint("target_pair", type_="check")
        batch_op.drop_constraint("unit_cogs", type_="check")
        batch_op.drop_constraint("total_cogs", type_="check")

    with op.batch_alter_table(
        "sales_batches",
        recreate="always",
        copy_from=md_v7.tables["sales_batches"],
        naming_convention=_NAMING_CONVENTION,
    ) as batch_op:
        batch_op.drop_constraint("receipt_count", type_="check")
        batch_op.drop_constraint("total_revenue", type_="check")
        batch_op.drop_constraint("total_cogs", type_="check")
        batch_op.drop_constraint("date_range", type_="check")
        batch_op.drop_column("reversed_at")

    op.drop_index("idx_pos_mappings_target", table_name="pos_name_mappings")

    with op.batch_alter_table(
        "stock_movements",
        recreate="always",
        copy_from=md_v7.tables["stock_movements"],
        naming_convention=_NAMING_CONVENTION,
    ) as batch_op:
        batch_op.drop_index("idx_stock_movements_package")
        batch_op.drop_constraint("previous_unit_cost", type_="check")
        batch_op.drop_constraint("quantity_delta_nonzero", type_="check")
        batch_op.drop_constraint("package_quantity", type_="check")
        batch_op.drop_constraint("package_size_snapshot", type_="check")
        batch_op.drop_constraint("reference_type", type_="check")
        batch_op.drop_constraint("reversal_invariants", type_="check")

    with op.batch_alter_table(
        "item_packages",
        recreate="always",
        copy_from=md_v7.tables["item_packages"],
        naming_convention=_NAMING_CONVENTION,
    ):
        pass

    with op.batch_alter_table(
        "items",
        recreate="always",
        copy_from=md_v7.tables["items"],
        naming_convention=_NAMING_CONVENTION,
        table_kwargs={"sqlite_autoincrement": True},
    ) as batch_op:
        batch_op.drop_constraint("utility_track_stock", type_="check")
        batch_op.drop_column("manual_purchase_price_at")
        batch_op.drop_column("manual_sale_price_at")
    _restore_sqlite_sequence(bind, "items", prior_seqs.get("items"))
