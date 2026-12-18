import { useCallback, useMemo, useRef, useState, type ChangeEvent, type FormEvent } from "react";
import {
  Upload,
  Plus,
  Trash2,
  AlertTriangle,
  CheckCircle2,
  RotateCcw,
  RefreshCw,
  ChevronDown,
  ChevronRight,
  FileSpreadsheet,
  Search,
  ArrowUp,
  ArrowDown,
  X,
} from "lucide-react";
import {
  useAppSettings,
  useCreateSale,
  useDeleteMapping,
  useItems,
  useMappingsPaged,
  usePreviewSalesExcel,
  useRecipes,
  useRematchPosNames,
  useReverseSale,
  useSalesPaged,
} from "../lib/queries";
import {
  currentLocalDateTimeInput,
  formatDateTime,
  formatMoney,
  formatNumber,
  localDateTimeInputToIso,
  safeFiniteNumber,
  todayLocalDateStr,
} from "../lib/format";
import { localizeErrorMessage } from "../lib/errors";
import { useT } from "../lib/i18n";
import { useUiStore, type DraftSaleRow } from "../store/uiStore";
import { ConfirmModal } from "../components/ConfirmModal";
import { DecimalInput } from "../components/DecimalInput";
import { RecipeModal } from "../components/RecipeModal";
import { ItemModal } from "../components/ItemModal";
import { SearchableTargetSelect } from "../components/SearchableTargetSelect";
import { PaginationBar, SortableTh } from "../components/TableControls";
import { toggleSort } from "../lib/table";
import type {
  ExcelImportPreview,
  Item,
  PosNameMapping,
  Recipe,
  SaleBatch,
  SortDir,
  TargetType,
} from "../types/api";

type SalesTab = "new" | "history" | "mappings";

let draftSeq = 1;

function encodeTarget(type: TargetType | null, id: number | null): string {
  if (!type || !id) return "";
  return `${type}:${id}`;
}

function decodeTarget(val: string): {
  target_type: TargetType | null;
  target_id: number | null;
} {
  if (!val || !val.includes(":")) return { target_type: null, target_id: null };
  const [tp, rawId] = val.split(":");
  const id = Number(rawId);
  if ((tp === "recipe" || tp === "item") && id > 0) {
    return { target_type: tp, target_id: id };
  }
  return { target_type: null, target_id: null };
}

export function SalesPage() {
  const { t, lang } = useT();
  const { data: settings } = useAppSettings();
  const { data: recipes = [], isSuccess: recipesLoaded } = useRecipes();
  const { data: items = [], isSuccess: itemsLoaded } = useItems();
  const catalogLoaded = recipesLoaded && itemsLoaded;

  // Server-side pagination & sorting for History tab
  const [histPage, setHistPage] = useState(1);
  const [histPageSize, setHistPageSize] = useState(20);
  const [histSortBy, setHistSortBy] = useState("occurred_at");
  const [histSortDir, setHistSortDir] = useState<SortDir>("desc");

  const { data: pagedSales, isFetching: histFetching } = useSalesPaged({
    page: histPage,
    page_size: histPageSize,
    sort_by: histSortBy,
    sort_dir: histSortDir,
  });
  const salesBatches = pagedSales?.items ?? [];

  // Server-side pagination & sorting for Mappings tab
  const [mapPage, setMapPage] = useState(1);
  const [mapPageSize, setMapPageSize] = useState(20);
  const [mapSortBy, setMapSortBy] = useState("pos_name");
  const [mapSortDir, setMapSortDir] = useState<SortDir>("asc");
  const [mapSearch, setMapSearch] = useState("");

  const { data: pagedMappings, isFetching: mapFetching } = useMappingsPaged({
    page: mapPage,
    page_size: mapPageSize,
    sort_by: mapSortBy,
    sort_dir: mapSortDir,
    search: mapSearch || undefined,
  });
  const mappings = pagedMappings?.items ?? [];

  // Client-side sorting & pagination for Staged Preview table
  const [stagedPage, setStagedPage] = useState(1);
  const [stagedPageSize, setStagedPageSize] = useState(25);
  const [stagedSortBy, setStagedSortBy] = useState("line_total");
  const [stagedSortDir, setStagedSortDir] = useState<SortDir>("desc");

  const previewExcel = usePreviewSalesExcel();
  const rematchPos = useRematchPosNames();
  const createSale = useCreateSale();
  const reverseSale = useReverseSale();
  const deleteMapping = useDeleteMapping();
  const pushToast = useUiStore((s) => s.pushToast);

  // Staged import state persisted across navigation in Zustand
  const staged = useUiStore((s) => s.stagedSales);
  const setStagedSales = useUiStore((s) => s.setStagedSales);
  const resetStagedSales = useUiStore((s) => s.resetStagedSales);

  const {
    uploadedFile,
    previewMeta,
    dateFrom,
    dateTo,
    appliedDateFrom,
    appliedDateTo,
    occurredAt,
    dateTouched,
    note,
    rows,
    onlyUnmapped,
  } = staged;
  const effectiveOccurredAt = occurredAt || currentLocalDateTimeInput();
  const submittingRef = useRef(false);

  const [activeTab, setActiveTab] = useState<SalesTab>("new");
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [expandedBatchId, setExpandedBatchId] = useState<number | null>(null);

  // On-the-fly creation modal state for unmapped rows
  const [quickRecipeCtx, setQuickRecipeCtx] = useState<{
    rowKey: number;
    posName: string;
    salePrice: number;
  } | null>(null);
  const [quickItemCtx, setQuickItemCtx] = useState<{
    rowKey: number;
    posName: string;
    salePrice: number;
  } | null>(null);

  const activeRecipes = useMemo(
    () => recipes.filter((r) => r.is_active),
    [recipes],
  );
  // Include all active items (including utility items, which contribute COGS without stock deduction)
  const activeStockItems = useMemo(
    () => items.filter((i) => i.is_active),
    [items],
  );
  const activeRecipeById = useMemo(
    () => new Map(activeRecipes.map((r) => [r.id, r])),
    [activeRecipes],
  );
  const activeStockItemById = useMemo(
    () => new Map(activeStockItems.map((i) => [i.id, i])),
    [activeStockItems],
  );

  // Resolve target only if it still exists and is active (prevents stale Zustand targets after delete/archive)
  // While catalog queries are still loading, keep the staged target intact instead of falsely stripping it.
  const resolveValidTarget = useCallback(
    (encoded: string): string => {
      if (!encoded) return "";
      if (!catalogLoaded) return encoded;
      const { target_type, target_id } = decodeTarget(encoded);
      if (target_type === "recipe" && target_id && activeRecipeById.has(target_id)) {
        return encoded;
      }
      if (target_type === "item" && target_id && activeStockItemById.has(target_id)) {
        return encoded;
      }
      return "";
    },
    [catalogLoaded, activeRecipeById, activeStockItemById],
  );

  const applyPreviewResult = (
    res: ExcelImportPreview,
    file: File,
    keepDates = false,
  ) => {
    const nextDateFrom = keepDates ? dateFrom : res.date_min || "";
    const nextDateTo = keepDates ? dateTo : res.date_max || "";
    const today = todayLocalDateStr();
    const defaultOccurred =
      nextDateTo && nextDateTo < today
        ? `${nextDateTo}T12:00`
        : currentLocalDateTimeInput();
    setStagedSales((prev) => ({
      ...prev,
      uploadedFile: file,
      previewMeta: res,
      dateFrom: nextDateFrom,
      dateTo: nextDateTo,
      appliedDateFrom: nextDateFrom,
      appliedDateTo: nextDateTo,
      occurredAt: defaultOccurred,
      dateTouched: false,
      onlyUnmapped: false,
      rows: res.rows.map((r) => ({
        key: draftSeq++,
        pos_name: r.pos_name,
        quantity: String(r.quantity),
        unit_price: String(r.unit_price),
        line_total: String(r.line_total),
        target: encodeTarget(r.target_type, r.target_id),
        isManual: false,
      })),
    }));
    setStagedPage(1);
  };

  const handleFileChange = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
      const res = await previewExcel.mutateAsync({ file });
      applyPreviewResult(res, file, false);
    } catch (err) {
      pushToast(
        localizeErrorMessage(err instanceof Error ? err.message : String(err), lang),
        "error",
      );
    } finally {
      e.target.value = "";
    }
  };

  const [confirmRefilterOpen, setConfirmRefilterOpen] = useState(false);
  const [confirmDupPostOpen, setConfirmDupPostOpen] = useState(false);
  const [reverseBatchTarget, setReverseBatchTarget] = useState<SaleBatch | null>(null);
  const [deleteMappingTarget, setDeleteMappingTarget] = useState<PosNameMapping | null>(null);

  const executeRefilterByDate = async () => {
    if (!uploadedFile) return;
    try {
      const res = await previewExcel.mutateAsync({
        file: uploadedFile,
        dateFrom: dateFrom || undefined,
        dateTo: dateTo || undefined,
      });
      setConfirmRefilterOpen(false);
      applyPreviewResult(res, uploadedFile, true);
    } catch (err) {
      setConfirmRefilterOpen(false);
      pushToast(
        localizeErrorMessage(err instanceof Error ? err.message : String(err), lang),
        "error",
      );
    }
  };

  const handleRefilterByDate = async () => {
    if (!uploadedFile) return;
    if (dateFrom && dateTo && dateFrom > dateTo) {
      pushToast(t("val.invalidDateRange"), "error");
      return;
    }
    if (rows.length > 0) {
      setConfirmRefilterOpen(true);
      return;
    }
    await executeRefilterByDate();
  };

  const handleRefreshMatches = async () => {
    if (rows.length === 0 || !catalogLoaded) return;
    const unmappedNames = Array.from(
      new Set(
        rows
          .filter((r) => !resolveValidTarget(r.target) && r.pos_name.trim())
          .map((r) => r.pos_name.trim()),
      ),
    );
    try {
      const matches = await rematchPos.mutateAsync(unmappedNames);
      const matchMap = new Map(
        matches
          .filter((m) => m.target_type && m.target_id)
          .map((m) => [
            m.pos_name.trim().toLowerCase(),
            encodeTarget(m.target_type, m.target_id),
          ]),
      );

      let newlyMatched = 0;
      let stillUnmapped = 0;
      setStagedSales((prev) => ({
        ...prev,
        rows: prev.rows.map((r) => {
          const valid = resolveValidTarget(r.target);
          if (valid) return r;
          const found = matchMap.get(r.pos_name.trim().toLowerCase());
          if (found) {
            newlyMatched++;
            return { ...r, target: found };
          }
          stillUnmapped++;
          return { ...r, target: "" };
        }),
      }));

      pushToast(
        t("sales.refreshedToast")
          .replace("{matched}", String(newlyMatched))
          .replace("{remaining}", String(stillUnmapped)),
        newlyMatched > 0 ? "success" : "default",
      );
    } catch (err) {
      pushToast(
        localizeErrorMessage(err instanceof Error ? err.message : String(err), lang),
        "error",
      );
    }
  };

  const linkTargetForPosName = (
    rowKey: number,
    posName: string,
    encodedTarget: string,
    savedName: string,
    savedSalePrice: number | null,
  ) => {
    const normalized = posName.trim().toLowerCase();
    setStagedSales((prev) => ({
      ...prev,
      rows: prev.rows.map((r) => {
        if (r.key === rowKey) {
          const next: DraftSaleRow = { ...r, target: encodedTarget };
          if (r.isManual) {
            const canFillName =
              !r.pos_name.trim() ||
              (Boolean(r.autoName) && r.pos_name === r.autoName);
            if (canFillName && savedName) {
              next.pos_name = savedName;
              next.autoName = savedName;
            }
            const canFillPrice =
              r.unit_price.trim() === "" ||
              safeFiniteNumber(r.unit_price, 0) === 0 ||
              (Boolean(r.autoName) && r.pos_name === r.autoName);
            if (canFillPrice && savedSalePrice != null) {
              next.unit_price = String(savedSalePrice);
              const q = safeFiniteNumber(r.quantity, 0);
              if (q > 0) {
                next.line_total = String(Number((q * savedSalePrice).toFixed(2)));
              }
            }
          }
          return next;
        }
        if (normalized && r.pos_name.trim().toLowerCase() === normalized) {
          return { ...r, target: encodedTarget };
        }
        return r;
      }),
    }));
  };

  const handleQuickRecipeSaved = (saved: Recipe) => {
    if (!quickRecipeCtx) return;
    linkTargetForPosName(
      quickRecipeCtx.rowKey,
      quickRecipeCtx.posName,
      `recipe:${saved.id}`,
      saved.name,
      saved.sale_price,
    );
  };

  const handleQuickItemSaved = (saved: Item) => {
    if (!quickItemCtx) return;
    linkTargetForPosName(
      quickItemCtx.rowKey,
      quickItemCtx.posName,
      `item:${saved.id}`,
      saved.name,
      saved.sale_price,
    );
  };

  const addManualRow = () => {
    setStagedSales((prev) => ({
      ...prev,
      occurredAt: prev.occurredAt || currentLocalDateTimeInput(),
      rows: [
        ...prev.rows,
        {
          key: draftSeq++,
          pos_name: "",
          quantity: "1",
          unit_price: "0",
          line_total: "0",
          target: "",
          isManual: true,
          autoName: "",
        },
      ],
    }));
  };

  const updateRowField = (
    key: number,
    field: keyof Omit<DraftSaleRow, "key" | "isManual" | "autoName">,
    value: string,
  ) => {
    setStagedSales((prev) => {
      const current = prev.rows.find((r) => r.key === key);
      return {
        ...prev,
        rows: prev.rows.map((r) => {
          if (r.key === key) {
            const next: DraftSaleRow = { ...r, [field]: value };
            if (field === "pos_name") {
              next.autoName = undefined;
            }
            if (field === "quantity" || field === "unit_price") {
              const q = Number(field === "quantity" ? value : r.quantity);
              const p = Number(field === "unit_price" ? value : r.unit_price);
              if (Number.isFinite(q) && Number.isFinite(p)) {
                next.line_total = String(Number((q * p).toFixed(2)));
              }
            }
            if (field === "target") {
              const { target_type, target_id } = decodeTarget(value);
              const canOverwriteAuto =
                !r.pos_name.trim() ||
                (Boolean(r.isManual) && Boolean(r.autoName) && r.pos_name === r.autoName);
              // Never overwrite an imported POS row's price (e.g. valid $0 promo/complimentary lines)
              const canAutoFillPrice =
                Boolean(r.isManual) &&
                (r.unit_price.trim() === "" ||
                  Number(r.unit_price) === 0 ||
                  (Boolean(r.autoName) && r.pos_name === r.autoName));
              if (target_type === "recipe" && target_id) {
                const rec = activeRecipeById.get(target_id);
                if (rec) {
                  if (canOverwriteAuto) {
                    next.pos_name = rec.name;
                    next.autoName = rec.name;
                  }
                  if (canAutoFillPrice) {
                    next.unit_price = String(rec.sale_price);
                    const q = safeFiniteNumber(r.quantity, 0);
                    if (q > 0) {
                      next.line_total = String(
                        Number((q * rec.sale_price).toFixed(2)),
                      );
                    }
                  }
                }
              } else if (target_type === "item" && target_id) {
                const it = activeStockItemById.get(target_id);
                if (it) {
                  if (canOverwriteAuto) {
                    next.pos_name = it.name;
                    next.autoName = it.name;
                  }
                  if (canAutoFillPrice) {
                    const nextPrice = it.sale_price ?? 0;
                    next.unit_price = String(nextPrice);
                    const q = safeFiniteNumber(r.quantity, 0);
                    if (q > 0) {
                      next.line_total = String(
                        Number((q * nextPrice).toFixed(2)),
                      );
                    }
                  }
                }
              }
            }
            return next;
          }
          // Propagate chosen mapping to other Excel rows with the exact same POS name (e.g. price tiers)
          if (
            field === "target" &&
            current &&
            !current.isManual &&
            current.pos_name.trim() &&
            r.pos_name.trim().toLowerCase() ===
              current.pos_name.trim().toLowerCase()
          ) {
            return { ...r, target: value };
          }
          return r;
        }),
      };
    });
  };

  const removeRow = (key: number) =>
    setStagedSales((prev) => {
      const nextRows = prev.rows.filter((r) => r.key !== key);
      if (nextRows.length === 0) {
        return {
          ...prev,
          uploadedFile: null,
          previewMeta: null,
          dateFrom: "",
          dateTo: "",
          appliedDateFrom: "",
          appliedDateTo: "",
          onlyUnmapped: false,
          rows: [],
        };
      }
      return { ...prev, rows: nextRows };
    });

  const getRowEstCogs = useCallback(
    (row: DraftSaleRow): number => {
      const qty = Number(row.quantity);
      if (!(qty > 0)) return 0;
      const valid = resolveValidTarget(row.target);
      const { target_type, target_id } = decodeTarget(valid);
      if (target_type === "recipe" && target_id) {
        const rec = activeRecipeById.get(target_id);
        return rec ? qty * rec.cost_price : 0;
      }
      if (target_type === "item" && target_id) {
        const it = activeStockItemById.get(target_id);
        return it ? qty * it.purchase_price : 0;
      }
      return 0;
    },
    [resolveValidTarget, activeRecipeById, activeStockItemById],
  );

  const summary = useMemo(() => {
    let revenue = 0;
    let cogs = 0;
    let unmapped = 0;
    for (const r of rows) {
      revenue += safeFiniteNumber(r.line_total, 0);
      cogs += getRowEstCogs(r);
      if (!resolveValidTarget(r.target)) unmapped++;
    }
    return { revenue, cogs, profit: revenue - cogs, unmapped };
  }, [rows, getRowEstCogs, resolveValidTarget]);

  const visibleRows = useMemo(() => {
    const filtered = onlyUnmapped
      ? rows.filter((r) => !resolveValidTarget(r.target))
      : [...rows];
    const locale = lang === "uk" ? "uk" : "en";
    const mult = stagedSortDir === "asc" ? 1 : -1;
    filtered.sort((a, b) => {
      if (stagedSortBy === "pos_name") {
        return a.pos_name.localeCompare(b.pos_name, locale, { sensitivity: "base" }) * mult;
      }
      if (stagedSortBy === "quantity") {
        return (safeFiniteNumber(a.quantity, 0) - safeFiniteNumber(b.quantity, 0)) * mult;
      }
      if (stagedSortBy === "unit_price") {
        return (safeFiniteNumber(a.unit_price, 0) - safeFiniteNumber(b.unit_price, 0)) * mult;
      }
      if (stagedSortBy === "cogs") {
        return (getRowEstCogs(a) - getRowEstCogs(b)) * mult;
      }
      return (safeFiniteNumber(a.line_total, 0) - safeFiniteNumber(b.line_total, 0)) * mult;
    });
    return filtered;
  }, [rows, onlyUnmapped, stagedSortBy, stagedSortDir, lang, getRowEstCogs, resolveValidTarget]);

  const stagedTotalPages = Math.max(1, Math.ceil(visibleRows.length / stagedPageSize));
  const safeStagedPage = Math.min(stagedPage, stagedTotalPages);
  const pagedStagedRows = useMemo(() => {
    const start = (safeStagedPage - 1) * stagedPageSize;
    return visibleRows.slice(start, start + stagedPageSize);
  }, [visibleRows, safeStagedPage, stagedPageSize]);

  const handleStagedSort = (field: string) => {
    const next = toggleSort(
      stagedSortBy,
      stagedSortDir,
      field,
      field === "pos_name" ? "asc" : "desc",
    );
    setStagedSortBy(next.sortBy);
    setStagedSortDir(next.sortDir);
    setStagedPage(1);
  };

  const handleMapSort = (field: string) => {
    const next = toggleSort(mapSortBy, mapSortDir, field, "asc");
    setMapSortBy(next.sortBy);
    setMapSortDir(next.sortDir);
    setMapPage(1);
  };

  const submitSales = async (skipDupConfirm: boolean) => {
    if (rows.length === 0 || !catalogLoaded || submittingRef.current) return;

    if (appliedDateFrom && appliedDateTo && appliedDateFrom > appliedDateTo) {
      pushToast(t("val.invalidDateRange"), "error");
      return;
    }

    const lines = [];
    for (const r of rows) {
      const cleanedName = r.pos_name.trim();
      const qty = r.quantity.trim() === "" ? Number.NaN : Number(r.quantity);
      const price = r.unit_price.trim() === "" ? Number.NaN : Number(r.unit_price);
      const total = r.line_total.trim() === "" ? Number.NaN : Number(r.line_total);
      if (!cleanedName) {
        pushToast(t("val.nonEmptyName"), "error");
        return;
      }
      if (!Number.isFinite(qty) || qty <= 0) {
        pushToast(t("val.positiveQty"), "error");
        return;
      }
      if (!Number.isFinite(price) || price < 0 || !Number.isFinite(total) || total < 0) {
        pushToast(t("val.nonNegativeAmount"), "error");
        return;
      }
      const validTarget = resolveValidTarget(r.target);
      const { target_type, target_id } = decodeTarget(validTarget);
      const targetName =
        target_type === "recipe" && target_id
          ? activeRecipeById.get(target_id)?.name || ""
          : target_type === "item" && target_id
            ? activeStockItemById.get(target_id)?.name || ""
            : "";
      // Save POS alias only for imported Excel rows whose POS name differs from the catalog target name
      const shouldSaveMapping =
        Boolean(previewMeta) &&
        !r.isManual &&
        Boolean(target_type && target_id) &&
        cleanedName.toLowerCase() !== targetName.trim().toLowerCase();

      lines.push({
        pos_name: cleanedName,
        quantity: qty,
        unit_price: price,
        line_total: total,
        target_type,
        target_id,
        save_mapping: shouldSaveMapping,
      });
    }

    if (!skipDupConfirm && previewMeta && previewMeta.duplicate_receipt_count > 0) {
      setConfirmDupPostOpen(true);
      return;
    }

    submittingRef.current = true;
    try {
      const isoOccurredAt = dateTouched
        ? localDateTimeInputToIso(occurredAt)
        : null;
      await createSale.mutateAsync({
        source: previewMeta ? "excel" : "manual",
        source_filename: previewMeta?.filename || "",
        occurred_at: isoOccurredAt,
        date_from: previewMeta ? appliedDateFrom || null : null,
        date_to: previewMeta ? appliedDateTo || null : null,
        receipt_count: previewMeta?.receipt_count || 0,
        fiscal_receipt_ids: previewMeta?.fiscal_receipt_ids || [],
        allow_duplicate_receipts: skipDupConfirm,
        note: note.trim(),
        lines,
      });
      setConfirmDupPostOpen(false);
      resetStagedSales();
      pushToast(t("toast.saleDone"), "success");
      setActiveTab("history");
    } catch (err) {
      setConfirmDupPostOpen(false);
      pushToast(
        localizeErrorMessage(err instanceof Error ? err.message : String(err), lang),
        "error",
      );
    } finally {
      submittingRef.current = false;
    }
  };

  const handlePostSales = async (e: FormEvent) => {
    e.preventDefault();
    await submitSales(false);
  };

  const handleConfirmReverseBatch = async () => {
    if (!reverseBatchTarget) return;
    try {
      await reverseSale.mutateAsync(reverseBatchTarget.id);
      setReverseBatchTarget(null);
      pushToast(t("toast.reversed"), "success");
    } catch (err) {
      setReverseBatchTarget(null);
      pushToast(
        localizeErrorMessage(err instanceof Error ? err.message : String(err), lang),
        "error",
      );
    }
  };

  const handleConfirmDeleteMapping = async () => {
    if (!deleteMappingTarget) return;
    try {
      await deleteMapping.mutateAsync(deleteMappingTarget.id);
      setDeleteMappingTarget(null);
      pushToast(t("toast.deleted"), "success");
    } catch (err) {
      setDeleteMappingTarget(null);
      pushToast(
        localizeErrorMessage(err instanceof Error ? err.message : String(err), lang),
        "error",
      );
    }
  };

  return (
    <div className="space-y-4">
      {/* Sub-navigation tabs */}
      <div className="inline-flex rounded-lg border border-stone-200 bg-white p-1">
        {(
          [
            ["new", t("sales.tabNew")],
            ["history", `${t("sales.tabHistory")} (${pagedSales?.total ?? 0})`],
            ["mappings", `${t("sales.tabMappings")} (${pagedMappings?.total ?? 0})`],
          ] as [SalesTab, string][]
        ).map(([tabKey, label]) => (
          <button
            key={tabKey}
            type="button"
            onClick={() => setActiveTab(tabKey)}
            className={`rounded-md px-3.5 py-1.5 text-xs font-semibold transition ${
              activeTab === tabKey
                ? "bg-espresso-700 text-white"
                : "text-stone-600 hover:text-stone-900"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {/* TAB 1: NEW SALES / EXCEL IMPORT */}
      {activeTab === "new" && (
        <div className="space-y-4">
          {/* Upload card */}
          <div className="rounded-xl border border-stone-200 bg-white p-5 shadow-xs">
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div>
                <h2 className="flex items-center gap-2 text-sm font-semibold text-stone-900">
                  <FileSpreadsheet className="h-4 w-4 text-espresso-700" />
                  {t("sales.uploadTitle")}
                </h2>
                <p className="mt-0.5 text-xs text-stone-500">
                  {t("sales.uploadHint")}
                </p>
              </div>
              <div className="flex items-center gap-2">
                <input
                  ref={fileInputRef}
                  type="file"
                  accept=".xlsx"
                  onChange={handleFileChange}
                  className="hidden"
                />
                <button
                  type="button"
                  onClick={() => fileInputRef.current?.click()}
                  disabled={previewExcel.isPending}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-espresso-700 px-3.5 py-2 text-xs font-semibold text-white hover:bg-espresso-800 disabled:opacity-50"
                >
                  <Upload className="h-3.5 w-3.5" />
                  {previewExcel.isPending
                    ? t("sales.parsing")
                    : t("sales.chooseFile")}
                </button>
                {(previewMeta || rows.length > 0) && (
                  <button
                    type="button"
                    onClick={resetStagedSales}
                    className="inline-flex items-center gap-1 rounded-lg border border-stone-300 bg-white px-3 py-2 text-xs font-semibold text-stone-700 hover:bg-stone-100"
                  >
                    <X className="h-3.5 w-3.5" />
                    {t("sales.clearImport")}
                  </button>
                )}
              </div>
            </div>

            {previewMeta && (
              <div className="mt-4 space-y-3 border-t border-stone-200 pt-4">
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <span className="rounded-full bg-espresso-100 px-2.5 py-0.5 font-semibold text-espresso-800">
                    {previewMeta.format_detected === "ua_prro"
                      ? t("sales.formatPrro")
                      : t("sales.formatGeneric")}
                  </span>
                  <span className="font-medium text-stone-800">
                    {previewMeta.filename}
                  </span>
                  {previewMeta.receipt_count > 0 && (
                    <span className="text-stone-500">
                      · {t("sales.receiptsCount")}:{" "}
                      <strong>{previewMeta.receipt_count}</strong>
                    </span>
                  )}
                  <span className="text-stone-500">
                    · {t("sales.skippedRows")}: {previewMeta.skipped_rows}
                  </span>
                </div>

                {previewMeta.duplicate_receipt_count > 0 && (
                  <div className="flex items-center gap-2 rounded-lg border border-amber-300 bg-amber-50 px-3.5 py-2.5 text-xs font-medium text-amber-900">
                    <AlertTriangle className="h-4 w-4 shrink-0 text-amber-600" />
                    <span>
                      {t("sales.dupWarning")}{" "}
                      <strong>{previewMeta.duplicate_receipt_count}</strong> /{" "}
                      {previewMeta.receipt_count}
                    </span>
                  </div>
                )}

                {previewMeta.refund_rows_skipped > 0 && (
                  <div className="flex items-center gap-2 rounded-lg border border-amber-300 bg-amber-50 px-3.5 py-2.5 text-xs font-medium text-amber-900">
                    <AlertTriangle className="h-4 w-4 shrink-0 text-amber-600" />
                    <span>
                      {t("sales.refundWarning").replace(
                        "{count}",
                        String(previewMeta.refund_rows_skipped),
                      )}
                    </span>
                  </div>
                )}

                {previewMeta.available_dates.length > 1 && (
                  <div className="flex flex-wrap items-end gap-2.5 rounded-lg border border-stone-200 bg-stone-50 p-3">
                    <div>
                      <label className="mb-1 block text-[11px] font-semibold text-stone-600">
                        {t("sales.dateFrom")}
                      </label>
                      <input
                        type="date"
                        value={dateFrom}
                        min={previewMeta.date_min || undefined}
                        max={previewMeta.date_max || undefined}
                        onChange={(e) =>
                          setStagedSales({ dateFrom: e.target.value })
                        }
                        className="h-8 rounded-lg border border-stone-300 bg-white px-2.5 text-xs"
                      />
                    </div>
                    <div>
                      <label className="mb-1 block text-[11px] font-semibold text-stone-600">
                        {t("sales.dateTo")}
                      </label>
                      <input
                        type="date"
                        value={dateTo}
                        min={previewMeta.date_min || undefined}
                        max={previewMeta.date_max || undefined}
                        onChange={(e) =>
                          setStagedSales({ dateTo: e.target.value })
                        }
                        className="h-8 rounded-lg border border-stone-300 bg-white px-2.5 text-xs"
                      />
                    </div>
                    <button
                      type="button"
                      onClick={handleRefilterByDate}
                      disabled={previewExcel.isPending || !uploadedFile}
                      className="h-8 rounded-lg border border-stone-300 bg-white px-3 text-xs font-semibold text-stone-700 hover:bg-stone-100 disabled:opacity-50"
                    >
                      {t("sales.applyFilter")}
                    </button>
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Editable sales table & posting form */}
          <form
            noValidate
            onSubmit={handlePostSales}
            className="overflow-hidden rounded-xl border border-stone-200 bg-white shadow-xs"
          >
            <div className="flex flex-wrap items-end justify-between gap-3 border-b border-stone-200 px-5 py-4">
              <div className="flex flex-wrap items-end gap-3">
                <div>
                  <label className="mb-1 block text-[11px] font-semibold text-stone-600">
                    {t("sales.operationDate")}
                  </label>
                  <input
                    type="datetime-local"
                    value={effectiveOccurredAt}
                    onChange={(e) =>
                      setStagedSales({ occurredAt: e.target.value, dateTouched: true })
                    }
                    className="h-9 rounded-lg border border-stone-300 bg-white px-2.5 text-sm"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[11px] font-semibold text-stone-600">
                    {t("sales.note")}
                  </label>
                  <input
                    value={note}
                    onChange={(e) => setStagedSales({ note: e.target.value })}
                    placeholder={t("sales.notePlaceholder")}
                    className="h-9 w-64 rounded-lg border border-stone-300 bg-white px-3 text-sm"
                  />
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                {rows.length > 0 && (
                  <>
                    <div className="inline-flex rounded-lg border border-stone-200 bg-stone-50 p-0.5 text-xs">
                      <button
                        type="button"
                        onClick={() => {
                          setStagedSales({ onlyUnmapped: false });
                          setStagedPage(1);
                        }}
                        className={`rounded-md px-2.5 py-1 font-medium ${
                          !onlyUnmapped
                            ? "bg-white text-stone-900 shadow-xs"
                            : "text-stone-500"
                        }`}
                      >
                        {t("sales.filterAll")} ({rows.length})
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setStagedSales({ onlyUnmapped: true });
                          setStagedPage(1);
                        }}
                        className={`rounded-md px-2.5 py-1 font-medium ${
                          onlyUnmapped
                            ? "bg-white text-amber-800 shadow-xs"
                            : "text-stone-500"
                        }`}
                      >
                        {t("sales.filterUnmapped")} ({summary.unmapped})
                      </button>
                    </div>

                    <button
                      type="button"
                      onClick={handleRefreshMatches}
                      disabled={rematchPos.isPending || !catalogLoaded}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-stone-300 bg-white px-3 py-2 text-xs font-semibold text-stone-700 hover:bg-stone-100 disabled:opacity-50"
                    >
                      <RefreshCw
                        className={`h-3.5 w-3.5 ${rematchPos.isPending ? "animate-spin" : ""}`}
                      />
                      {rematchPos.isPending
                        ? t("sales.refreshing")
                        : t("sales.refreshMatches")}
                    </button>
                  </>
                )}

                <button
                  type="button"
                  onClick={addManualRow}
                  className="inline-flex items-center gap-1 rounded-lg border border-stone-300 bg-white px-3 py-2 text-xs font-semibold text-stone-700 hover:bg-stone-100"
                >
                  <Plus className="h-3.5 w-3.5" />
                  {t("sales.addRow")}
                </button>
              </div>
            </div>

            {rows.length === 0 ? (
              <div className="px-6 py-12 text-center text-sm text-stone-500">
                {t("sales.emptyPreview")}
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-sm">
                  <thead>
                    <tr className="border-b border-stone-200 bg-stone-50/80 text-xs">
                      <SortableTh
                        label={t("sales.colPosName")}
                        field="pos_name"
                        sortBy={stagedSortBy}
                        sortDir={stagedSortDir}
                        onSort={handleStagedSort}
                        className="px-3 py-2.5"
                      />
                      <th className="px-3 py-2.5 text-left text-xs font-semibold text-stone-500">
                        {t("sales.colTarget")}
                      </th>
                      <SortableTh
                        label={t("sales.colQty")}
                        field="quantity"
                        sortBy={stagedSortBy}
                        sortDir={stagedSortDir}
                        onSort={handleStagedSort}
                        align="right"
                        className="w-24 px-3 py-2.5"
                      />
                      <SortableTh
                        label={t("sales.colPrice")}
                        field="unit_price"
                        sortBy={stagedSortBy}
                        sortDir={stagedSortDir}
                        onSort={handleStagedSort}
                        align="right"
                        className="w-28 px-3 py-2.5"
                      />
                      <SortableTh
                        label={t("sales.colTotal")}
                        field="line_total"
                        sortBy={stagedSortBy}
                        sortDir={stagedSortDir}
                        onSort={handleStagedSort}
                        align="right"
                        className="w-28 px-3 py-2.5"
                      />
                      <SortableTh
                        label={t("sales.colCogs")}
                        field="cogs"
                        sortBy={stagedSortBy}
                        sortDir={stagedSortDir}
                        onSort={handleStagedSort}
                        align="right"
                        className="w-24 px-3 py-2.5"
                      />
                      <th className="w-10 px-2 py-2.5"></th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-stone-100">
                    {pagedStagedRows.map((row) => {
                      const estCogs = getRowEstCogs(row);
                      const effectiveTarget = resolveValidTarget(row.target);
                      const isMapped = Boolean(effectiveTarget);
                      return (
                        <tr
                          key={row.key}
                          className={
                            isMapped ? "hover:bg-stone-50/70" : "bg-amber-50/40"
                          }
                        >
                          <td className="px-3 py-2">
                            <input
                              required
                              value={row.pos_name}
                              onChange={(e) =>
                                updateRowField(row.key, "pos_name", e.target.value)
                              }
                              className="h-8 w-full min-w-[160px] rounded-md border border-stone-300 bg-white px-2 text-xs focus:border-espresso-700 focus:outline-none"
                            />
                          </td>
                          <td className="px-3 py-2">
                            <div className="flex flex-wrap items-center gap-1.5">
                              {isMapped ? (
                                <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-600" />
                              ) : (
                                <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-amber-500" />
                              )}
                              <SearchableTargetSelect
                                recipes={activeRecipes}
                                items={activeStockItems}
                                value={effectiveTarget}
                                settings={settings}
                                isMapped={isMapped}
                                onChange={(val) =>
                                  updateRowField(row.key, "target", val)
                                }
                              />
                              {!isMapped && (
                                <div className="flex shrink-0 items-center gap-1">
                                  <button
                                    type="button"
                                    onClick={() =>
                                      setQuickRecipeCtx({
                                        rowKey: row.key,
                                        posName: row.pos_name.trim(),
                                        salePrice: safeFiniteNumber(row.unit_price, 0),
                                      })
                                    }
                                    className="h-7 rounded-md border border-espresso-200 bg-espresso-50 px-2 text-[11px] font-semibold text-espresso-800 hover:bg-espresso-100"
                                  >
                                    {t("sales.createRecipeBtn")}
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() =>
                                      setQuickItemCtx({
                                        rowKey: row.key,
                                        posName: row.pos_name.trim(),
                                        salePrice: safeFiniteNumber(row.unit_price, 0),
                                      })
                                    }
                                    className="h-7 rounded-md border border-amber-200 bg-amber-50 px-2 text-[11px] font-semibold text-amber-900 hover:bg-amber-100"
                                  >
                                    {t("sales.createItemBtn")}
                                  </button>
                                </div>
                              )}
                            </div>
                          </td>
                          <td className="px-3 py-2">
                            <DecimalInput
                              required
                              value={row.quantity}
                              onValueChange={(val) =>
                                updateRowField(row.key, "quantity", val)
                              }
                              className="h-8 w-full rounded-md border border-stone-300 bg-white px-2 text-right text-xs focus:border-espresso-700 focus:outline-none"
                            />
                          </td>
                          <td className="px-3 py-2">
                            <DecimalInput
                              required
                              value={row.unit_price}
                              onValueChange={(val) =>
                                updateRowField(row.key, "unit_price", val)
                              }
                              className="h-8 w-full rounded-md border border-stone-300 bg-white px-2 text-right text-xs focus:border-espresso-700 focus:outline-none"
                            />
                          </td>
                          <td className="px-3 py-2">
                            <DecimalInput
                              required
                              value={row.line_total}
                              onValueChange={(val) =>
                                updateRowField(row.key, "line_total", val)
                              }
                              className="h-8 w-full rounded-md border border-stone-300 bg-white px-2 text-right text-xs font-medium focus:border-espresso-700 focus:outline-none"
                            />
                          </td>
                          <td className="px-3 py-2 text-right text-xs text-stone-500 whitespace-nowrap">
                            {isMapped
                              ? formatMoney(estCogs, settings, lang)
                              : "—"}
                          </td>
                          <td className="px-2 py-2 text-right">
                            <button
                              type="button"
                              onClick={() => removeRow(row.key)}
                              aria-label="Delete row"
                              className="grid h-7 w-7 place-items-center rounded-md text-stone-400 hover:bg-red-50 hover:text-red-700"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
                <PaginationBar
                  page={safeStagedPage}
                  pageSize={stagedPageSize}
                  total={visibleRows.length}
                  totalPages={stagedTotalPages}
                  pageSizes={[25, 50, 100]}
                  onPageChange={setStagedPage}
                  onPageSizeChange={(sz) => {
                    setStagedPageSize(sz);
                    setStagedPage(1);
                  }}
                />
              </div>
            )}

            {/* Footer totals & Post Operation button */}
            {rows.length > 0 && (
              <div className="space-y-3 border-t border-stone-200 bg-stone-50/70 px-5 py-4">
                {summary.unmapped > 0 && (
                  <div className="flex items-center gap-2 text-xs text-amber-800">
                    <AlertTriangle className="h-4 w-4 shrink-0 text-amber-600" />
                    <span>
                      {t("sales.unmappedWarning").replace(
                        "{count}",
                        String(summary.unmapped),
                      )}
                    </span>
                  </div>
                )}

                <div className="flex flex-wrap items-center justify-between gap-4">
                  <div className="flex flex-wrap gap-6 text-sm">
                    <div>
                      <span className="text-stone-500">{t("sales.totalRevenue")}: </span>
                      <strong className="text-stone-900">
                        {formatMoney(summary.revenue, settings, lang)}
                      </strong>
                    </div>
                    <div>
                      <span className="text-stone-500">{t("sales.estCogs")}: </span>
                      <strong className="text-stone-900">
                        {formatMoney(summary.cogs, settings, lang)}
                      </strong>
                    </div>
                    <div>
                      <span className="text-stone-500">{t("sales.estProfit")}: </span>
                      <strong
                        className={
                          summary.profit >= 0 ? "text-emerald-700" : "text-red-700"
                        }
                      >
                        {formatMoney(summary.profit, settings, lang)}
                      </strong>
                    </div>
                  </div>

                  <button
                    type="submit"
                    disabled={createSale.isPending || !catalogLoaded}
                    className="rounded-lg bg-espresso-700 px-5 py-2.5 text-xs font-semibold text-white shadow-xs hover:bg-espresso-800 disabled:opacity-50"
                  >
                    {t("sales.postBtn")}
                  </button>
                </div>
              </div>
            )}
          </form>
        </div>
      )}

      {/* TAB 2: SALES HISTORY */}
      {activeTab === "history" && (
        <div className="overflow-hidden rounded-xl border border-stone-200 bg-white shadow-xs">
          <div className="flex flex-wrap items-center justify-end gap-2 border-b border-stone-200 bg-stone-50/60 px-4 py-2.5 text-xs">
            <span className="text-stone-500">{t("table.sortBy")}:</span>
            <select
              value={histSortBy}
              onChange={(e) => {
                setHistSortBy(e.target.value);
                setHistPage(1);
              }}
              className="h-7 rounded-md border border-stone-300 bg-white px-2 text-xs"
            >
              <option value="occurred_at">{t("rcv.colDate")}</option>
              <option value="total_revenue">{t("sales.totalRevenue")}</option>
              <option value="total_cogs">{t("sales.estCogs")}</option>
              <option value="gross_profit">{t("sales.estProfit")}</option>
              <option value="receipt_count">{t("sales.receiptsCount")}</option>
            </select>
            <button
              type="button"
              onClick={() => {
                setHistSortDir((d) => (d === "asc" ? "desc" : "asc"));
                setHistPage(1);
              }}
              className="grid h-7 w-7 place-items-center rounded-md border border-stone-300 bg-white text-stone-700 hover:bg-stone-100"
              aria-label="Toggle sort direction"
            >
              {histSortDir === "asc" ? (
                <ArrowUp className="h-3.5 w-3.5" />
              ) : (
                <ArrowDown className="h-3.5 w-3.5" />
              )}
            </button>
          </div>
          {salesBatches.length === 0 ? (
            <div className="p-10 text-center text-sm text-stone-500">
              {t("sales.historyEmpty")}
            </div>
          ) : (
            <div className="divide-y divide-stone-200">
              {salesBatches.map((batch) => {
                const expanded = expandedBatchId === batch.id;
                return (
                  <div
                    key={batch.id}
                    className={batch.is_reversed ? "bg-stone-50/70 opacity-60" : ""}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-3.5">
                      <button
                        type="button"
                        onClick={() =>
                          setExpandedBatchId(expanded ? null : batch.id)
                        }
                        className="flex items-center gap-2.5 text-left"
                      >
                        {expanded ? (
                          <ChevronDown className="h-4 w-4 text-stone-400" />
                        ) : (
                          <ChevronRight className="h-4 w-4 text-stone-400" />
                        )}
                        <div>
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="font-semibold text-stone-900">
                              #{batch.id} · {formatDateTime(batch.occurred_at, lang)}
                            </span>
                            <span
                              className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                                batch.source === "excel"
                                  ? "bg-sky-50 text-sky-800"
                                  : "bg-stone-100 text-stone-700"
                              }`}
                            >
                              {batch.source === "excel"
                                ? t("sales.sourceExcel")
                                : t("sales.sourceManual")}
                            </span>
                            {batch.is_reversed && (
                              <span className="rounded-full bg-red-50 px-2 py-0.5 text-[11px] font-semibold text-red-700">
                                {t("rcv.reversedBadge")}
                                {batch.reversed_at ? ` · ${formatDateTime(batch.reversed_at, lang)}` : ""}
                              </span>
                            )}
                          </div>
                          <div className="mt-0.5 text-xs text-stone-500">
                            {batch.source_filename ? `${batch.source_filename} · ` : ""}
                            {batch.date_from && batch.date_to
                              ? `${batch.date_from} — ${batch.date_to} · `
                              : ""}
                            {batch.lines_count} {t("sales.linesLabel")}
                            {batch.receipt_count > 0
                              ? ` · ${batch.receipt_count} ${t("sales.receiptsCount").toLowerCase()}`
                              : ""}
                            {batch.note ? ` · ${batch.note}` : ""}
                          </div>
                        </div>
                      </button>

                      <div className="flex flex-wrap items-center gap-5">
                        <div className="text-right text-xs">
                          <div className="text-stone-500">{t("sales.totalRevenue")}</div>
                          <div className="text-sm font-bold text-stone-900">
                            {formatMoney(batch.total_revenue, settings, lang)}
                          </div>
                        </div>
                        <div className="text-right text-xs">
                          <div className="text-stone-500">{t("sales.estCogs")}</div>
                          <div className="text-sm font-semibold text-stone-700">
                            {formatMoney(batch.total_cogs, settings, lang)}
                          </div>
                        </div>
                        <div className="text-right text-xs">
                          <div className="text-stone-500">{t("sales.estProfit")}</div>
                          <div
                            className={`text-sm font-bold ${
                              batch.gross_profit < 0
                                ? "text-red-700"
                                : "text-emerald-700"
                            }`}
                          >
                            {formatMoney(batch.gross_profit, settings, lang)}
                          </div>
                        </div>
                        {!batch.is_reversed && (
                          <button
                            type="button"
                            onClick={() => setReverseBatchTarget(batch)}
                            disabled={reverseSale.isPending}
                            className="inline-flex items-center gap-1 rounded-md border border-stone-300 bg-white px-2.5 py-1.5 text-xs font-semibold text-stone-700 hover:bg-stone-100"
                          >
                            <RotateCcw className="h-3.5 w-3.5" />
                            {t("rcv.reverseBtn")}
                          </button>
                        )}
                      </div>
                    </div>

                    {expanded && (
                      <div className="border-t border-stone-100 bg-stone-50/50 px-5 py-3">
                        <div className="overflow-x-auto">
                          <table className="w-full border-collapse text-xs">
                            <thead>
                              <tr className="border-b border-stone-200 text-left text-stone-500">
                                <th className="py-1.5 pr-3">{t("sales.colPosName")}</th>
                                <th className="py-1.5 pr-3">{t("sales.colMappedTo")}</th>
                                <th className="py-1.5 pr-3 text-right">{t("sales.colQty")}</th>
                                <th className="py-1.5 pr-3 text-right">{t("sales.colPrice")}</th>
                                <th className="py-1.5 pr-3 text-right">{t("sales.colTotal")}</th>
                                <th className="py-1.5 text-right">{t("sales.colCogs")}</th>
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-stone-100">
                              {batch.lines.map((line) => (
                                <tr key={line.id}>
                                  <td className="py-1.5 pr-3 font-medium text-stone-800">
                                    {line.pos_name}
                                  </td>
                                  <td className="py-1.5 pr-3 text-stone-600">
                                    {line.target_name || (
                                      <span className="text-amber-700">—</span>
                                    )}
                                  </td>
                                  <td className="py-1.5 pr-3 text-right">
                                    {formatNumber(line.quantity, lang)}
                                  </td>
                                  <td className="py-1.5 pr-3 text-right">
                                    {formatMoney(line.unit_price, settings, lang)}
                                  </td>
                                  <td className="py-1.5 pr-3 text-right font-medium">
                                    {formatMoney(line.line_total, settings, lang)}
                                  </td>
                                  <td className="py-1.5 text-right text-stone-500">
                                    {formatMoney(line.total_cogs, settings, lang)}
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
          {pagedSales && (
            <PaginationBar
              page={pagedSales.page}
              pageSize={pagedSales.page_size}
              total={pagedSales.total}
              totalPages={pagedSales.total_pages}
              isFetching={histFetching}
              onPageChange={setHistPage}
              onPageSizeChange={(sz) => {
                setHistPageSize(sz);
                setHistPage(1);
              }}
            />
          )}
        </div>
      )}

      {/* TAB 3: SAVED POS MAPPINGS */}
      {activeTab === "mappings" && (
        <div className="overflow-hidden rounded-xl border border-stone-200 bg-white shadow-xs">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-stone-200 px-5 py-3.5">
            <p className="text-xs text-stone-500">{t("sales.mappingsHint")}</p>
            <div className="relative w-56">
              <Search className="pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-stone-400" />
              <input
                type="search"
                value={mapSearch}
                onChange={(e) => {
                  setMapSearch(e.target.value);
                  setMapPage(1);
                }}
                placeholder={t("wh.searchPlaceholder")}
                className="h-8 w-full rounded-lg border border-stone-300 bg-white pr-2.5 pl-8 text-xs focus:border-espresso-700 focus:outline-none"
              />
            </div>
          </div>
          {mappings.length === 0 ? (
            <div className="p-10 text-center text-sm text-stone-500">
              {t("sales.mappingsEmpty")}
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-sm">
                <thead>
                  <tr className="border-b border-stone-200 bg-stone-50/80 text-xs">
                    <SortableTh
                      label={t("sales.colPosName")}
                      field="pos_name"
                      sortBy={mapSortBy}
                      sortDir={mapSortDir}
                      onSort={handleMapSort}
                    />
                    <SortableTh
                      label={t("sales.colMappedTo")}
                      field="target_name"
                      sortBy={mapSortBy}
                      sortDir={mapSortDir}
                      onSort={handleMapSort}
                    />
                    <th className="px-4 py-3 text-right"></th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-stone-100">
                  {mappings.map((m) => (
                    <tr key={m.id} className="hover:bg-espresso-50/40">
                      <td className="px-4 py-2.5 font-medium text-stone-900">
                        {m.pos_name}
                      </td>
                      <td className="px-4 py-2.5">
                        <span
                          className={`mr-2 inline-flex rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                            m.target_type === "recipe"
                              ? "bg-espresso-100 text-espresso-800"
                              : "bg-amber-50 text-amber-800"
                          }`}
                        >
                          {m.target_type === "recipe"
                            ? t("nav.recipes")
                            : t("nav.warehouse")}
                        </span>
                        <span className="text-stone-800">{m.target_name}</span>
                      </td>
                      <td className="px-4 py-2.5 text-right">
                        <button
                          type="button"
                          onClick={() => setDeleteMappingTarget(m)}
                          disabled={deleteMapping.isPending}
                          className="rounded-md border border-stone-300 bg-white px-2.5 py-1 text-xs font-semibold text-stone-600 hover:bg-red-50 hover:text-red-700 disabled:opacity-50"
                        >
                          {t("wh.deleteBtn")}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {pagedMappings && (
            <PaginationBar
              page={pagedMappings.page}
              pageSize={pagedMappings.page_size}
              total={pagedMappings.total}
              totalPages={pagedMappings.total_pages}
              isFetching={mapFetching}
              onPageChange={setMapPage}
              onPageSizeChange={(sz) => {
                setMapPageSize(sz);
                setMapPage(1);
              }}
            />
          )}
        </div>
      )}

      {/* On-the-fly Recipe & Item modals */}
      <RecipeModal
        open={Boolean(quickRecipeCtx)}
        recipe={null}
        initialValues={
          quickRecipeCtx
            ? {
                name: quickRecipeCtx.posName,
                sale_price: quickRecipeCtx.salePrice,
              }
            : undefined
        }
        onSaved={handleQuickRecipeSaved}
        onClose={() => setQuickRecipeCtx(null)}
      />

      <ItemModal
        open={Boolean(quickItemCtx)}
        item={null}
        initialValues={
          quickItemCtx
            ? {
                name: quickItemCtx.posName,
                item_type: "resale",
                unit: "pcs",
                sale_price: quickItemCtx.salePrice,
              }
            : undefined
        }
        onSaved={handleQuickItemSaved}
        onClose={() => setQuickItemCtx(null)}
      />

      <ConfirmModal
        open={confirmRefilterOpen}
        title={t("confirm.refilterExcel.title")}
        subject={
          uploadedFile
            ? `${uploadedFile.name}${dateFrom || dateTo ? ` (${dateFrom || "…"} — ${dateTo || "…"})` : ""}`
            : undefined
        }
        details={[
          t("confirm.refilterExcel.d1"),
          t("confirm.refilterExcel.d2"),
        ]}
        confirmLabel={t("confirm.refilterExcel.confirmBtn")}
        variant="warning"
        isPending={previewExcel.isPending}
        onConfirm={executeRefilterByDate}
        onClose={() => setConfirmRefilterOpen(false)}
      />

      <ConfirmModal
        open={confirmDupPostOpen && Boolean(previewMeta)}
        title={t("confirm.duplicatePost.title")}
        subject={
          previewMeta
            ? `${previewMeta.filename} · ${previewMeta.duplicate_receipt_count} / ${previewMeta.receipt_count} ${t("sales.receiptsCount").toLowerCase()}`
            : undefined
        }
        details={[
          t("confirm.duplicatePost.d1"),
          t("confirm.duplicatePost.d2"),
        ]}
        confirmLabel={t("confirm.duplicatePost.confirmBtn")}
        variant="warning"
        isPending={createSale.isPending}
        onConfirm={() => {
          void submitSales(true);
        }}
        onClose={() => setConfirmDupPostOpen(false)}
      />

      <ConfirmModal
        open={Boolean(reverseBatchTarget)}
        title={t("confirm.reverseSale.title")}
        subject={
          reverseBatchTarget
            ? `#${reverseBatchTarget.id} · ${formatDateTime(reverseBatchTarget.occurred_at, lang)} · ${formatMoney(reverseBatchTarget.total_revenue, settings, lang)}`
            : undefined
        }
        details={[
          t("confirm.reverseSale.d1"),
          t("confirm.reverseSale.d2"),
          t("confirm.reverseSale.d3"),
          t("confirm.reverseSale.d4"),
          t("confirm.reverseSale.d5"),
        ]}
        warningNote={t("confirm.oneWayReverseNote")}
        confirmLabel={t("rcv.reverseBtn")}
        variant="warning"
        icon="reverse"
        isPending={reverseSale.isPending}
        onConfirm={handleConfirmReverseBatch}
        onClose={() => setReverseBatchTarget(null)}
      />

      <ConfirmModal
        open={Boolean(deleteMappingTarget)}
        title={t("confirm.deleteMapping.title")}
        subject={
          deleteMappingTarget
            ? `${deleteMappingTarget.pos_name} → ${deleteMappingTarget.target_name}`
            : undefined
        }
        details={[
          t("confirm.deleteMapping.d1"),
          t("confirm.deleteMapping.d2"),
        ]}
        warningNote={t("confirm.permanentNote")}
        confirmLabel={t("wh.deleteBtn")}
        variant="danger"
        isPending={deleteMapping.isPending}
        onConfirm={handleConfirmDeleteMapping}
        onClose={() => setDeleteMappingTarget(null)}
      />
    </div>
  );
}
