import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { api } from "./api";
import type {
  AppSettingsUpdate,
  Category,
  CategoryCreateInput,
  CategoryUpdateInput,
  DailyRevenueUpsertInput,
  Item,
  ItemCreateInput,
  ItemPackageCreateInput,
  ItemPackageUpdateInput,
  ItemUpdateInput,
  OperatingExpenseCreateInput,
  OperatingExpenseUpdateInput,
  Recipe,
  RecipeCreateInput,
  RecipeUpdateInput,
  SaleBatchCreateInput,
  SortDir,
  StockReceiptBatchInput,
  StocktakeCreateInput,
  Supplier,
  SupplierCreateInput,
  SupplierUpdateInput,
  WriteoffBatchInput,
} from "../types/api";

export const queryKeys = {
  settings: ["settings"] as const,
  dashboard: ["dashboard"] as const,
  categories: ["categories"] as const,
  suppliers: ["suppliers"] as const,
  packages: ["packages"] as const,
  items: ["items"] as const,
  recipes: ["recipes"] as const,
  movements: ["movements"] as const,
  sales: ["sales"] as const,
  mappings: ["mappings"] as const,
  stocktakes: ["stocktakes"] as const,
  inventoryReport: ["inventoryReport"] as const,
  financeSummary: ["financeSummary"] as const,
  dailyRevenues: ["dailyRevenues"] as const,
  expenses: ["expenses"] as const,
};

export function useAppSettings() {
  return useQuery({
    queryKey: queryKeys.settings,
    queryFn: api.getSettings,
  });
}

export function useUploadLogo() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (file: File) => api.uploadLogo(file),
    onSuccess: (updated) => {
      qc.setQueryData(queryKeys.settings, updated);
      qc.invalidateQueries({ queryKey: queryKeys.settings });
    },
  });
}

export function useDeleteLogo() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.deleteLogo(),
    onSuccess: (updated) => {
      qc.setQueryData(queryKeys.settings, updated);
      qc.invalidateQueries({ queryKey: queryKeys.settings });
    },
  });
}

export function useDashboard() {
  return useQuery({
    queryKey: queryKeys.dashboard,
    queryFn: api.getDashboard,
  });
}

export function useCategories() {
  return useQuery({
    queryKey: queryKeys.categories,
    queryFn: api.listCategories,
  });
}

export function useCategoriesPaged(params: {
  page: number;
  page_size: number;
  sort_by: string;
  sort_dir: SortDir;
  search?: string;
}) {
  return useQuery({
    queryKey: [...queryKeys.categories, "paged", params],
    queryFn: () => api.listCategoriesPaged(params),
    placeholderData: keepPreviousData,
  });
}

export function useCreateCategory() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: CategoryCreateInput) => api.createCategory(body),
    onSuccess: async (created) => {
      qc.setQueryData<Category[]>(queryKeys.categories, (prev) =>
        prev
          ? prev.some((c) => c.id === created.id)
            ? prev
            : [...prev, created]
          : [created],
      );
      await qc.invalidateQueries({ queryKey: queryKeys.categories });
    },
  });
}

export function useUpdateCategory() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: number; body: CategoryUpdateInput }) =>
      api.updateCategory(id, body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.categories });
      qc.invalidateQueries({ queryKey: queryKeys.items });
      qc.invalidateQueries({ queryKey: queryKeys.recipes });
    },
  });
}

export function useDeleteCategory() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.deleteCategory(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.categories });
      qc.invalidateQueries({ queryKey: queryKeys.items });
      qc.invalidateQueries({ queryKey: queryKeys.recipes });
    },
  });
}

export function useSuppliers() {
  return useQuery({
    queryKey: queryKeys.suppliers,
    queryFn: api.listSuppliers,
  });
}

export function useSuppliersPaged(params: {
  page: number;
  page_size: number;
  sort_by: string;
  sort_dir: SortDir;
  search?: string;
}) {
  return useQuery({
    queryKey: [...queryKeys.suppliers, "paged", params],
    queryFn: () => api.listSuppliersPaged(params),
    placeholderData: keepPreviousData,
  });
}

export function useCreateSupplier() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: SupplierCreateInput) => api.createSupplier(body),
    onSuccess: async (created) => {
      qc.setQueryData<Supplier[]>(queryKeys.suppliers, (prev) =>
        prev
          ? prev.some((s) => s.id === created.id)
            ? prev
            : [...prev, created]
          : [created],
      );
      await qc.invalidateQueries({ queryKey: queryKeys.suppliers });
    },
  });
}

export function useUpdateSupplier() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: number; body: SupplierUpdateInput }) =>
      api.updateSupplier(id, body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.suppliers });
      qc.invalidateQueries({ queryKey: queryKeys.movements });
    },
  });
}

export function useDeleteSupplier() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.deleteSupplier(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.suppliers });
      qc.invalidateQueries({ queryKey: queryKeys.movements });
    },
  });
}

export function usePackages(
  params: { item_id?: number; search?: string } = {},
  options: { enabled?: boolean } = {},
) {
  return useQuery({
    queryKey: [...queryKeys.packages, params],
    queryFn: () => api.listPackages(params),
    enabled: options.enabled ?? true,
  });
}

export function usePackagesPaged(params: {
  page: number;
  page_size: number;
  sort_by: string;
  sort_dir: SortDir;
  item_id?: number;
  search?: string;
}) {
  return useQuery({
    queryKey: [...queryKeys.packages, "paged", params],
    queryFn: () => api.listPackagesPaged(params),
    placeholderData: keepPreviousData,
  });
}

export function useCreatePackage() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: ItemPackageCreateInput) => api.createPackage(body),
    onSuccess: async () => {
      await Promise.all([
        qc.invalidateQueries({ queryKey: queryKeys.packages }),
        qc.invalidateQueries({ queryKey: queryKeys.items }),
      ]);
    },
  });
}

export function useUpdatePackage() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: number; body: ItemPackageUpdateInput }) =>
      api.updatePackage(id, body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.packages });
      qc.invalidateQueries({ queryKey: queryKeys.items });
    },
  });
}

export function useDeletePackage() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.deletePackage(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.packages });
      qc.invalidateQueries({ queryKey: queryKeys.items });
    },
  });
}

export function useItems() {
  return useQuery({
    queryKey: queryKeys.items,
    queryFn: () => api.listItems({ include_inactive: true }),
  });
}

export function useItemsPaged(params: {
  page: number;
  page_size: number;
  sort_by: string;
  sort_dir: SortDir;
  item_type?: string;
  category_id?: number;
  search?: string;
  include_inactive?: boolean;
}) {
  return useQuery({
    queryKey: [...queryKeys.items, "paged", params],
    queryFn: () => api.listItemsPaged(params),
    placeholderData: keepPreviousData,
  });
}

export function useRecipes() {
  return useQuery({
    queryKey: queryKeys.recipes,
    queryFn: () => api.listRecipes({ include_inactive: true }),
  });
}

export function useMovements(limit = 100, movementType?: string) {
  return useQuery({
    queryKey: [...queryKeys.movements, limit, movementType ?? "all"],
    queryFn: () => api.listMovements({ limit, movement_type: movementType }),
  });
}

export function useMovementsPaged(params: {
  page: number;
  page_size: number;
  sort_by: string;
  sort_dir: SortDir;
  item_id?: number;
  movement_type?: string;
}) {
  return useQuery({
    queryKey: [...queryKeys.movements, "paged", params],
    queryFn: () => api.listMovementsPaged(params),
    placeholderData: keepPreviousData,
  });
}

export function useSales(limit = 50) {
  return useQuery({
    queryKey: [...queryKeys.sales, limit],
    queryFn: () => api.listSales(limit),
  });
}

export function useSalesPaged(params: {
  page: number;
  page_size: number;
  sort_by: string;
  sort_dir: SortDir;
}) {
  return useQuery({
    queryKey: [...queryKeys.sales, "paged", params],
    queryFn: () => api.listSalesPaged(params),
    placeholderData: keepPreviousData,
  });
}

export function useMappings() {
  return useQuery({
    queryKey: queryKeys.mappings,
    queryFn: api.listMappings,
  });
}

export function useMappingsPaged(params: {
  page: number;
  page_size: number;
  sort_by: string;
  sort_dir: SortDir;
  search?: string;
}) {
  return useQuery({
    queryKey: [...queryKeys.mappings, "paged", params],
    queryFn: () => api.listMappingsPaged(params),
    placeholderData: keepPreviousData,
  });
}

export function useUpdateSettings() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: AppSettingsUpdate) => api.updateSettings(body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.settings });
    },
  });
}

export function useCreateItem() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: ItemCreateInput) => api.createItem(body),
    onSuccess: async (created) => {
      qc.setQueryData<Item[]>(queryKeys.items, (prev) =>
        prev
          ? prev.some((i) => i.id === created.id)
            ? prev
            : [...prev, created]
          : [created],
      );
      await Promise.all([
        qc.invalidateQueries({ queryKey: queryKeys.items }),
        qc.invalidateQueries({ queryKey: queryKeys.categories }),
        qc.invalidateQueries({ queryKey: queryKeys.dashboard }),
        qc.invalidateQueries({ queryKey: queryKeys.movements }),
      ]);
    },
  });
}

export function useUpdateItem() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: number; body: ItemUpdateInput }) =>
      api.updateItem(id, body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.items });
      qc.invalidateQueries({ queryKey: queryKeys.packages });
      qc.invalidateQueries({ queryKey: queryKeys.mappings });
      qc.invalidateQueries({ queryKey: queryKeys.movements });
      qc.invalidateQueries({ queryKey: queryKeys.categories });
      qc.invalidateQueries({ queryKey: queryKeys.recipes });
      qc.invalidateQueries({ queryKey: queryKeys.inventoryReport });
      qc.invalidateQueries({ queryKey: queryKeys.dashboard });
    },
  });
}

export function useDeleteItem() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.deleteItem(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.items });
      qc.invalidateQueries({ queryKey: queryKeys.packages });
      qc.invalidateQueries({ queryKey: queryKeys.mappings });
      qc.invalidateQueries({ queryKey: queryKeys.categories });
      qc.invalidateQueries({ queryKey: queryKeys.dashboard });
    },
  });
}

export function useCreateRecipe() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: RecipeCreateInput) => api.createRecipe(body),
    onSuccess: async (created) => {
      qc.setQueryData<Recipe[]>(queryKeys.recipes, (prev) =>
        prev
          ? prev.some((r) => r.id === created.id)
            ? prev
            : [...prev, created]
          : [created],
      );
      await Promise.all([
        qc.invalidateQueries({ queryKey: queryKeys.recipes }),
        qc.invalidateQueries({ queryKey: queryKeys.categories }),
        qc.invalidateQueries({ queryKey: queryKeys.items }),
        qc.invalidateQueries({ queryKey: queryKeys.dashboard }),
      ]);
    },
  });
}

export function useUpdateRecipe() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: number; body: RecipeUpdateInput }) =>
      api.updateRecipe(id, body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.recipes });
      qc.invalidateQueries({ queryKey: queryKeys.mappings });
      qc.invalidateQueries({ queryKey: queryKeys.categories });
      qc.invalidateQueries({ queryKey: queryKeys.items });
      qc.invalidateQueries({ queryKey: queryKeys.dashboard });
    },
  });
}

export function useDeleteRecipe() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.deleteRecipe(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.recipes });
      qc.invalidateQueries({ queryKey: queryKeys.mappings });
      qc.invalidateQueries({ queryKey: queryKeys.categories });
      qc.invalidateQueries({ queryKey: queryKeys.items });
      qc.invalidateQueries({ queryKey: queryKeys.dashboard });
    },
  });
}

export function useCreateReceipts() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: StockReceiptBatchInput) => api.createReceipts(body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.items });
      qc.invalidateQueries({ queryKey: queryKeys.recipes });
      qc.invalidateQueries({ queryKey: queryKeys.movements });
      qc.invalidateQueries({ queryKey: queryKeys.suppliers });
      qc.invalidateQueries({ queryKey: queryKeys.dashboard });
    },
  });
}

export function useCreateWriteoffs() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: WriteoffBatchInput) => api.createWriteoffs(body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.items });
      qc.invalidateQueries({ queryKey: queryKeys.movements });
      qc.invalidateQueries({ queryKey: queryKeys.inventoryReport });
      qc.invalidateQueries({ queryKey: queryKeys.dashboard });
    },
  });
}

export function useReverseMovement() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.reverseMovement(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.items });
      qc.invalidateQueries({ queryKey: queryKeys.recipes });
      qc.invalidateQueries({ queryKey: queryKeys.movements });
      qc.invalidateQueries({ queryKey: queryKeys.suppliers });
      qc.invalidateQueries({ queryKey: queryKeys.inventoryReport });
      qc.invalidateQueries({ queryKey: queryKeys.dashboard });
    },
  });
}

export function usePreviewSalesExcel() {
  return useMutation({
    mutationFn: ({
      file,
      dateFrom,
      dateTo,
    }: {
      file: File;
      dateFrom?: string;
      dateTo?: string;
    }) => api.previewSalesExcel(file, dateFrom, dateTo),
  });
}

export function useRematchPosNames() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (posNames: string[]) => {
      await Promise.all([
        qc.invalidateQueries({ queryKey: queryKeys.recipes }),
        qc.invalidateQueries({ queryKey: queryKeys.items }),
        qc.invalidateQueries({ queryKey: queryKeys.mappings }),
      ]);
      return api.rematchPosNames(posNames);
    },
  });
}

export function useCreateSale() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: SaleBatchCreateInput) => api.createSale(body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.sales });
      qc.invalidateQueries({ queryKey: queryKeys.mappings });
      qc.invalidateQueries({ queryKey: queryKeys.items });
      qc.invalidateQueries({ queryKey: queryKeys.movements });
      qc.invalidateQueries({ queryKey: queryKeys.inventoryReport });
      qc.invalidateQueries({ queryKey: queryKeys.financeSummary });
      qc.invalidateQueries({ queryKey: queryKeys.dashboard });
    },
  });
}

export function useReverseSale() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.reverseSale(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.sales });
      qc.invalidateQueries({ queryKey: queryKeys.items });
      qc.invalidateQueries({ queryKey: queryKeys.movements });
      qc.invalidateQueries({ queryKey: queryKeys.inventoryReport });
      qc.invalidateQueries({ queryKey: queryKeys.financeSummary });
      qc.invalidateQueries({ queryKey: queryKeys.dashboard });
    },
  });
}

export function useDeleteMapping() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.deleteMapping(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.mappings });
    },
  });
}

// --- Stage 3: Stocktake & Period Report ---

export function useStocktakes(limit = 50) {
  return useQuery({
    queryKey: [...queryKeys.stocktakes, limit],
    queryFn: () => api.listStocktakes(limit),
  });
}

export function useStocktakesPaged(params: {
  page: number;
  page_size: number;
  sort_by: string;
  sort_dir: SortDir;
}) {
  return useQuery({
    queryKey: [...queryKeys.stocktakes, "paged", params],
    queryFn: () => api.listStocktakesPaged(params),
    placeholderData: keepPreviousData,
  });
}

export function usePeriodInventoryReport(dateFrom: string, dateTo: string) {
  return useQuery({
    queryKey: [...queryKeys.inventoryReport, dateFrom, dateTo],
    queryFn: () => api.getPeriodInventoryReport(dateFrom, dateTo),
  });
}

export function useCreateStocktake() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: StocktakeCreateInput) => api.createStocktake(body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.stocktakes });
      qc.invalidateQueries({ queryKey: queryKeys.inventoryReport });
      qc.invalidateQueries({ queryKey: queryKeys.items });
      qc.invalidateQueries({ queryKey: queryKeys.movements });
      qc.invalidateQueries({ queryKey: queryKeys.dashboard });
    },
  });
}

export function useReverseStocktake() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.reverseStocktake(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.stocktakes });
      qc.invalidateQueries({ queryKey: queryKeys.inventoryReport });
      qc.invalidateQueries({ queryKey: queryKeys.items });
      qc.invalidateQueries({ queryKey: queryKeys.movements });
      qc.invalidateQueries({ queryKey: queryKeys.dashboard });
    },
  });
}

// --- Stage 3: Finances ---

export function useFinanceSummary(dateFrom: string, dateTo: string) {
  return useQuery({
    queryKey: [...queryKeys.financeSummary, dateFrom, dateTo],
    queryFn: () => api.getFinanceSummary(dateFrom, dateTo),
  });
}

export function useDailyRevenues(dateFrom: string, dateTo: string) {
  return useQuery({
    queryKey: [...queryKeys.dailyRevenues, dateFrom, dateTo],
    queryFn: () => api.listDailyRevenues(dateFrom, dateTo),
  });
}

export function useDailyRevenuesPaged(params: {
  page: number;
  page_size: number;
  sort_by: string;
  sort_dir: SortDir;
  dateFrom: string;
  dateTo: string;
}) {
  return useQuery({
    queryKey: [...queryKeys.dailyRevenues, "paged", params],
    queryFn: () => api.listDailyRevenuesPaged(params),
    placeholderData: keepPreviousData,
  });
}

export function useUpsertDailyRevenue() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: DailyRevenueUpsertInput) => api.upsertDailyRevenue(body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.dailyRevenues });
      qc.invalidateQueries({ queryKey: queryKeys.financeSummary });
      qc.invalidateQueries({ queryKey: queryKeys.inventoryReport });
    },
  });
}

export function useUpdateDailyRevenue() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: number; body: DailyRevenueUpsertInput }) =>
      api.updateDailyRevenue(id, body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.dailyRevenues });
      qc.invalidateQueries({ queryKey: queryKeys.financeSummary });
      qc.invalidateQueries({ queryKey: queryKeys.inventoryReport });
    },
  });
}

export function useDeleteDailyRevenue() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.deleteDailyRevenue(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.dailyRevenues });
      qc.invalidateQueries({ queryKey: queryKeys.financeSummary });
      qc.invalidateQueries({ queryKey: queryKeys.inventoryReport });
    },
  });
}

export function useExpenses(dateFrom: string, dateTo: string, category?: string) {
  return useQuery({
    queryKey: [...queryKeys.expenses, dateFrom, dateTo, category ?? "all"],
    queryFn: () => api.listExpenses({ dateFrom, dateTo, category }),
  });
}

export function useExpensesPaged(params: {
  page: number;
  page_size: number;
  sort_by: string;
  sort_dir: SortDir;
  dateFrom: string;
  dateTo: string;
  category?: string;
}) {
  return useQuery({
    queryKey: [...queryKeys.expenses, "paged", params],
    queryFn: () => api.listExpensesPaged(params),
    placeholderData: keepPreviousData,
  });
}

export function useCreateExpense() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: OperatingExpenseCreateInput) => api.createExpense(body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.expenses });
      qc.invalidateQueries({ queryKey: queryKeys.financeSummary });
    },
  });
}

export function useUpdateExpense() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: number; body: OperatingExpenseUpdateInput }) =>
      api.updateExpense(id, body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.expenses });
      qc.invalidateQueries({ queryKey: queryKeys.financeSummary });
    },
  });
}

export function useDeleteExpense() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.deleteExpense(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.expenses });
      qc.invalidateQueries({ queryKey: queryKeys.financeSummary });
    },
  });
}
