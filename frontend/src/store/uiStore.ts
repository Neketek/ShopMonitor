import { create } from "zustand";
import type { ExcelImportPreview, ItemType, LanguageCode } from "../types/api";

export interface DraftSaleRow {
  key: number;
  pos_name: string;
  quantity: string;
  unit_price: string;
  line_total: string;
  target: string; // "" | "recipe:<id>" | "item:<id>"
  isManual?: boolean;
  autoName?: string;
}

export interface StagedSalesDraft {
  uploadedFile: File | null;
  previewMeta: ExcelImportPreview | null;
  dateFrom: string;
  dateTo: string;
  appliedDateFrom: string;
  appliedDateTo: string;
  occurredAt: string;
  dateTouched: boolean;
  note: string;
  rows: DraftSaleRow[];
  onlyUnmapped: boolean;
}

export interface ToastMessage {
  id: number;
  text: string;
  kind: "default" | "success" | "error";
}

interface UiState {
  lang: LanguageCode;
  langInitialized: boolean;
  setLang: (lang: LanguageCode) => void;
  initLangFromSettings: (defaultLang: LanguageCode) => void;

  mobileMenuOpen: boolean;
  setMobileMenuOpen: (open: boolean) => void;

  toasts: ToastMessage[];
  pushToast: (text: string, kind?: ToastMessage["kind"]) => void;
  dismissToast: (id: number) => void;

  // Persistent page filters
  warehouseTypeFilter: ItemType | "";
  warehouseCategoryFilter: string;
  warehouseSearch: string;
  warehouseShowArchived: boolean;
  setWarehouseTypeFilter: (t: ItemType | "") => void;
  setWarehouseCategoryFilter: (c: string) => void;
  setWarehouseSearch: (q: string) => void;
  setWarehouseShowArchived: (v: boolean) => void;

  recipesSearch: string;
  recipesCategory: string;
  setRecipesSearch: (q: string) => void;
  setRecipesCategory: (c: string) => void;

  // Pre-selected item when clicking "Receive" from warehouse/dashboard
  pendingReceiveItemId: number | null;
  setPendingReceiveItemId: (id: number | null) => void;

  // Staged Sales / Excel import draft (persists across route navigation)
  stagedSales: StagedSalesDraft;
  setStagedSales: (
    updater:
      | Partial<StagedSalesDraft>
      | ((prev: StagedSalesDraft) => StagedSalesDraft),
  ) => void;
  resetStagedSales: () => void;
}

const storedLang = localStorage.getItem("shopmonitor_lang");
const initialLang: LanguageCode =
  storedLang === "uk" || storedLang === "en" ? storedLang : "uk";

let toastSeq = 1;

const emptyStagedSales = (): StagedSalesDraft => ({
  uploadedFile: null,
  previewMeta: null,
  dateFrom: "",
  dateTo: "",
  appliedDateFrom: "",
  appliedDateTo: "",
  occurredAt: "",
  dateTouched: false,
  note: "",
  rows: [],
  onlyUnmapped: false,
});

export const useUiStore = create<UiState>((set) => ({
  lang: initialLang,
  langInitialized: storedLang === "uk" || storedLang === "en",
  setLang: (lang) => {
    localStorage.setItem("shopmonitor_lang", lang);
    document.documentElement.lang = lang;
    set({ lang, langInitialized: true });
  },
  initLangFromSettings: (defaultLang) =>
    set((state) => {
      if (state.langInitialized) return state;
      document.documentElement.lang = defaultLang;
      return { lang: defaultLang, langInitialized: true };
    }),

  mobileMenuOpen: false,
  setMobileMenuOpen: (mobileMenuOpen) => set({ mobileMenuOpen }),

  toasts: [],
  pushToast: (text, kind = "default") => {
    const id = toastSeq++;
    set((s) => ({ toasts: [...s.toasts, { id, text, kind }] }));
    setTimeout(() => {
      set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) }));
    }, 3400);
  },
  dismissToast: (id) =>
    set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })),

  warehouseTypeFilter: "",
  warehouseCategoryFilter: "",
  warehouseSearch: "",
  warehouseShowArchived: false,
  setWarehouseTypeFilter: (warehouseTypeFilter) => set({ warehouseTypeFilter }),
  setWarehouseCategoryFilter: (warehouseCategoryFilter) =>
    set({ warehouseCategoryFilter }),
  setWarehouseSearch: (warehouseSearch) => set({ warehouseSearch }),
  setWarehouseShowArchived: (warehouseShowArchived) =>
    set({ warehouseShowArchived }),

  recipesSearch: "",
  recipesCategory: "",
  setRecipesSearch: (recipesSearch) => set({ recipesSearch }),
  setRecipesCategory: (recipesCategory) => set({ recipesCategory }),

  pendingReceiveItemId: null,
  setPendingReceiveItemId: (pendingReceiveItemId) =>
    set({ pendingReceiveItemId }),

  stagedSales: emptyStagedSales(),
  setStagedSales: (updater) =>
    set((state) => ({
      stagedSales:
        typeof updater === "function"
          ? updater(state.stagedSales)
          : { ...state.stagedSales, ...updater },
    })),
  resetStagedSales: () => set({ stagedSales: emptyStagedSales() }),
}));
