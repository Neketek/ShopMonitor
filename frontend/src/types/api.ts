export type ItemType = "ingredient" | "consumable" | "resale" | "utility";
export type CurrencyPosition = "prefix" | "suffix";
export type LanguageCode = "uk" | "en";
export type SortDir = "asc" | "desc";

export interface PaginatedResponse<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface AppSettings {
  currency_symbol: string;
  currency_name: string;
  currency_position: CurrencyPosition;
  default_language: LanguageCode;
  shop_name: string;
  has_logo: boolean;
  logo_url: string | null;
}

export type AppSettingsUpdate = Partial<
  Pick<
    AppSettings,
    | "currency_symbol"
    | "currency_name"
    | "currency_position"
    | "default_language"
    | "shop_name"
  >
>;

export interface Category {
  id: number;
  name: string;
  notes: string;
  items_count: number;
  recipes_count: number;
  created_at: string;
  updated_at: string;
}

export interface CategoryCreateInput {
  name: string;
  notes?: string;
}

export interface CategoryUpdateInput {
  name?: string;
  notes?: string;
}

export interface Supplier {
  id: number;
  name: string;
  contact: string;
  notes: string;
  receipts_count: number;
  created_at: string;
  updated_at: string;
}

export interface SupplierCreateInput {
  name: string;
  contact?: string;
  notes?: string;
}

export interface SupplierUpdateInput {
  name?: string;
  contact?: string;
  notes?: string;
}

export interface ItemPackageSummary {
  id: number;
  item_id: number;
  name: string;
  quantity_in_base: number;
  notes: string;
}

export interface ItemPackage {
  id: number;
  item_id: number;
  item_name: string;
  item_unit: string;
  item_type: ItemType;
  name: string;
  quantity_in_base: number;
  notes: string;
  created_at: string;
  updated_at: string;
}

export interface ItemPackageCreateInput {
  item_id: number;
  name: string;
  quantity_in_base: number;
  notes?: string;
}

export interface ItemPackageUpdateInput {
  item_id?: number;
  name?: string;
  quantity_in_base?: number;
  notes?: string;
}

export interface Item {
  id: number;
  name: string;
  item_type: ItemType;
  category_id: number | null;
  category_name: string;
  unit: string;
  track_stock: boolean;
  current_stock: number;
  purchase_price: number;
  sale_price: number | null;
  stock_value: number;
  margin: number | null;
  margin_percent: number | null;
  min_stock: number;
  is_low_stock: boolean;
  notes: string;
  is_active: boolean;
  used_in_recipes: number;
  packages: ItemPackageSummary[];
  created_at: string;
  updated_at: string;
}

export interface ItemCreateInput {
  name: string;
  item_type: ItemType;
  category_id?: number | null;
  unit: string;
  current_stock?: number;
  purchase_price?: number;
  sale_price?: number | null;
  min_stock?: number;
  notes?: string;
}

export interface ItemUpdateInput {
  name?: string;
  item_type?: ItemType;
  category_id?: number | null;
  clear_category?: boolean;
  unit?: string;
  current_stock?: number;
  purchase_price?: number;
  sale_price?: number | null;
  clear_sale_price?: boolean;
  min_stock?: number;
  notes?: string;
  is_active?: boolean;
}

export interface RecipeIngredientInput {
  item_id: number;
  quantity: number;
}

export interface RecipeIngredient {
  item_id: number;
  item_name: string;
  item_type: ItemType;
  unit: string;
  quantity: number;
  unit_cost: number;
  line_cost: number;
}

export interface Recipe {
  id: number;
  name: string;
  category_id: number | null;
  category_name: string;
  sale_price: number;
  cost_price: number;
  margin: number;
  margin_percent: number | null;
  notes: string;
  is_active: boolean;
  ingredients: RecipeIngredient[];
  created_at: string;
  updated_at: string;
}

export interface RecipeCreateInput {
  name: string;
  category_id?: number | null;
  sale_price: number;
  notes?: string;
  ingredients: RecipeIngredientInput[];
}

export interface RecipeUpdateInput {
  name?: string;
  category_id?: number | null;
  clear_category?: boolean;
  sale_price?: number;
  notes?: string;
  is_active?: boolean;
  ingredients?: RecipeIngredientInput[];
}

export interface StockReceiptLineInput {
  item_id: number;
  quantity: number;
  package_id?: number | null;
  unit_cost?: number;
  total_cost?: number;
  sale_price?: number;
  reason?: string;
}

export interface StockReceiptBatchInput {
  occurred_at?: string | null;
  supplier_id?: number | null;
  note?: string;
  comment?: string;
  lines: StockReceiptLineInput[];
}

export interface StockMovement {
  id: number;
  item_id: number;
  item_name: string;
  item_unit: string;
  movement_type: "receipt" | "sale" | "writeoff" | "inventory_adjust" | "reversal";
  quantity_delta: number;
  unit_cost: number;
  total_cost: number;
  sale_price_snapshot: number | null;
  package_id: number | null;
  package_name_snapshot: string | null;
  package_quantity: number | null;
  package_size_snapshot: number | null;
  supplier_id: number | null;
  supplier_name: string | null;
  reference_type: string | null;
  reason: string;
  is_reversed: boolean;
  reversed_at: string | null;
  occurred_at: string;
  created_at: string;
}

export interface DashboardSummary {
  total_items: number;
  tracked_items: number;
  low_stock_items: number;
  total_recipes: number;
  total_inventory_value: number;
  avg_recipe_margin_percent: number | null;
  recent_receipts_count: number;
  recent_receipts_total: number;
  recent_sales_revenue: number;
  recent_sales_cogs: number;
  recent_writeoffs_total: number;
}

export interface WriteoffLineInput {
  item_id: number;
  quantity: number;
  package_id?: number | null;
  reason?: string;
}

export interface WriteoffBatchInput {
  occurred_at?: string | null;
  reason?: string;
  lines: WriteoffLineInput[];
}

export type TargetType = "recipe" | "item";

export interface PosNameMapping {
  id: number;
  pos_name: string;
  target_type: TargetType;
  target_id: number;
  target_name: string;
  created_at: string;
}

export interface ParsedSalesRow {
  pos_name: string;
  quantity: number;
  unit_price: number;
  line_total: number;
  target_type: TargetType | null;
  target_id: number | null;
  target_name: string;
  match_source: "mapping" | "exact" | "unmapped";
}

export interface PosRematchEntry {
  pos_name: string;
  target_type: TargetType | null;
  target_id: number | null;
  target_name: string;
  match_source: "mapping" | "exact" | "unmapped";
}

export interface ExcelImportPreview {
  filename: string;
  format_detected: "ua_prro" | "generic";
  total_rows_read: number;
  skipped_rows: number;
  refund_rows_skipped: number;
  date_min: string | null;
  date_max: string | null;
  available_dates: string[];
  receipt_count: number;
  fiscal_receipt_ids: string[];
  duplicate_receipt_count: number;
  total_revenue: number;
  rows: ParsedSalesRow[];
}

export interface SaleLineInput {
  pos_name: string;
  quantity: number;
  unit_price: number;
  line_total?: number;
  target_type?: TargetType | null;
  target_id?: number | null;
  save_mapping?: boolean;
}

export interface SaleBatchCreateInput {
  source: "excel" | "manual";
  source_filename?: string;
  occurred_at?: string | null;
  date_from?: string | null;
  date_to?: string | null;
  receipt_count?: number;
  fiscal_receipt_ids?: string[];
  allow_duplicate_receipts?: boolean;
  note?: string;
  lines: SaleLineInput[];
}

export interface SaleLine {
  id: number;
  pos_name: string;
  target_type: TargetType | null;
  target_id: number | null;
  target_name: string;
  quantity: number;
  unit_price: number;
  line_total: number;
  unit_cogs: number;
  total_cogs: number;
}

export interface SaleBatch {
  id: number;
  source: "excel" | "manual";
  source_filename: string;
  occurred_at: string;
  date_from: string | null;
  date_to: string | null;
  receipt_count: number;
  total_revenue: number;
  total_cogs: number;
  gross_profit: number;
  note: string;
  is_reversed: boolean;
  reversed_at: string | null;
  lines_count: number;
  unmapped_count: number;
  lines: SaleLine[];
  created_at: string;
}

export interface StocktakePackageCountInput {
  package_id: number;
  quantity: number;
}

export interface StocktakePackageCount {
  package_id: number | null;
  package_name: string;
  quantity: number;
  quantity_in_base: number;
}

export interface StocktakeLineInput {
  item_id: number;
  actual_qty?: number;
  package_counts?: StocktakePackageCountInput[];
  loose_qty?: number | null;
}

export interface StocktakeCreateInput {
  counted_at?: string | null;
  note?: string;
  lines: StocktakeLineInput[];
}

export interface StocktakeLine {
  id: number;
  item_id: number;
  item_name: string;
  item_unit: string;
  expected_qty: number;
  actual_qty: number;
  diff_qty: number;
  unit_cost: number;
  diff_value: number;
  package_counts: StocktakePackageCount[];
  loose_qty: number | null;
}

export interface Stocktake {
  id: number;
  counted_at: string;
  note: string;
  shortage_value: number;
  surplus_value: number;
  net_diff_value: number;
  items_counted: number;
  discrepancies_count: number;
  is_reversed: boolean;
  reversed_at: string | null;
  lines: StocktakeLine[];
  created_at: string;
}

export interface PeriodInventoryReport {
  date_from: string;
  date_to: string;
  sales_revenue: number;
  daily_revenue_total: number;
  sales_cogs: number;
  writeoffs_value: number;
  stocktake_shortage_value: number;
  stocktake_surplus_value: number;
  manual_adjustments_value: number;
  total_stock_out_value: number;
}

export type ExpenseCategory = "recurring" | "purchases" | "one_off";

export interface DailyRevenueUpsertInput {
  revenue_date: string;
  cash_amount: number;
  card_amount: number;
  receipts_count: number;
  note?: string;
  overwrite?: boolean;
}

export interface DailyRevenue {
  id: number;
  revenue_date: string;
  cash_amount: number;
  card_amount: number;
  total_amount: number;
  receipts_count: number;
  avg_receipt: number | null;
  note: string;
  created_at: string;
  updated_at: string;
}

export interface OperatingExpenseCreateInput {
  expense_date: string;
  category: ExpenseCategory;
  title: string;
  amount: number;
  note?: string;
}

export interface OperatingExpenseUpdateInput {
  expense_date?: string;
  category?: ExpenseCategory;
  title?: string;
  amount?: number;
  note?: string;
}

export interface OperatingExpense {
  id: number;
  expense_date: string;
  category: ExpenseCategory;
  title: string;
  amount: number;
  note: string;
  created_at: string;
  updated_at: string;
}

export interface FinanceSummary {
  date_from: string;
  date_to: string;
  cash_revenue: number;
  card_revenue: number;
  total_daily_revenue: number;
  total_receipts: number;
  avg_receipt: number | null;
  pos_sales_revenue: number;
  pos_sales_cogs: number;
  expenses_recurring: number;
  expenses_purchases: number;
  expenses_one_off: number;
  expenses_count: number;
  total_expenses: number;
  net_cashflow: number;
}
