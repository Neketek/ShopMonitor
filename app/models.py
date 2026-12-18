"""SQLAlchemy 2.0 declarative schema models (single source of truth for Alembic)."""

from __future__ import annotations

from sqlalchemy import (
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class AppSetting(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)


class CategoryModel(Base):
    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(80, collation="NOCASE"), nullable=False, unique=True)
    notes: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class SupplierModel(Base):
    __tablename__ = "suppliers"
    __table_args__ = ({"sqlite_autoincrement": True},)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120, collation="NOCASE"), nullable=False, unique=True)
    contact: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    notes: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class ItemModel(Base):
    __tablename__ = "items"
    __table_args__ = (
        CheckConstraint(
            "item_type IN ('ingredient', 'consumable', 'resale', 'utility')",
            name="item_type",
        ),
        CheckConstraint("track_stock IN (0, 1)", name="track_stock"),
        CheckConstraint("purchase_price >= 0", name="purchase_price"),
        CheckConstraint("sale_price IS NULL OR sale_price >= 0", name="sale_price"),
        CheckConstraint("min_stock >= 0", name="min_stock"),
        CheckConstraint("is_active IN (0, 1)", name="is_active"),
        CheckConstraint(
            "(item_type = 'utility' AND track_stock = 0 AND current_stock = 0 AND min_stock = 0) "
            "OR (item_type != 'utility' AND track_stock = 1)",
            name="utility_track_stock",
        ),
        Index("idx_items_type", "item_type"),
        Index("idx_items_category", "category_id"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120, collation="NOCASE"), nullable=False, unique=True)
    item_type: Mapped[str] = mapped_column(Text, nullable=False)
    category_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("categories.id", ondelete="SET NULL"), nullable=True
    )
    unit: Mapped[str] = mapped_column(Text, nullable=False)
    track_stock: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    current_stock: Mapped[float] = mapped_column(Float, nullable=False, server_default="0")
    purchase_price: Mapped[float] = mapped_column(Float, nullable=False, server_default="0")
    sale_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    manual_purchase_price_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    manual_sale_price_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    min_stock: Mapped[float] = mapped_column(Float, nullable=False, server_default="0")
    notes: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    is_active: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class ItemPackageModel(Base):
    __tablename__ = "item_packages"
    __table_args__ = (
        CheckConstraint("quantity_in_base > 0", name="quantity_in_base"),
        UniqueConstraint("item_id", "name", name="uq_item_package_name"),
        Index("idx_item_packages_item", "item_id"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    item_id: Mapped[int] = mapped_column(Integer, ForeignKey("items.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(80, collation="NOCASE"), nullable=False)
    quantity_in_base: Mapped[float] = mapped_column(Float, nullable=False)
    notes: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class RecipeModel(Base):
    __tablename__ = "recipes"
    __table_args__ = (
        CheckConstraint("sale_price >= 0", name="sale_price"),
        CheckConstraint("is_active IN (0, 1)", name="is_active"),
        Index("idx_recipes_category", "category_id"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120, collation="NOCASE"), nullable=False, unique=True)
    category_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("categories.id", ondelete="SET NULL"), nullable=True
    )
    sale_price: Mapped[float] = mapped_column(Float, nullable=False, server_default="0")
    notes: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    is_active: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class RecipeIngredientModel(Base):
    __tablename__ = "recipe_ingredients"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="quantity"),
        UniqueConstraint("recipe_id", "item_id", name="uq_recipe_ingredient"),
        Index("idx_recipe_ingredients_recipe", "recipe_id"),
        Index("idx_recipe_ingredients_item", "item_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    recipe_id: Mapped[int] = mapped_column(Integer, ForeignKey("recipes.id", ondelete="CASCADE"), nullable=False)
    item_id: Mapped[int] = mapped_column(Integer, ForeignKey("items.id", ondelete="RESTRICT"), nullable=False)
    quantity: Mapped[float] = mapped_column(Float, nullable=False)


class StockMovementModel(Base):
    __tablename__ = "stock_movements"
    __table_args__ = (
        CheckConstraint(
            "movement_type IN ('receipt', 'sale', 'writeoff', 'inventory_adjust', 'reversal')",
            name="movement_type",
        ),
        CheckConstraint("unit_cost >= 0", name="unit_cost"),
        CheckConstraint("total_cost >= 0", name="total_cost"),
        CheckConstraint("previous_unit_cost IS NULL OR previous_unit_cost >= 0", name="previous_unit_cost"),
        CheckConstraint("quantity_delta != 0", name="quantity_delta_nonzero"),
        CheckConstraint(
            "sale_price_snapshot IS NULL OR sale_price_snapshot >= 0",
            name="sale_price_snapshot",
        ),
        CheckConstraint(
            "previous_sale_price IS NULL OR previous_sale_price >= 0",
            name="previous_sale_price",
        ),
        CheckConstraint("sale_price_applied IN (0, 1)", name="sale_price_applied"),
        CheckConstraint("package_quantity IS NULL OR package_quantity > 0", name="package_quantity"),
        CheckConstraint("package_size_snapshot IS NULL OR package_size_snapshot > 0", name="package_size_snapshot"),
        CheckConstraint(
            "reference_type IS NULL OR reference_type IN "
            "('initial', 'receipt', 'writeoff', 'manual_edit', 'sale_batch', 'stocktake')",
            name="reference_type",
        ),
        CheckConstraint(
            "movement_type != 'reversal' OR "
            "(is_reversed = 0 AND reference_type IS NOT NULL AND reference_id IS NOT NULL)",
            name="reversal_invariants",
        ),
        CheckConstraint("is_reversed IN (0, 1)", name="is_reversed"),
        Index("idx_stock_movements_item", "item_id"),
        Index("idx_stock_movements_type_date", "movement_type", "occurred_at"),
        Index("idx_stock_movements_ref", "reference_type", "reference_id"),
        Index("idx_stock_movements_supplier", "supplier_id"),
        Index("idx_stock_movements_package", "package_id"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    item_id: Mapped[int] = mapped_column(Integer, ForeignKey("items.id", ondelete="RESTRICT"), nullable=False)
    movement_type: Mapped[str] = mapped_column(Text, nullable=False)
    quantity_delta: Mapped[float] = mapped_column(Float, nullable=False)
    unit_cost: Mapped[float] = mapped_column(Float, nullable=False, server_default="0")
    total_cost: Mapped[float] = mapped_column(Float, nullable=False, server_default="0")
    previous_unit_cost: Mapped[float | None] = mapped_column(Float, nullable=True)
    sale_price_snapshot: Mapped[float | None] = mapped_column(Float, nullable=True)
    previous_sale_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    sale_price_applied: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    package_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("item_packages.id", ondelete="SET NULL"), nullable=True
    )
    package_name_snapshot: Mapped[str | None] = mapped_column(Text, nullable=True)
    package_quantity: Mapped[float | None] = mapped_column(Float, nullable=True)
    package_size_snapshot: Mapped[float | None] = mapped_column(Float, nullable=True)
    supplier_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("suppliers.id", ondelete="SET NULL"), nullable=True
    )
    supplier_name_snapshot: Mapped[str | None] = mapped_column(Text, nullable=True)
    reference_type: Mapped[str | None] = mapped_column(Text, nullable=True)
    reference_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    is_reversed: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    occurred_at: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)


class PosNameMappingModel(Base):
    __tablename__ = "pos_name_mappings"
    __table_args__ = (
        CheckConstraint("target_type IN ('recipe', 'item')", name="target_type"),
        Index("idx_pos_mappings_target", "target_type", "target_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    pos_name: Mapped[str] = mapped_column(String(200, collation="NOCASE"), nullable=False, unique=True)
    target_type: Mapped[str] = mapped_column(Text, nullable=False)
    target_id: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)


class SalesBatchModel(Base):
    __tablename__ = "sales_batches"
    __table_args__ = (
        CheckConstraint("source IN ('excel', 'manual')", name="source"),
        CheckConstraint("receipt_count >= 0", name="receipt_count"),
        CheckConstraint("total_revenue >= 0", name="total_revenue"),
        CheckConstraint("total_cogs >= 0", name="total_cogs"),
        CheckConstraint("date_from IS NULL OR date_to IS NULL OR date_from <= date_to", name="date_range"),
        CheckConstraint("is_reversed IN (0, 1)", name="is_reversed"),
        Index("idx_sales_batches_date", "occurred_at"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    source_filename: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    occurred_at: Mapped[str] = mapped_column(Text, nullable=False)
    date_from: Mapped[str | None] = mapped_column(Text, nullable=True)
    date_to: Mapped[str | None] = mapped_column(Text, nullable=True)
    receipt_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    total_revenue: Mapped[float] = mapped_column(Float, nullable=False, server_default="0")
    total_cogs: Mapped[float] = mapped_column(Float, nullable=False, server_default="0")
    note: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    is_reversed: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    reversed_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)


class SalesLineModel(Base):
    __tablename__ = "sales_lines"
    __table_args__ = (
        CheckConstraint(
            "target_type IS NULL OR target_type IN ('recipe', 'item')",
            name="target_type",
        ),
        CheckConstraint(
            "(target_type IS NULL AND target_id IS NULL) OR (target_type IS NOT NULL AND target_id IS NOT NULL)",
            name="target_pair",
        ),
        CheckConstraint("quantity > 0", name="quantity"),
        CheckConstraint("unit_price >= 0", name="unit_price"),
        CheckConstraint("line_total >= 0", name="line_total"),
        CheckConstraint("unit_cogs >= 0", name="unit_cogs"),
        CheckConstraint("total_cogs >= 0", name="total_cogs"),
        Index("idx_sales_lines_batch", "batch_id"),
        Index("idx_sales_lines_target", "target_type", "target_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[int] = mapped_column(Integer, ForeignKey("sales_batches.id", ondelete="CASCADE"), nullable=False)
    pos_name: Mapped[str] = mapped_column(Text, nullable=False)
    target_type: Mapped[str | None] = mapped_column(Text, nullable=True)
    target_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    target_name: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    quantity: Mapped[float] = mapped_column(Float, nullable=False)
    unit_price: Mapped[float] = mapped_column(Float, nullable=False)
    line_total: Mapped[float] = mapped_column(Float, nullable=False)
    unit_cogs: Mapped[float] = mapped_column(Float, nullable=False, server_default="0")
    total_cogs: Mapped[float] = mapped_column(Float, nullable=False, server_default="0")


class ImportedFiscalReceiptModel(Base):
    __tablename__ = "imported_fiscal_receipts"
    __table_args__ = (Index("idx_imported_fiscal_batch", "batch_id"),)

    num_fiscal: Mapped[str] = mapped_column(Text, primary_key=True)
    batch_id: Mapped[int] = mapped_column(Integer, ForeignKey("sales_batches.id", ondelete="CASCADE"), primary_key=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)


class StocktakeModel(Base):
    __tablename__ = "stocktakes"
    __table_args__ = (
        CheckConstraint("shortage_value >= 0", name="shortage_value"),
        CheckConstraint("surplus_value >= 0", name="surplus_value"),
        CheckConstraint("is_reversed IN (0, 1)", name="is_reversed"),
        Index("idx_stocktakes_date", "counted_at"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    counted_at: Mapped[str] = mapped_column(Text, nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    shortage_value: Mapped[float] = mapped_column(Float, nullable=False, server_default="0")
    surplus_value: Mapped[float] = mapped_column(Float, nullable=False, server_default="0")
    net_diff_value: Mapped[float] = mapped_column(Float, nullable=False, server_default="0")
    is_reversed: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    reversed_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)


class StocktakeLineModel(Base):
    __tablename__ = "stocktake_lines"
    __table_args__ = (
        UniqueConstraint("stocktake_id", "item_id", name="uq_stocktake_line_item"),
        CheckConstraint("actual_qty >= 0", name="actual_qty"),
        CheckConstraint("unit_cost >= 0", name="unit_cost"),
        Index("idx_stocktake_lines_st", "stocktake_id"),
        Index("idx_stocktake_lines_item", "item_id", "stocktake_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    stocktake_id: Mapped[int] = mapped_column(Integer, ForeignKey("stocktakes.id", ondelete="CASCADE"), nullable=False)
    item_id: Mapped[int] = mapped_column(Integer, ForeignKey("items.id", ondelete="RESTRICT"), nullable=False)
    item_name: Mapped[str] = mapped_column(Text, nullable=False)
    item_unit: Mapped[str] = mapped_column(Text, nullable=False)
    expected_qty: Mapped[float] = mapped_column(Float, nullable=False)
    actual_qty: Mapped[float] = mapped_column(Float, nullable=False)
    diff_qty: Mapped[float] = mapped_column(Float, nullable=False)
    unit_cost: Mapped[float] = mapped_column(Float, nullable=False, server_default="0")
    diff_value: Mapped[float] = mapped_column(Float, nullable=False, server_default="0")
    count_breakdown: Mapped[str] = mapped_column(Text, nullable=False, server_default="")


class DailyRevenueModel(Base):
    __tablename__ = "daily_revenues"
    __table_args__ = (
        CheckConstraint("cash_amount >= 0", name="cash_amount"),
        CheckConstraint("card_amount >= 0", name="card_amount"),
        CheckConstraint("total_amount >= 0", name="total_amount"),
        CheckConstraint("receipts_count >= 0", name="receipts_count"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    revenue_date: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    cash_amount: Mapped[float] = mapped_column(Float, nullable=False, server_default="0")
    card_amount: Mapped[float] = mapped_column(Float, nullable=False, server_default="0")
    total_amount: Mapped[float] = mapped_column(Float, nullable=False, server_default="0")
    receipts_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    note: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class OperatingExpenseModel(Base):
    __tablename__ = "operating_expenses"
    __table_args__ = (
        CheckConstraint(
            "category IN ('recurring', 'purchases', 'one_off')",
            name="category",
        ),
        CheckConstraint("amount >= 0", name="amount"),
        Index("idx_operating_expenses_date", "expense_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    expense_date: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    amount: Mapped[float] = mapped_column(Float, nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)
