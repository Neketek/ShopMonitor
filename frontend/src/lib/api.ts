import { localizeErrorMessage } from "./errors";
import { useUiStore } from "../store/uiStore";
import type {
  AppSettings,
  AppSettingsUpdate,
  Category,
  CategoryCreateInput,
  CategoryUpdateInput,
  DailyRevenue,
  DailyRevenueUpsertInput,
  DashboardSummary,
  ExcelImportPreview,
  FinanceSummary,
  Item,
  ItemCreateInput,
  ItemPackage,
  ItemPackageCreateInput,
  ItemPackageUpdateInput,
  ItemUpdateInput,
  OperatingExpense,
  OperatingExpenseCreateInput,
  OperatingExpenseUpdateInput,
  PaginatedResponse,
  PeriodInventoryReport,
  PosNameMapping,
  PosRematchEntry,
  Recipe,
  RecipeCreateInput,
  RecipeUpdateInput,
  SaleBatch,
  SaleBatchCreateInput,
  SortDir,
  StockMovement,
  StockReceiptBatchInput,
  Stocktake,
  StocktakeCreateInput,
  Supplier,
  SupplierCreateInput,
  SupplierUpdateInput,
  WriteoffBatchInput,
} from "../types/api";

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const lang = useUiStore.getState().lang;
  const { headers: extraHeaders, ...restOptions } = options;
  let res: Response;
  try {
    res = await fetch(path, {
      ...restOptions,
      headers: {
        "Content-Type": "application/json",
        "Accept-Language": lang,
        ...(extraHeaders || {}),
      },
    });
  } catch (err) {
    const raw = err instanceof Error ? err.message : "Failed to fetch";
    throw new Error(localizeErrorMessage(raw, lang), { cause: err });
  }

  if (res.status === 204) {
    return undefined as T;
  }

  const text = await res.text();
  let data: unknown = null;
  let parsedJson = false;
  if (text) {
    try {
      data = JSON.parse(text);
      parsedJson = true;
    } catch {
      data = text;
    }
  }

  if (!res.ok) {
    const detail =
      data && typeof data === "object" && "detail" in data
        ? (data as { detail: unknown }).detail
        : null;
    const rawMessage =
      typeof detail === "string"
        ? detail
        : detail
          ? JSON.stringify(detail)
          : `Request failed (${res.status})`;
    throw new Error(localizeErrorMessage(rawMessage, lang));
  }

  if (text && !parsedJson) {
    throw new Error(localizeErrorMessage(`Request failed (${res.status})`, lang));
  }

  return data as T;
}

export const api = {
  getSettings: () => request<AppSettings>("/api/settings"),
  updateSettings: (body: AppSettingsUpdate) =>
    request<AppSettings>("/api/settings", {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  uploadLogo: async (file: File): Promise<AppSettings> => {
    const fd = new FormData();
    fd.append("file", file);
    const lang = useUiStore.getState().lang;
    let res: Response;
    try {
      res = await fetch("/api/settings/logo", {
        method: "POST",
        headers: { "Accept-Language": lang },
        body: fd,
      });
    } catch (err) {
      const raw = err instanceof Error ? err.message : "Failed to fetch";
      throw new Error(localizeErrorMessage(raw, lang), { cause: err });
    }
    const text = await res.text();
    let data: unknown = null;
    if (text) {
      try {
        data = JSON.parse(text);
      } catch {
        data = text;
      }
    }
    if (!res.ok) {
      const detail =
        data && typeof data === "object" && "detail" in data
          ? (data as { detail: unknown }).detail
          : null;
      const rawMessage =
        typeof detail === "string"
          ? detail
          : detail
            ? JSON.stringify(detail)
            : `Request failed (${res.status})`;
      throw new Error(localizeErrorMessage(rawMessage, lang));
    }
    return data as AppSettings;
  },
  deleteLogo: () =>
    request<AppSettings>("/api/settings/logo", { method: "DELETE" }),
  getDashboard: () => request<DashboardSummary>("/api/dashboard"),

  listCategories: () => request<Category[]>("/api/categories"),
  listCategoriesPaged: (params: {
    page: number;
    page_size: number;
    sort_by: string;
    sort_dir: SortDir;
    search?: string;
  }) => {
    const qs = new URLSearchParams({
      page: String(params.page),
      page_size: String(params.page_size),
      sort_by: params.sort_by,
      sort_dir: params.sort_dir,
    });
    if (params.search?.trim()) qs.set("search", params.search.trim());
    return request<PaginatedResponse<Category>>(`/api/categories/paged?${qs}`);
  },
  createCategory: (body: CategoryCreateInput) =>
    request<Category>("/api/categories", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateCategory: (id: number, body: CategoryUpdateInput) =>
    request<Category>(`/api/categories/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteCategory: (id: number) =>
    request<void>(`/api/categories/${id}`, { method: "DELETE" }),

  listSuppliers: () => request<Supplier[]>("/api/suppliers"),
  listSuppliersPaged: (params: {
    page: number;
    page_size: number;
    sort_by: string;
    sort_dir: SortDir;
    search?: string;
  }) => {
    const qs = new URLSearchParams({
      page: String(params.page),
      page_size: String(params.page_size),
      sort_by: params.sort_by,
      sort_dir: params.sort_dir,
    });
    if (params.search?.trim()) qs.set("search", params.search.trim());
    return request<PaginatedResponse<Supplier>>(`/api/suppliers/paged?${qs}`);
  },
  createSupplier: (body: SupplierCreateInput) =>
    request<Supplier>("/api/suppliers", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateSupplier: (id: number, body: SupplierUpdateInput) =>
    request<Supplier>(`/api/suppliers/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteSupplier: (id: number) =>
    request<void>(`/api/suppliers/${id}`, { method: "DELETE" }),

  listPackages: (params: { item_id?: number; search?: string } = {}) => {
    const qs = new URLSearchParams();
    if (params.item_id != null) qs.set("item_id", String(params.item_id));
    if (params.search?.trim()) qs.set("search", params.search.trim());
    const suffix = qs.toString() ? `?${qs}` : "";
    return request<ItemPackage[]>(`/api/packages${suffix}`);
  },
  listPackagesPaged: (params: {
    page: number;
    page_size: number;
    sort_by: string;
    sort_dir: SortDir;
    item_id?: number;
    search?: string;
  }) => {
    const qs = new URLSearchParams({
      page: String(params.page),
      page_size: String(params.page_size),
      sort_by: params.sort_by,
      sort_dir: params.sort_dir,
    });
    if (params.item_id != null) qs.set("item_id", String(params.item_id));
    if (params.search?.trim()) qs.set("search", params.search.trim());
    return request<PaginatedResponse<ItemPackage>>(`/api/packages/paged?${qs}`);
  },
  createPackage: (body: ItemPackageCreateInput) =>
    request<ItemPackage>("/api/packages", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updatePackage: (id: number, body: ItemPackageUpdateInput) =>
    request<ItemPackage>(`/api/packages/${id}`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  deletePackage: (id: number) =>
    request<void>(`/api/packages/${id}`, { method: "DELETE" }),

  listItems: (params: { include_inactive?: boolean } = {}) => {
    const qs = new URLSearchParams();
    if (params.include_inactive) qs.set("include_inactive", "true");
    const suffix = qs.toString() ? `?${qs}` : "";
    return request<Item[]>(`/api/items${suffix}`);
  },
  listItemsPaged: (params: {
    page: number;
    page_size: number;
    sort_by: string;
    sort_dir: SortDir;
    item_type?: string;
    category_id?: number;
    search?: string;
    include_inactive?: boolean;
  }) => {
    const qs = new URLSearchParams({
      page: String(params.page),
      page_size: String(params.page_size),
      sort_by: params.sort_by,
      sort_dir: params.sort_dir,
    });
    if (params.item_type) qs.set("item_type", params.item_type);
    if (params.category_id != null) qs.set("category_id", String(params.category_id));
    if (params.search?.trim()) qs.set("search", params.search.trim());
    if (params.include_inactive) qs.set("include_inactive", "true");
    return request<PaginatedResponse<Item>>(`/api/items/paged?${qs}`);
  },
  createItem: (body: ItemCreateInput) =>
    request<Item>("/api/items", { method: "POST", body: JSON.stringify(body) }),
  updateItem: (id: number, body: ItemUpdateInput) =>
    request<Item>(`/api/items/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteItem: (id: number) =>
    request<void>(`/api/items/${id}`, { method: "DELETE" }),

  listRecipes: (params: { include_inactive?: boolean } = {}) => {
    const qs = new URLSearchParams();
    if (params.include_inactive) qs.set("include_inactive", "true");
    const suffix = qs.toString() ? `?${qs}` : "";
    return request<Recipe[]>(`/api/recipes${suffix}`);
  },
  createRecipe: (body: RecipeCreateInput) =>
    request<Recipe>("/api/recipes", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateRecipe: (id: number, body: RecipeUpdateInput) =>
    request<Recipe>(`/api/recipes/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteRecipe: (id: number) =>
    request<void>(`/api/recipes/${id}`, { method: "DELETE" }),

  listMovements: (
    params: {
      limit?: number;
      movement_type?: string;
      supplier_id?: number;
      include_reversals?: boolean;
    } = {},
  ) => {
    const qs = new URLSearchParams();
    qs.set("limit", String(params.limit ?? 100));
    if (params.movement_type) qs.set("movement_type", params.movement_type);
    if (params.supplier_id != null) qs.set("supplier_id", String(params.supplier_id));
    if (params.include_reversals) qs.set("include_reversals", "true");
    return request<StockMovement[]>(`/api/stock/movements?${qs}`);
  },
  listMovementsPaged: (params: {
    page: number;
    page_size: number;
    sort_by: string;
    sort_dir: SortDir;
    item_id?: number;
    movement_type?: string;
    supplier_id?: number;
    include_reversals?: boolean;
  }) => {
    const qs = new URLSearchParams({
      page: String(params.page),
      page_size: String(params.page_size),
      sort_by: params.sort_by,
      sort_dir: params.sort_dir,
    });
    if (params.item_id != null) qs.set("item_id", String(params.item_id));
    if (params.movement_type) qs.set("movement_type", params.movement_type);
    if (params.supplier_id != null) qs.set("supplier_id", String(params.supplier_id));
    if (params.include_reversals) qs.set("include_reversals", "true");
    return request<PaginatedResponse<StockMovement>>(
      `/api/stock/movements/paged?${qs}`,
    );
  },
  createReceipts: (body: StockReceiptBatchInput) =>
    request<StockMovement[]>("/api/stock/receipts", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  createWriteoffs: (body: WriteoffBatchInput) =>
    request<StockMovement[]>("/api/stock/writeoffs", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  reverseMovement: (id: number) =>
    request<StockMovement>(`/api/stock/movements/${id}/reverse`, {
      method: "POST",
    }),

  previewSalesExcel: async (
    file: File,
    dateFrom?: string,
    dateTo?: string,
  ): Promise<ExcelImportPreview> => {
    const fd = new FormData();
    fd.append("file", file);
    if (dateFrom) fd.append("date_from", dateFrom);
    if (dateTo) fd.append("date_to", dateTo);

    const lang = useUiStore.getState().lang;
    let res: Response;
    try {
      res = await fetch("/api/sales/import/preview", {
        method: "POST",
        headers: { "Accept-Language": lang },
        body: fd,
      });
    } catch (err) {
      const raw = err instanceof Error ? err.message : "Failed to fetch";
      throw new Error(localizeErrorMessage(raw, lang), { cause: err });
    }
    const text = await res.text();
    let data: unknown = null;
    if (text) {
      try {
        data = JSON.parse(text);
      } catch {
        data = text;
      }
    }
    if (!res.ok) {
      const detail =
        data && typeof data === "object" && "detail" in data
          ? (data as { detail: unknown }).detail
          : null;
      const rawMessage =
        typeof detail === "string"
          ? detail
          : `Import failed (${res.status})`;
      throw new Error(localizeErrorMessage(rawMessage, lang));
    }
    return data as ExcelImportPreview;
  },

  rematchPosNames: (posNames: string[]) =>
    request<PosRematchEntry[]>("/api/sales/import/rematch", {
      method: "POST",
      body: JSON.stringify({ pos_names: posNames }),
    }),

  listSales: (limit = 50) =>
    request<SaleBatch[]>(`/api/sales?limit=${limit}`),
  listSalesPaged: (params: {
    page: number;
    page_size: number;
    sort_by: string;
    sort_dir: SortDir;
  }) => {
    const qs = new URLSearchParams({
      page: String(params.page),
      page_size: String(params.page_size),
      sort_by: params.sort_by,
      sort_dir: params.sort_dir,
    });
    return request<PaginatedResponse<SaleBatch>>(`/api/sales/paged?${qs}`);
  },
  createSale: (body: SaleBatchCreateInput) =>
    request<SaleBatch>("/api/sales", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  reverseSale: (id: number) =>
    request<SaleBatch>(`/api/sales/${id}/reverse`, { method: "POST" }),

  listMappings: () => request<PosNameMapping[]>("/api/sales/mappings"),
  listMappingsPaged: (params: {
    page: number;
    page_size: number;
    sort_by: string;
    sort_dir: SortDir;
    search?: string;
  }) => {
    const qs = new URLSearchParams({
      page: String(params.page),
      page_size: String(params.page_size),
      sort_by: params.sort_by,
      sort_dir: params.sort_dir,
    });
    if (params.search?.trim()) qs.set("search", params.search.trim());
    return request<PaginatedResponse<PosNameMapping>>(
      `/api/sales/mappings/paged?${qs}`,
    );
  },
  deleteMapping: (id: number) =>
    request<void>(`/api/sales/mappings/${id}`, { method: "DELETE" }),

  // Stage 3: Stocktake & Period Report
  listStocktakes: (limit = 50) =>
    request<Stocktake[]>(`/api/inventory/stocktakes?limit=${limit}`),
  listStocktakesPaged: (params: {
    page: number;
    page_size: number;
    sort_by: string;
    sort_dir: SortDir;
  }) => {
    const qs = new URLSearchParams({
      page: String(params.page),
      page_size: String(params.page_size),
      sort_by: params.sort_by,
      sort_dir: params.sort_dir,
    });
    return request<PaginatedResponse<Stocktake>>(
      `/api/inventory/stocktakes/paged?${qs}`,
    );
  },
  createStocktake: (body: StocktakeCreateInput) =>
    request<Stocktake>("/api/inventory/stocktakes", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  reverseStocktake: (id: number) =>
    request<Stocktake>(`/api/inventory/stocktakes/${id}/reverse`, {
      method: "POST",
    }),
  getPeriodInventoryReport: (dateFrom?: string, dateTo?: string) => {
    const qs = new URLSearchParams();
    if (dateFrom) qs.set("date_from", dateFrom);
    if (dateTo) qs.set("date_to", dateTo);
    const suffix = qs.toString() ? `?${qs}` : "";
    return request<PeriodInventoryReport>(`/api/inventory/report${suffix}`);
  },

  // Stage 3: Finances
  getFinanceSummary: (dateFrom?: string, dateTo?: string) => {
    const qs = new URLSearchParams();
    if (dateFrom) qs.set("date_from", dateFrom);
    if (dateTo) qs.set("date_to", dateTo);
    const suffix = qs.toString() ? `?${qs}` : "";
    return request<FinanceSummary>(`/api/finances/summary${suffix}`);
  },
  listDailyRevenues: (dateFrom?: string, dateTo?: string) => {
    const qs = new URLSearchParams();
    if (dateFrom) qs.set("date_from", dateFrom);
    if (dateTo) qs.set("date_to", dateTo);
    const suffix = qs.toString() ? `?${qs}` : "";
    return request<DailyRevenue[]>(`/api/finances/revenues${suffix}`);
  },
  listDailyRevenuesPaged: (params: {
    page: number;
    page_size: number;
    sort_by: string;
    sort_dir: SortDir;
    dateFrom?: string;
    dateTo?: string;
  }) => {
    const qs = new URLSearchParams({
      page: String(params.page),
      page_size: String(params.page_size),
      sort_by: params.sort_by,
      sort_dir: params.sort_dir,
    });
    if (params.dateFrom) qs.set("date_from", params.dateFrom);
    if (params.dateTo) qs.set("date_to", params.dateTo);
    return request<PaginatedResponse<DailyRevenue>>(
      `/api/finances/revenues/paged?${qs}`,
    );
  },
  upsertDailyRevenue: (body: DailyRevenueUpsertInput) =>
    request<DailyRevenue>("/api/finances/revenues", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateDailyRevenue: (id: number, body: DailyRevenueUpsertInput) =>
    request<DailyRevenue>(`/api/finances/revenues/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteDailyRevenue: (id: number) =>
    request<void>(`/api/finances/revenues/${id}`, { method: "DELETE" }),

  listExpenses: (params: { dateFrom?: string; dateTo?: string; category?: string } = {}) => {
    const qs = new URLSearchParams();
    if (params.dateFrom) qs.set("date_from", params.dateFrom);
    if (params.dateTo) qs.set("date_to", params.dateTo);
    if (params.category) qs.set("category", params.category);
    const suffix = qs.toString() ? `?${qs}` : "";
    return request<OperatingExpense[]>(`/api/finances/expenses${suffix}`);
  },
  listExpensesPaged: (params: {
    page: number;
    page_size: number;
    sort_by: string;
    sort_dir: SortDir;
    dateFrom?: string;
    dateTo?: string;
    category?: string;
  }) => {
    const qs = new URLSearchParams({
      page: String(params.page),
      page_size: String(params.page_size),
      sort_by: params.sort_by,
      sort_dir: params.sort_dir,
    });
    if (params.dateFrom) qs.set("date_from", params.dateFrom);
    if (params.dateTo) qs.set("date_to", params.dateTo);
    if (params.category) qs.set("category", params.category);
    return request<PaginatedResponse<OperatingExpense>>(
      `/api/finances/expenses/paged?${qs}`,
    );
  },
  createExpense: (body: OperatingExpenseCreateInput) =>
    request<OperatingExpense>("/api/finances/expenses", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateExpense: (id: number, body: OperatingExpenseUpdateInput) =>
    request<OperatingExpense>(`/api/finances/expenses/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteExpense: (id: number) =>
    request<void>(`/api/finances/expenses/${id}`, { method: "DELETE" }),
};
