"""Initial schema (Stages 1-3: catalog, recipes, stock ledger, sales, stocktakes, finances)

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-15 17:15:00
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0001_initial_schema"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "app_settings",
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("key", name=op.f("pk_app_settings")),
    )

    op.create_table(
        "categories",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=80, collation="NOCASE"), nullable=False),
        sa.Column("notes", sa.Text(), server_default="", nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_categories")),
        sa.UniqueConstraint("name", name=op.f("uq_categories_name")),
    )

    op.create_table(
        "items",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=120, collation="NOCASE"), nullable=False),
        sa.Column("item_type", sa.Text(), nullable=False),
        sa.Column("category_id", sa.Integer(), nullable=True),
        sa.Column("unit", sa.Text(), nullable=False),
        sa.Column("track_stock", sa.Integer(), server_default="1", nullable=False),
        sa.Column("current_stock", sa.Float(), server_default="0", nullable=False),
        sa.Column("purchase_price", sa.Float(), server_default="0", nullable=False),
        sa.Column("sale_price", sa.Float(), nullable=True),
        sa.Column("min_stock", sa.Float(), server_default="0", nullable=False),
        sa.Column("notes", sa.Text(), server_default="", nullable=False),
        sa.Column("is_active", sa.Integer(), server_default="1", nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "item_type IN ('ingredient', 'consumable', 'resale', 'utility')",
            name=op.f("ck_items_item_type"),
        ),
        sa.CheckConstraint("track_stock IN (0, 1)", name=op.f("ck_items_track_stock")),
        sa.CheckConstraint("purchase_price >= 0", name=op.f("ck_items_purchase_price")),
        sa.CheckConstraint(
            "sale_price IS NULL OR sale_price >= 0", name=op.f("ck_items_sale_price")
        ),
        sa.CheckConstraint("min_stock >= 0", name=op.f("ck_items_min_stock")),
        sa.CheckConstraint("is_active IN (0, 1)", name=op.f("ck_items_is_active")),
        sa.ForeignKeyConstraint(
            ["category_id"],
            ["categories.id"],
            name=op.f("fk_items_category_id_categories"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_items")),
        sa.UniqueConstraint("name", name=op.f("uq_items_name")),
    )
    op.create_index("idx_items_type", "items", ["item_type"], unique=False)
    op.create_index("idx_items_category", "items", ["category_id"], unique=False)

    op.create_table(
        "item_packages",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("item_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=80, collation="NOCASE"), nullable=False),
        sa.Column("quantity_in_base", sa.Float(), nullable=False),
        sa.Column("notes", sa.Text(), server_default="", nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint("quantity_in_base > 0", name=op.f("ck_item_packages_quantity_in_base")),
        sa.ForeignKeyConstraint(
            ["item_id"],
            ["items.id"],
            name=op.f("fk_item_packages_item_id_items"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_item_packages")),
        sa.UniqueConstraint("item_id", "name", name="uq_item_package_name"),
    )
    op.create_index("idx_item_packages_item", "item_packages", ["item_id"], unique=False)

    op.create_table(
        "recipes",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=120, collation="NOCASE"), nullable=False),
        sa.Column("category_id", sa.Integer(), nullable=True),
        sa.Column("sale_price", sa.Float(), server_default="0", nullable=False),
        sa.Column("notes", sa.Text(), server_default="", nullable=False),
        sa.Column("is_active", sa.Integer(), server_default="1", nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint("sale_price >= 0", name=op.f("ck_recipes_sale_price")),
        sa.CheckConstraint("is_active IN (0, 1)", name=op.f("ck_recipes_is_active")),
        sa.ForeignKeyConstraint(
            ["category_id"],
            ["categories.id"],
            name=op.f("fk_recipes_category_id_categories"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_recipes")),
        sa.UniqueConstraint("name", name=op.f("uq_recipes_name")),
    )
    op.create_index("idx_recipes_category", "recipes", ["category_id"], unique=False)

    op.create_table(
        "recipe_ingredients",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("recipe_id", sa.Integer(), nullable=False),
        sa.Column("item_id", sa.Integer(), nullable=False),
        sa.Column("quantity", sa.Float(), nullable=False),
        sa.CheckConstraint("quantity > 0", name=op.f("ck_recipe_ingredients_quantity")),
        sa.ForeignKeyConstraint(
            ["item_id"],
            ["items.id"],
            name=op.f("fk_recipe_ingredients_item_id_items"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["recipe_id"],
            ["recipes.id"],
            name=op.f("fk_recipe_ingredients_recipe_id_recipes"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_recipe_ingredients")),
        sa.UniqueConstraint("recipe_id", "item_id", name="uq_recipe_ingredient"),
    )
    op.create_index(
        "idx_recipe_ingredients_recipe", "recipe_ingredients", ["recipe_id"], unique=False
    )
    op.create_index(
        "idx_recipe_ingredients_item", "recipe_ingredients", ["item_id"], unique=False
    )

    op.create_table(
        "stock_movements",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("item_id", sa.Integer(), nullable=False),
        sa.Column("movement_type", sa.Text(), nullable=False),
        sa.Column("quantity_delta", sa.Float(), nullable=False),
        sa.Column("unit_cost", sa.Float(), server_default="0", nullable=False),
        sa.Column("total_cost", sa.Float(), server_default="0", nullable=False),
        sa.Column("sale_price_snapshot", sa.Float(), nullable=True),
        sa.Column("package_id", sa.Integer(), nullable=True),
        sa.Column("package_name_snapshot", sa.Text(), nullable=True),
        sa.Column("package_quantity", sa.Float(), nullable=True),
        sa.Column("package_size_snapshot", sa.Float(), nullable=True),
        sa.Column("reference_type", sa.Text(), nullable=True),
        sa.Column("reference_id", sa.Integer(), nullable=True),
        sa.Column("reason", sa.Text(), server_default="", nullable=False),
        sa.Column("is_reversed", sa.Integer(), server_default="0", nullable=False),
        sa.Column("occurred_at", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "movement_type IN ('receipt', 'sale', 'writeoff', 'inventory_adjust', 'reversal')",
            name=op.f("ck_stock_movements_movement_type"),
        ),
        sa.CheckConstraint("unit_cost >= 0", name=op.f("ck_stock_movements_unit_cost")),
        sa.CheckConstraint("total_cost >= 0", name=op.f("ck_stock_movements_total_cost")),
        sa.CheckConstraint(
            "sale_price_snapshot IS NULL OR sale_price_snapshot >= 0",
            name=op.f("ck_stock_movements_sale_price_snapshot"),
        ),
        sa.CheckConstraint(
            "is_reversed IN (0, 1)", name=op.f("ck_stock_movements_is_reversed")
        ),
        sa.ForeignKeyConstraint(
            ["item_id"],
            ["items.id"],
            name=op.f("fk_stock_movements_item_id_items"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["package_id"],
            ["item_packages.id"],
            name=op.f("fk_stock_movements_package_id_item_packages"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_stock_movements")),
    )
    op.create_index("idx_stock_movements_item", "stock_movements", ["item_id"], unique=False)
    op.create_index(
        "idx_stock_movements_type_date",
        "stock_movements",
        ["movement_type", "occurred_at"],
        unique=False,
    )
    op.create_index(
        "idx_stock_movements_ref",
        "stock_movements",
        ["reference_type", "reference_id"],
        unique=False,
    )

    op.create_table(
        "pos_name_mappings",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("pos_name", sa.String(length=200, collation="NOCASE"), nullable=False),
        sa.Column("target_type", sa.Text(), nullable=False),
        sa.Column("target_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "target_type IN ('recipe', 'item')",
            name=op.f("ck_pos_name_mappings_target_type"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pos_name_mappings")),
        sa.UniqueConstraint("pos_name", name=op.f("uq_pos_name_mappings_pos_name")),
    )

    op.create_table(
        "sales_batches",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("source_filename", sa.Text(), server_default="", nullable=False),
        sa.Column("occurred_at", sa.Text(), nullable=False),
        sa.Column("date_from", sa.Text(), nullable=True),
        sa.Column("date_to", sa.Text(), nullable=True),
        sa.Column("receipt_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("total_revenue", sa.Float(), server_default="0", nullable=False),
        sa.Column("total_cogs", sa.Float(), server_default="0", nullable=False),
        sa.Column("note", sa.Text(), server_default="", nullable=False),
        sa.Column("is_reversed", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "source IN ('excel', 'manual')", name=op.f("ck_sales_batches_source")
        ),
        sa.CheckConstraint(
            "is_reversed IN (0, 1)", name=op.f("ck_sales_batches_is_reversed")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sales_batches")),
    )
    op.create_index("idx_sales_batches_date", "sales_batches", ["occurred_at"], unique=False)

    op.create_table(
        "sales_lines",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("batch_id", sa.Integer(), nullable=False),
        sa.Column("pos_name", sa.Text(), nullable=False),
        sa.Column("target_type", sa.Text(), nullable=True),
        sa.Column("target_id", sa.Integer(), nullable=True),
        sa.Column("target_name", sa.Text(), server_default="", nullable=False),
        sa.Column("quantity", sa.Float(), nullable=False),
        sa.Column("unit_price", sa.Float(), nullable=False),
        sa.Column("line_total", sa.Float(), nullable=False),
        sa.Column("unit_cogs", sa.Float(), server_default="0", nullable=False),
        sa.Column("total_cogs", sa.Float(), server_default="0", nullable=False),
        sa.CheckConstraint(
            "target_type IS NULL OR target_type IN ('recipe', 'item')",
            name=op.f("ck_sales_lines_target_type"),
        ),
        sa.CheckConstraint("quantity > 0", name=op.f("ck_sales_lines_quantity")),
        sa.CheckConstraint("unit_price >= 0", name=op.f("ck_sales_lines_unit_price")),
        sa.CheckConstraint("line_total >= 0", name=op.f("ck_sales_lines_line_total")),
        sa.ForeignKeyConstraint(
            ["batch_id"],
            ["sales_batches.id"],
            name=op.f("fk_sales_lines_batch_id_sales_batches"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sales_lines")),
    )
    op.create_index("idx_sales_lines_batch", "sales_lines", ["batch_id"], unique=False)

    op.create_table(
        "imported_fiscal_receipts",
        sa.Column("num_fiscal", sa.Text(), nullable=False),
        sa.Column("batch_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["batch_id"],
            ["sales_batches.id"],
            name=op.f("fk_imported_fiscal_receipts_batch_id_sales_batches"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("num_fiscal", name=op.f("pk_imported_fiscal_receipts")),
    )

    op.create_table(
        "stocktakes",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("counted_at", sa.Text(), nullable=False),
        sa.Column("note", sa.Text(), server_default="", nullable=False),
        sa.Column("shortage_value", sa.Float(), server_default="0", nullable=False),
        sa.Column("surplus_value", sa.Float(), server_default="0", nullable=False),
        sa.Column("net_diff_value", sa.Float(), server_default="0", nullable=False),
        sa.Column("is_reversed", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint("is_reversed IN (0, 1)", name=op.f("ck_stocktakes_is_reversed")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_stocktakes")),
    )
    op.create_index("idx_stocktakes_date", "stocktakes", ["counted_at"], unique=False)

    op.create_table(
        "stocktake_lines",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("stocktake_id", sa.Integer(), nullable=False),
        sa.Column("item_id", sa.Integer(), nullable=False),
        sa.Column("item_name", sa.Text(), nullable=False),
        sa.Column("item_unit", sa.Text(), nullable=False),
        sa.Column("expected_qty", sa.Float(), nullable=False),
        sa.Column("actual_qty", sa.Float(), nullable=False),
        sa.Column("diff_qty", sa.Float(), nullable=False),
        sa.Column("unit_cost", sa.Float(), server_default="0", nullable=False),
        sa.Column("diff_value", sa.Float(), server_default="0", nullable=False),
        sa.Column("count_breakdown", sa.Text(), server_default="", nullable=False),
        sa.ForeignKeyConstraint(
            ["item_id"],
            ["items.id"],
            name=op.f("fk_stocktake_lines_item_id_items"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["stocktake_id"],
            ["stocktakes.id"],
            name=op.f("fk_stocktake_lines_stocktake_id_stocktakes"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_stocktake_lines")),
    )
    op.create_index("idx_stocktake_lines_st", "stocktake_lines", ["stocktake_id"], unique=False)

    op.create_table(
        "daily_revenues",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("revenue_date", sa.Text(), nullable=False),
        sa.Column("cash_amount", sa.Float(), server_default="0", nullable=False),
        sa.Column("card_amount", sa.Float(), server_default="0", nullable=False),
        sa.Column("total_amount", sa.Float(), server_default="0", nullable=False),
        sa.Column("receipts_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("note", sa.Text(), server_default="", nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint("cash_amount >= 0", name=op.f("ck_daily_revenues_cash_amount")),
        sa.CheckConstraint("card_amount >= 0", name=op.f("ck_daily_revenues_card_amount")),
        sa.CheckConstraint("total_amount >= 0", name=op.f("ck_daily_revenues_total_amount")),
        sa.CheckConstraint(
            "receipts_count >= 0", name=op.f("ck_daily_revenues_receipts_count")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_daily_revenues")),
        sa.UniqueConstraint("revenue_date", name=op.f("uq_daily_revenues_revenue_date")),
    )
    op.create_index("idx_daily_revenues_date", "daily_revenues", ["revenue_date"], unique=False)

    op.create_table(
        "operating_expenses",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("expense_date", sa.Text(), nullable=False),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("amount", sa.Float(), nullable=False),
        sa.Column("note", sa.Text(), server_default="", nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "category IN ('recurring', 'purchases', 'one_off')",
            name=op.f("ck_operating_expenses_category"),
        ),
        sa.CheckConstraint("amount >= 0", name=op.f("ck_operating_expenses_amount")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_operating_expenses")),
    )
    op.create_index(
        "idx_operating_expenses_date", "operating_expenses", ["expense_date"], unique=False
    )


def downgrade() -> None:
    op.drop_index("idx_operating_expenses_date", table_name="operating_expenses")
    op.drop_table("operating_expenses")
    op.drop_index("idx_daily_revenues_date", table_name="daily_revenues")
    op.drop_table("daily_revenues")
    op.drop_index("idx_stocktake_lines_st", table_name="stocktake_lines")
    op.drop_table("stocktake_lines")
    op.drop_index("idx_stocktakes_date", table_name="stocktakes")
    op.drop_table("stocktakes")
    op.drop_table("imported_fiscal_receipts")
    op.drop_index("idx_sales_lines_batch", table_name="sales_lines")
    op.drop_table("sales_lines")
    op.drop_index("idx_sales_batches_date", table_name="sales_batches")
    op.drop_table("sales_batches")
    op.drop_table("pos_name_mappings")
    op.drop_index("idx_stock_movements_ref", table_name="stock_movements")
    op.drop_index("idx_stock_movements_type_date", table_name="stock_movements")
    op.drop_index("idx_stock_movements_item", table_name="stock_movements")
    op.drop_table("stock_movements")
    op.drop_index("idx_recipe_ingredients_item", table_name="recipe_ingredients")
    op.drop_index("idx_recipe_ingredients_recipe", table_name="recipe_ingredients")
    op.drop_table("recipe_ingredients")
    op.drop_index("idx_recipes_category", table_name="recipes")
    op.drop_table("recipes")
    op.drop_index("idx_item_packages_item", table_name="item_packages")
    op.drop_table("item_packages")
    op.drop_index("idx_items_category", table_name="items")
    op.drop_index("idx_items_type", table_name="items")
    op.drop_table("items")
    op.drop_table("categories")
    op.drop_table("app_settings")
