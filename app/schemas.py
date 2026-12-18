from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

ItemType = Literal["ingredient", "consumable", "resale", "utility"]
CurrencyPosition = Literal["prefix", "suffix"]
LanguageCode = Literal["uk", "en"]
TargetType = Literal["recipe", "item"]
ExpenseCategory = Literal["recurring", "purchases", "one_off"]
SortDir = Literal["asc", "desc"]


class PaginatedResponse[T](BaseModel):
    items: list[T]
    total: int
    page: int
    page_size: int
    total_pages: int


# Safe finite numeric bounds — prevent float overflow to Infinity, float64 ULP > 0.0001 drift, and SQLite int overflow
MAX_SAFE_FLOAT = 1e12
MAX_SAFE_QTY = 1e9
MAX_SQLITE_INT = (1 << 63) - 1

FiniteFloat = Annotated[float, Field(ge=-MAX_SAFE_FLOAT, le=MAX_SAFE_FLOAT, allow_inf_nan=False)]
NonNegFloat = Annotated[float, Field(ge=0.0, le=MAX_SAFE_FLOAT, allow_inf_nan=False)]
PosFloat = Annotated[float, Field(gt=0.0, le=MAX_SAFE_FLOAT, allow_inf_nan=False)]
NonNegQty = Annotated[float, Field(ge=0.0, le=MAX_SAFE_QTY, allow_inf_nan=False)]
PosQty = Annotated[float, Field(gt=0.0, le=MAX_SAFE_QTY, allow_inf_nan=False)]
PosInt = Annotated[int, Field(gt=0, le=MAX_SQLITE_INT)]
NonNegInt = Annotated[int, Field(ge=0, le=MAX_SQLITE_INT)]


def _strip_non_empty(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("Must not be blank")
    return cleaned


def _strip_optional_non_empty(value: str | None) -> str | None:
    if value is None:
        return None
    return _strip_non_empty(value)


def _validate_iso_date(value: str) -> str:
    cleaned = value.strip()
    try:
        parsed = date.fromisoformat(cleaned)
    except ValueError as exc:
        raise ValueError("Must be a valid calendar date (YYYY-MM-DD)") from exc
    if parsed.year < 1971 or parsed.year > 2998:
        raise ValueError("Date must be between 1971-01-01 and 2998-12-31")
    return parsed.isoformat()


def _validate_optional_iso_date(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    return _validate_iso_date(value)


def _validate_optional_iso_datetime(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    cleaned = value.strip()
    # Reject compact non-hyphenated inputs like "20200101" that break lexicographical queries
    if len(cleaned) < 10 or cleaned[4] != "-" or cleaned[7] != "-":
        raise ValueError("Must be a valid ISO date/time")
    normalized = cleaned[:-1] + "+00:00" if cleaned.endswith(("Z", "z")) else cleaned
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise ValueError("Must be a valid ISO date/time") from exc
    if parsed.year < 1971 or parsed.year > 2998:
        raise ValueError("Date/time must be between 1971 and 2998")
    try:
        if parsed.tzinfo is None:
            parsed = parsed.astimezone()
        return parsed.astimezone(UTC).isoformat(timespec="microseconds")
    except (OSError, OverflowError) as exc:
        raise ValueError("Date/time is out of supported range") from exc


class AppSettingsResponse(BaseModel):
    currency_symbol: str
    currency_name: str
    currency_position: CurrencyPosition
    default_language: LanguageCode
    shop_name: str
    has_logo: bool = False
    logo_url: str | None = None


class AppSettingsUpdate(BaseModel):
    currency_symbol: str | None = Field(default=None, min_length=1, max_length=10)
    currency_name: str | None = Field(default=None, min_length=1, max_length=24)
    currency_position: CurrencyPosition | None = None
    default_language: LanguageCode | None = None
    shop_name: str | None = Field(default=None, min_length=1, max_length=80)

    @field_validator("currency_symbol", "currency_name", "shop_name")
    @classmethod
    def validate_non_blank(cls, v: str | None) -> str | None:
        return _strip_optional_non_empty(v)


class CategoryCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    notes: str = Field(default="", max_length=300)

    @field_validator("name")
    @classmethod
    def strip_name(cls, v: str) -> str:
        return _strip_non_empty(v)


class CategoryUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    notes: str | None = Field(default=None, max_length=300)

    @field_validator("name")
    @classmethod
    def strip_name(cls, v: str | None) -> str | None:
        return _strip_optional_non_empty(v)


class CategoryResponse(BaseModel):
    id: int
    name: str
    notes: str
    items_count: int = 0
    recipes_count: int = 0
    created_at: str
    updated_at: str


class SupplierCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    contact: str = Field(default="", max_length=120)
    notes: str = Field(default="", max_length=300)

    @field_validator("name")
    @classmethod
    def strip_name(cls, v: str) -> str:
        return _strip_non_empty(v)


class SupplierUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    contact: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=300)

    @field_validator("name")
    @classmethod
    def strip_name(cls, v: str | None) -> str | None:
        return _strip_optional_non_empty(v)


class SupplierResponse(BaseModel):
    id: int
    name: str
    contact: str
    notes: str
    receipts_count: int = 0
    created_at: str
    updated_at: str


class ItemCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    item_type: ItemType
    category_id: PosInt | None = None
    unit: str = Field(..., min_length=1, max_length=24)
    current_stock: NonNegQty = 0.0
    purchase_price: NonNegFloat = 0.0
    sale_price: NonNegFloat | None = None
    min_stock: NonNegQty = 0.0
    notes: str = Field(default="", max_length=500)

    @field_validator("name", "unit")
    @classmethod
    def strip_required(cls, v: str) -> str:
        return _strip_non_empty(v)


class ItemUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    item_type: ItemType | None = None
    category_id: PosInt | None = None
    clear_category: bool = False
    unit: str | None = Field(default=None, min_length=1, max_length=24)
    current_stock: NonNegQty | None = None
    purchase_price: NonNegFloat | None = None
    sale_price: NonNegFloat | None = None
    clear_sale_price: bool = False
    min_stock: NonNegQty | None = None
    notes: str | None = Field(default=None, max_length=500)
    is_active: bool | None = None

    @field_validator("name", "unit")
    @classmethod
    def strip_optional(cls, v: str | None) -> str | None:
        return _strip_optional_non_empty(v)


class ItemPackageSummary(BaseModel):
    id: int
    item_id: int
    name: str
    quantity_in_base: float
    notes: str = ""


class ItemPackageCreate(BaseModel):
    item_id: PosInt
    name: str = Field(..., min_length=1, max_length=80)
    quantity_in_base: PosQty
    notes: str = Field(default="", max_length=300)

    @field_validator("name")
    @classmethod
    def strip_name(cls, v: str) -> str:
        return _strip_non_empty(v)


class ItemPackageUpdate(BaseModel):
    item_id: PosInt | None = None
    name: str | None = Field(default=None, min_length=1, max_length=80)
    quantity_in_base: PosQty | None = None
    notes: str | None = Field(default=None, max_length=300)

    @field_validator("name")
    @classmethod
    def strip_name(cls, v: str | None) -> str | None:
        return _strip_optional_non_empty(v)


class ItemPackageResponse(BaseModel):
    id: int
    item_id: int
    item_name: str
    item_unit: str
    item_type: ItemType
    name: str
    quantity_in_base: float
    notes: str
    created_at: str
    updated_at: str


class ItemResponse(BaseModel):
    id: int
    name: str
    item_type: ItemType
    category_id: int | None = None
    category_name: str = ""
    unit: str
    track_stock: bool
    current_stock: float
    purchase_price: float
    sale_price: float | None
    stock_value: float
    margin: float | None
    margin_percent: float | None
    min_stock: float
    is_low_stock: bool
    notes: str
    is_active: bool
    used_in_recipes: int = 0
    packages: list[ItemPackageSummary] = Field(default_factory=list)
    created_at: str
    updated_at: str


class RecipeIngredientInput(BaseModel):
    item_id: PosInt
    quantity: PosQty


class RecipeCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    category_id: PosInt | None = None
    sale_price: NonNegFloat = 0.0
    notes: str = Field(default="", max_length=500)
    ingredients: list[RecipeIngredientInput] = Field(default_factory=list, max_length=200)

    @field_validator("name")
    @classmethod
    def strip_name(cls, v: str) -> str:
        return _strip_non_empty(v)


class RecipeUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    category_id: PosInt | None = None
    clear_category: bool = False
    sale_price: NonNegFloat | None = None
    notes: str | None = Field(default=None, max_length=500)
    is_active: bool | None = None
    ingredients: list[RecipeIngredientInput] | None = Field(default=None, max_length=200)

    @field_validator("name")
    @classmethod
    def strip_name(cls, v: str | None) -> str | None:
        return _strip_optional_non_empty(v)


class RecipeIngredientResponse(BaseModel):
    item_id: int
    item_name: str
    item_type: ItemType
    unit: str
    quantity: float
    unit_cost: float
    line_cost: float


class RecipeResponse(BaseModel):
    id: int
    name: str
    category_id: int | None = None
    category_name: str = ""
    sale_price: float
    cost_price: float
    margin: float
    margin_percent: float | None
    notes: str
    is_active: bool
    ingredients: list[RecipeIngredientResponse]
    created_at: str
    updated_at: str


class StockReceiptLineInput(BaseModel):
    item_id: PosInt
    quantity: PosQty
    package_id: PosInt | None = None
    unit_cost: NonNegFloat | None = None
    total_cost: NonNegFloat | None = None
    sale_price: NonNegFloat | None = None
    reason: str = Field(default="", max_length=255)


class StockReceiptBatchInput(BaseModel):
    occurred_at: str | None = None
    supplier_id: PosInt | None = None
    note: str = Field(default="", max_length=255)
    comment: str | None = Field(default=None, max_length=255)
    lines: list[StockReceiptLineInput] = Field(..., min_length=1, max_length=500)

    @field_validator("occurred_at")
    @classmethod
    def validate_occurred_at(cls, v: str | None) -> str | None:
        return _validate_optional_iso_datetime(v)


class StockMovementResponse(BaseModel):
    id: int
    item_id: int
    item_name: str
    item_unit: str
    movement_type: str
    quantity_delta: float
    unit_cost: float
    total_cost: float
    sale_price_snapshot: float | None
    package_id: int | None = None
    package_name_snapshot: str | None = None
    package_quantity: float | None = None
    package_size_snapshot: float | None = None
    supplier_id: int | None = None
    supplier_name: str | None = None
    reference_type: str | None = None
    reason: str
    is_reversed: bool
    reversed_at: str | None = None
    occurred_at: str
    created_at: str


class DashboardSummaryResponse(BaseModel):
    total_items: int
    tracked_items: int
    low_stock_items: int
    total_recipes: int
    total_inventory_value: float
    avg_recipe_margin_percent: float | None
    recent_receipts_count: int
    recent_receipts_total: float
    recent_sales_revenue: float = 0.0
    recent_sales_cogs: float = 0.0
    recent_writeoffs_total: float = 0.0


# --- Stage 2: Write-offs ---


class WriteoffLineInput(BaseModel):
    item_id: PosInt
    quantity: PosQty
    package_id: PosInt | None = None
    reason: str = Field(default="", max_length=300)


class WriteoffBatchInput(BaseModel):
    occurred_at: str | None = None
    reason: str = Field(default="", max_length=300)
    lines: list[WriteoffLineInput] = Field(..., min_length=1, max_length=500)

    @field_validator("occurred_at")
    @classmethod
    def validate_occurred_at(cls, v: str | None) -> str | None:
        return _validate_optional_iso_datetime(v)


# --- Stage 2: Sales & POS Excel Import ---


class PosNameMappingResponse(BaseModel):
    id: int
    pos_name: str
    target_type: TargetType
    target_id: int
    target_name: str
    created_at: str


class PosNameMappingUpsert(BaseModel):
    pos_name: str = Field(..., min_length=1, max_length=200)
    target_type: TargetType
    target_id: PosInt

    @field_validator("pos_name")
    @classmethod
    def strip_pos_name(cls, v: str) -> str:
        return _strip_non_empty(v)


class ParsedSalesRow(BaseModel):
    pos_name: str
    quantity: float
    unit_price: float
    line_total: float
    target_type: TargetType | None = None
    target_id: int | None = None
    target_name: str = ""
    match_source: Literal["mapping", "exact", "unmapped"] = "unmapped"


class PosRematchRequest(BaseModel):
    pos_names: list[str] = Field(default_factory=list, max_length=2000)


class PosRematchEntry(BaseModel):
    pos_name: str
    target_type: TargetType | None = None
    target_id: int | None = None
    target_name: str = ""
    match_source: Literal["mapping", "exact", "unmapped"] = "unmapped"


class ExcelImportPreviewResponse(BaseModel):
    filename: str
    format_detected: Literal["ua_prro", "generic"]
    total_rows_read: int
    skipped_rows: int
    refund_rows_skipped: int = 0
    date_min: str | None = None
    date_max: str | None = None
    available_dates: list[str] = Field(default_factory=list)
    receipt_count: int = 0
    fiscal_receipt_ids: list[str] = Field(default_factory=list)
    duplicate_receipt_count: int = 0
    total_revenue: float = 0.0
    rows: list[ParsedSalesRow] = Field(default_factory=list)


class SaleLineInput(BaseModel):
    pos_name: str = Field(..., min_length=1, max_length=200)
    quantity: PosQty
    unit_price: NonNegFloat
    line_total: NonNegFloat | None = None
    target_type: TargetType | None = None
    target_id: PosInt | None = None
    save_mapping: bool = True

    @field_validator("pos_name")
    @classmethod
    def strip_pos_name(cls, v: str) -> str:
        return _strip_non_empty(v)

    @model_validator(mode="after")
    def check_target_pair(self) -> SaleLineInput:
        if (self.target_type is None) != (self.target_id is None):
            raise ValueError("target_type and target_id must both be set or both omitted")
        return self


class SaleBatchCreateInput(BaseModel):
    source: Literal["excel", "manual"] = "manual"
    source_filename: str = Field(default="", max_length=255)
    occurred_at: str | None = None
    date_from: str | None = None
    date_to: str | None = None
    receipt_count: NonNegInt = 0
    fiscal_receipt_ids: list[Annotated[str, Field(max_length=120)]] = Field(default_factory=list, max_length=20000)
    allow_duplicate_receipts: bool = False
    note: str = Field(default="", max_length=400)
    lines: list[SaleLineInput] = Field(..., min_length=1, max_length=2000)

    @field_validator("occurred_at")
    @classmethod
    def validate_occurred_at(cls, v: str | None) -> str | None:
        return _validate_optional_iso_datetime(v)

    @field_validator("date_from", "date_to")
    @classmethod
    def validate_dates(cls, v: str | None) -> str | None:
        return _validate_optional_iso_date(v)

    @model_validator(mode="after")
    def check_date_range(self) -> SaleBatchCreateInput:
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValueError("date_from must not be after date_to")
        return self


class SaleLineResponse(BaseModel):
    id: int
    pos_name: str
    target_type: TargetType | None
    target_id: int | None
    target_name: str
    quantity: float
    unit_price: float
    line_total: float
    unit_cogs: float
    total_cogs: float


class SaleBatchResponse(BaseModel):
    id: int
    source: Literal["excel", "manual"]
    source_filename: str
    occurred_at: str
    date_from: str | None
    date_to: str | None
    receipt_count: int
    total_revenue: float
    total_cogs: float
    gross_profit: float
    note: str
    is_reversed: bool
    reversed_at: str | None = None
    lines_count: int
    unmapped_count: int
    lines: list[SaleLineResponse] = Field(default_factory=list)
    created_at: str


# --- Stage 3: Stocktake (Inventory Count) & Period Report ---


class StocktakePackageCountInput(BaseModel):
    package_id: PosInt
    quantity: NonNegQty


class StocktakePackageCountResponse(BaseModel):
    package_id: int | None = None
    package_name: str
    quantity: float
    quantity_in_base: float


class StocktakeLineInput(BaseModel):
    item_id: PosInt
    actual_qty: NonNegQty | None = None
    package_counts: list[StocktakePackageCountInput] = Field(default_factory=list, max_length=100)
    loose_qty: NonNegQty | None = None

    @model_validator(mode="after")
    def validate_count_provided(self) -> StocktakeLineInput:
        if self.actual_qty is None and not self.package_counts and self.loose_qty is None:
            raise ValueError("Provide actual_qty or package_counts / loose_qty")
        return self


class StocktakeCreateInput(BaseModel):
    counted_at: str | None = None
    note: str = Field(default="", max_length=400)
    lines: list[StocktakeLineInput] = Field(..., min_length=1, max_length=2000)

    @field_validator("counted_at")
    @classmethod
    def validate_counted_at(cls, v: str | None) -> str | None:
        return _validate_optional_iso_datetime(v)


class StocktakeLineResponse(BaseModel):
    id: int
    item_id: int
    item_name: str
    item_unit: str
    expected_qty: float
    actual_qty: float
    diff_qty: float
    unit_cost: float
    diff_value: float
    package_counts: list[StocktakePackageCountResponse] = Field(default_factory=list)
    loose_qty: float | None = None


class StocktakeResponse(BaseModel):
    id: int
    counted_at: str
    note: str
    shortage_value: float
    surplus_value: float
    net_diff_value: float
    items_counted: int
    discrepancies_count: int
    is_reversed: bool
    reversed_at: str | None = None
    lines: list[StocktakeLineResponse] = Field(default_factory=list)
    created_at: str


class PeriodInventoryReportResponse(BaseModel):
    date_from: str
    date_to: str
    sales_revenue: float
    daily_revenue_total: float
    sales_cogs: float
    writeoffs_value: float
    stocktake_shortage_value: float
    stocktake_surplus_value: float
    manual_adjustments_value: float = 0.0
    total_stock_out_value: float


# --- Stage 3: Finances (Daily Revenue & Operating Expenses) ---


class DailyRevenueUpsertInput(BaseModel):
    revenue_date: str
    cash_amount: NonNegFloat = 0.0
    card_amount: NonNegFloat = 0.0
    receipts_count: NonNegInt = 0
    note: str = Field(default="", max_length=300)
    overwrite: bool = False

    @field_validator("revenue_date")
    @classmethod
    def validate_revenue_date(cls, v: str) -> str:
        return _validate_iso_date(v)


class DailyRevenueUpdateInput(BaseModel):
    revenue_date: str | None = None
    cash_amount: NonNegFloat | None = None
    card_amount: NonNegFloat | None = None
    receipts_count: NonNegInt | None = None
    note: str | None = Field(default=None, max_length=300)

    @field_validator("revenue_date")
    @classmethod
    def validate_revenue_date(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return _validate_iso_date(v)


class DailyRevenueResponse(BaseModel):
    id: int
    revenue_date: str
    cash_amount: float
    card_amount: float
    total_amount: float
    receipts_count: int
    avg_receipt: float | None
    note: str
    created_at: str
    updated_at: str


class OperatingExpenseCreateInput(BaseModel):
    expense_date: str
    category: ExpenseCategory
    title: str = Field(..., min_length=1, max_length=160)
    amount: PosFloat
    note: str = Field(default="", max_length=400)

    @field_validator("expense_date")
    @classmethod
    def validate_expense_date(cls, v: str) -> str:
        return _validate_iso_date(v)

    @field_validator("title")
    @classmethod
    def strip_title(cls, v: str) -> str:
        return _strip_non_empty(v)


class OperatingExpenseUpdateInput(BaseModel):
    expense_date: str | None = None
    category: ExpenseCategory | None = None
    title: str | None = Field(default=None, min_length=1, max_length=160)
    amount: PosFloat | None = None
    note: str | None = Field(default=None, max_length=400)

    @field_validator("expense_date")
    @classmethod
    def validate_expense_date(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return _validate_iso_date(v)

    @field_validator("title")
    @classmethod
    def strip_optional_title(cls, v: str | None) -> str | None:
        return _strip_optional_non_empty(v)


class OperatingExpenseResponse(BaseModel):
    id: int
    expense_date: str
    category: ExpenseCategory
    title: str
    amount: float
    note: str
    created_at: str
    updated_at: str


class FinanceSummaryResponse(BaseModel):
    date_from: str
    date_to: str
    cash_revenue: float
    card_revenue: float
    total_daily_revenue: float
    total_receipts: int
    avg_receipt: float | None
    pos_sales_revenue: float
    pos_sales_cogs: float
    expenses_recurring: float
    expenses_purchases: float
    expenses_one_off: float
    expenses_count: int = 0
    total_expenses: float
    net_cashflow: float
