import { Fragment, useMemo, useRef, useState, type FormEvent } from "react";
import {
  ArrowDown,
  ArrowUp,
  Boxes,
  Check,
  Search,
  RotateCcw,
  ChevronDown,
  ChevronRight,
  ClipboardCheck,
  Minus,
  Plus,
  Trash2,
  X,
} from "lucide-react";
import {
  useAppSettings,
  useCreateStocktake,
  useDeletePackage,
  useItems,
  usePeriodInventoryReport,
  useReverseStocktake,
  useStocktakesPaged,
} from "../lib/queries";
import {
  currentLocalDateTimeInput,
  formatDateTime,
  formatMoney,
  formatNumber,
  localDateTimeInputToIso,
} from "../lib/format";
import { localizeErrorMessage } from "../lib/errors";
import { useT } from "../lib/i18n";
import { useUiStore } from "../store/uiStore";
import { ConfirmModal } from "../components/ConfirmModal";
import { DecimalInput } from "../components/DecimalInput";
import { PaginationBar, SortableTh } from "../components/TableControls";
import { toggleSort } from "../lib/table";
import type { Item, ItemType, SortDir, Stocktake, StocktakeLineInput } from "../types/api";

type StocktakeTab = "new" | "history" | "report";

interface ItemCountDraft {
  loose: string;
  packs: Record<number, string>;
}

function decomposeQtyToDraft(item: Item, targetQty: number): ItemCountDraft {
  const safeTarget = Math.max(0, Number(targetQty.toFixed(4)));
  if (item.packages.length === 0 || safeTarget <= 0) {
    // Always produce an explicit "0" loose count for 0/negative target so the item counts as entered
    return { loose: String(safeTarget), packs: {} };
  }
  const sortedPkgs = [...item.packages].sort(
    (a, b) => b.quantity_in_base - a.quantity_in_base,
  );
  let remaining = safeTarget;
  const packs: Record<number, string> = {};
  for (const pkg of sortedPkgs) {
    if (pkg.quantity_in_base <= 0) continue;
    const whole = Math.floor((remaining + 1e-9) / pkg.quantity_in_base);
    if (whole > 0) {
      packs[pkg.id] = String(whole);
      remaining = Number((remaining - whole * pkg.quantity_in_base).toFixed(4));
      if (remaining < 1e-6) remaining = 0;
    }
  }
  return {
    packs,
    loose: remaining > 0 ? String(remaining) : "",
  };
}

function evaluateDraft(item: Item, draft: ItemCountDraft | undefined) {
  if (!draft) {
    return {
      hasAnyInput: false,
      isInvalid: false,
      isLooseInvalid: false,
      actual: null as number | null,
      usedPacks: false,
      packCounts: [] as { package_id: number; quantity: number }[],
      looseVal: null as number | null,
    };
  }

  let hasAnyInput = false;
  let isInvalid = false;
  let isLooseInvalid = false;
  let total = 0;
  let usedPacks = false;
  const packCounts: { package_id: number; quantity: number }[] = [];

  for (const pkg of item.packages) {
    const raw = (draft.packs[pkg.id] ?? "").trim();
    if (raw === "") continue;
    hasAnyInput = true;
    usedPacks = true;
    const n = Number(raw);
    if (!Number.isFinite(n) || n < 0) {
      isInvalid = true;
      continue;
    }
    total += n * pkg.quantity_in_base;
    packCounts.push({ package_id: pkg.id, quantity: n });
  }

  const rawLoose = draft.loose.trim();
  let looseVal: number | null = null;
  if (rawLoose !== "") {
    hasAnyInput = true;
    const n = Number(rawLoose);
    if (!Number.isFinite(n) || n < 0) {
      isInvalid = true;
      isLooseInvalid = true;
    } else {
      looseVal = n;
      total += n;
    }
  }

  return {
    hasAnyInput,
    isInvalid,
    isLooseInvalid,
    actual: hasAnyInput && !isInvalid ? Number(total.toFixed(4)) : null,
    usedPacks,
    packCounts,
    looseVal,
  };
}

function monthBounds(ym: string): { from: string; to: string } {
  const [yStr, mStr] = ym.split("-");
  const y = Number(yStr);
  const m = Number(mStr);
  const lastDay = new Date(y, m, 0).getDate();
  return {
    from: `${yStr}-${mStr}-01`,
    to: `${yStr}-${mStr}-${String(lastDay).padStart(2, "0")}`,
  };
}

function currentMonthStr(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

export function StocktakePage() {
  const { t, unitLabel, lang } = useT();
  const { data: settings } = useAppSettings();
  const { data: items = [] } = useItems();

  // Server-side pagination & sorting for Stocktake History
  const [histPage, setHistPage] = useState(1);
  const [histPageSize, setHistPageSize] = useState(20);
  const [histSortBy, setHistSortBy] = useState("counted_at");
  const [histSortDir, setHistSortDir] = useState<SortDir>("desc");

  const { data: pagedStocktakes, isFetching: histFetching } = useStocktakesPaged({
    page: histPage,
    page_size: histPageSize,
    sort_by: histSortBy,
    sort_dir: histSortDir,
  });
  const stocktakes = pagedStocktakes?.items ?? [];

  // Client-side sorting & pagination for New Stocktake count sheet
  const [sheetPage, setSheetPage] = useState(1);
  const [sheetPageSize, setSheetPageSize] = useState(50);
  const [sheetSortBy, setSheetSortBy] = useState("name");
  const [sheetSortDir, setSheetSortDir] = useState<SortDir>("asc");

  const createStocktake = useCreateStocktake();
  const reverseStocktake = useReverseStocktake();
  const deletePackage = useDeletePackage();
  const pushToast = useUiStore((s) => s.pushToast);

  const [activeTab, setActiveTab] = useState<StocktakeTab>("new");

  // New stocktake draft state
  const [countedAt, setCountedAt] = useState(currentLocalDateTimeInput);
  const [dateTouched, setDateTouched] = useState(false);
  const submittingRef = useRef(false);
  const [note, setNote] = useState("");
  const [search, setSearch] = useState("");
  const [typeFilter, setTypeFilter] = useState<ItemType | "">("");
  const [drafts, setDrafts] = useState<Record<number, ItemCountDraft>>({});
  const [openItemIds, setOpenItemIds] = useState<Record<number, boolean>>({});
  const [pkgFilters, setPkgFilters] = useState<Record<number, string>>({});
  const [unlockedZeroPkgIds, setUnlockedZeroPkgIds] = useState<Record<number, boolean>>({});

  // History expand
  const [expandedId, setExpandedId] = useState<number | null>(null);

  // Period report dates
  const initBounds = useMemo(() => monthBounds(currentMonthStr()), []);
  const [reportFrom, setReportFrom] = useState(initBounds.from);
  const [reportTo, setReportTo] = useState(initBounds.to);
  const { data: periodReport, error: reportError } = usePeriodInventoryReport(
    reportFrom,
    reportTo,
  );

  const stockItems = useMemo(() => {
    const locale = lang === "uk" ? "uk" : "en";
    return items
      .filter((i) => i.is_active && i.track_stock)
      .sort((a, b) => a.name.localeCompare(b.name, locale, { sensitivity: "base" }));
  }, [items, lang]);

  const filteredItems = useMemo(() => {
    const q = search.trim().toLowerCase();
    const locale = lang === "uk" ? "uk" : "en";
    const mult = sheetSortDir === "asc" ? 1 : -1;
    return stockItems
      .filter((i) => {
        if (typeFilter && i.item_type !== typeFilter) return false;
        if (q && !i.name.toLowerCase().includes(q)) return false;
        return true;
      })
      .sort((a, b) => {
        if (sheetSortBy === "current_stock") {
          return (a.current_stock - b.current_stock) * mult;
        }
        if (sheetSortBy === "diff_qty" || sheetSortBy === "diff_value") {
          const evA = evaluateDraft(a, drafts[a.id]);
          const evB = evaluateDraft(b, drafts[b.id]);
          // Always keep uncounted items below counted items regardless of sort direction
          if (evA.actual === null && evB.actual === null) {
            return a.name.localeCompare(b.name, locale, { sensitivity: "base" });
          }
          if (evA.actual === null) return 1;
          if (evB.actual === null) return -1;
          const dqA = evA.actual - a.current_stock;
          const dqB = evB.actual - b.current_stock;
          const valA = sheetSortBy === "diff_qty" ? dqA : dqA * a.purchase_price;
          const valB = sheetSortBy === "diff_qty" ? dqB : dqB * b.purchase_price;
          return (valA - valB) * mult;
        }
        return a.name.localeCompare(b.name, locale, { sensitivity: "base" }) * mult;
      });
  }, [stockItems, typeFilter, search, lang, sheetSortBy, sheetSortDir, drafts]);

  const sheetTotalPages = Math.max(1, Math.ceil(filteredItems.length / sheetPageSize));
  const safeSheetPage = Math.min(sheetPage, sheetTotalPages);
  const pagedSheetItems = useMemo(() => {
    const start = (safeSheetPage - 1) * sheetPageSize;
    return filteredItems.slice(start, start + sheetPageSize);
  }, [filteredItems, safeSheetPage, sheetPageSize]);

  const toggleItemOpen = (itemId: number) => {
    setOpenItemIds((prev) => ({ ...prev, [itemId]: !prev[itemId] }));
  };

  const expandAllVisible = () => {
    setOpenItemIds((prev) => {
      const next = { ...prev };
      for (const it of pagedSheetItems) next[it.id] = true;
      return next;
    });
  };

  const collapseAllVisible = () => {
    setOpenItemIds({});
  };

  const handleSheetSort = (field: string) => {
    const next = toggleSort(sheetSortBy, sheetSortDir, field, "asc");
    setSheetSortBy(next.sortBy);
    setSheetSortDir(next.sortDir);
    setSheetPage(1);
  };

  const liveSummary = useMemo(() => {
    let counted = 0;
    let shortages = 0;
    let surpluses = 0;
    for (const item of stockItems) {
      const ev = evaluateDraft(item, drafts[item.id]);
      if (ev.actual === null) continue;
      counted++;
      const diffQty = ev.actual - item.current_stock;
      const diffVal = diffQty * item.purchase_price;
      if (diffVal < 0) shortages += Math.abs(diffVal);
      else if (diffVal > 0) surpluses += diffVal;
    }
    return {
      counted,
      shortages,
      surpluses,
      net: surpluses - shortages,
    };
  }, [stockItems, drafts]);

  const setLooseCount = (itemId: number, value: string) => {
    setDrafts((prev) => {
      const cur = prev[itemId] ?? { loose: "", packs: {} };
      return { ...prev, [itemId]: { ...cur, loose: value } };
    });
  };

  const setPackCount = (itemId: number, pkgId: number, value: string) => {
    setDrafts((prev) => {
      const cur = prev[itemId] ?? { loose: "", packs: {} };
      return {
        ...prev,
        [itemId]: {
          ...cur,
          packs: { ...cur.packs, [pkgId]: value },
        },
      };
    });
  };

  const stepPackCount = (itemId: number, pkgId: number, delta: number) => {
    setDrafts((prev) => {
      const baseDraft = prev[itemId] ?? { loose: "", packs: {} };
      const rawVal = (baseDraft.packs[pkgId] ?? "").trim();
      const existingVal = rawVal === "" ? 0 : Number(rawVal);
      const safeCur = Number.isFinite(existingVal) ? existingVal : 0;
      const nextVal = Math.max(0, Number((safeCur + delta).toFixed(4)));
      return {
        ...prev,
        [itemId]: {
          ...baseDraft,
          packs: {
            ...baseDraft.packs,
            [pkgId]: String(nextVal),
          },
        },
      };
    });
  };

  const clearItemDraft = (itemId: number) => {
    setDrafts((prev) => {
      const next = { ...prev };
      delete next[itemId];
      return next;
    });
  };

  const handleFillExpected = () => {
    setDrafts((prev) => {
      const next = { ...prev };
      for (const item of filteredItems) {
        // Never auto-clamp negative stock to 0 (avoids silently fabricating surplus adjustments)
        if (item.current_stock < 0) continue;
        next[item.id] = decomposeQtyToDraft(item, item.current_stock);
      }
      return next;
    });
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (submittingRef.current) return;
    const lines: StocktakeLineInput[] = [];
    for (const item of stockItems) {
      const ev = evaluateDraft(item, drafts[item.id]);
      if (!ev.hasAnyInput) continue;
      if (ev.isInvalid || ev.actual === null) {
        pushToast(t("val.nonNegativeCount"), "error");
        return;
      }
      if (ev.usedPacks) {
        lines.push({
          item_id: item.id,
          package_counts: ev.packCounts,
          loose_qty: ev.looseVal ?? 0,
        });
      } else {
        lines.push({ item_id: item.id, actual_qty: ev.actual });
      }
    }

    if (lines.length === 0) return;

    submittingRef.current = true;
    try {
      const isoCountedAt = dateTouched
        ? localDateTimeInputToIso(countedAt)
        : null;
      await createStocktake.mutateAsync({
        counted_at: isoCountedAt,
        note: note.trim(),
        lines,
      });
      setDrafts({});
      setOpenItemIds({});
      setUnlockedZeroPkgIds({});
      setPkgFilters({});
      setNote("");
      setCountedAt(currentLocalDateTimeInput());
      setDateTouched(false);
      pushToast(t("toast.stocktakeDone"), "success");
      setActiveTab("history");
    } catch (err) {
      pushToast(
        localizeErrorMessage(err instanceof Error ? err.message : String(err), lang),
        "error",
      );
    } finally {
      submittingRef.current = false;
    }
  };

  const [deletePkgTarget, setDeletePkgTarget] = useState<{
    itemId: number;
    itemName: string;
    itemUnit: string;
    pkgId: number;
    pkgName: string;
    qtyInBase: number;
  } | null>(null);
  const [reverseTarget, setReverseTarget] = useState<Stocktake | null>(null);

  const handleConfirmDeleteZeroPackage = async () => {
    if (!deletePkgTarget) return;
    const { itemId, pkgId } = deletePkgTarget;
    try {
      await deletePackage.mutateAsync(pkgId);
      setDrafts((prev) => {
        const cur = prev[itemId];
        if (!cur || !(pkgId in cur.packs)) return prev;
        const nextPacks = { ...cur.packs };
        delete nextPacks[pkgId];
        return { ...prev, [itemId]: { ...cur, packs: nextPacks } };
      });
      setDeletePkgTarget(null);
      pushToast(t("toast.deleted"), "success");
    } catch (err) {
      setDeletePkgTarget(null);
      pushToast(
        localizeErrorMessage(err instanceof Error ? err.message : String(err), lang),
        "error",
      );
    }
  };

  const handleConfirmReverse = async () => {
    if (!reverseTarget) return;
    try {
      await reverseStocktake.mutateAsync(reverseTarget.id);
      setReverseTarget(null);
      pushToast(t("toast.reversed"), "success");
    } catch (err) {
      setReverseTarget(null);
      pushToast(
        localizeErrorMessage(err instanceof Error ? err.message : String(err), lang),
        "error",
      );
    }
  };

  return (
    <div className="space-y-4">
      {/* Tabs */}
      <div className="inline-flex rounded-lg border border-stone-200 bg-white p-1">
        {(
          [
            ["new", t("st.tabNew")],
            ["history", `${t("st.tabHistory")} (${pagedStocktakes?.total ?? 0})`],
            ["report", t("st.tabReport")],
          ] as [StocktakeTab, string][]
        ).map(([key, label]) => (
          <button
            key={key}
            type="button"
            onClick={() => setActiveTab(key)}
            className={`rounded-md px-3.5 py-1.5 text-xs font-semibold transition ${
              activeTab === key
                ? "bg-espresso-700 text-white"
                : "text-stone-600 hover:text-stone-900"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {/* TAB 1: NEW STOCKTAKE */}
      {activeTab === "new" && (
        <form
          noValidate
          onSubmit={handleSubmit}
          className="overflow-hidden rounded-xl border border-stone-200 bg-white shadow-xs"
        >
          <div className="border-b border-stone-200 px-5 py-4">
            <h2 className="flex items-center gap-2 text-sm font-semibold text-stone-900">
              <ClipboardCheck className="h-4 w-4 text-espresso-700" />
              {t("st.title")}
            </h2>
            <p className="mt-0.5 text-xs text-stone-500">{t("st.hint")}</p>

            <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label className="mb-1 block text-xs font-semibold text-stone-600">
                  {t("st.date")}
                </label>
                <input
                  type="datetime-local"
                  value={countedAt}
                  onChange={(e) => {
                    setCountedAt(e.target.value);
                    setDateTouched(true);
                  }}
                  className="h-9 w-full rounded-lg border border-stone-300 bg-white px-3 text-sm"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold text-stone-600">
                  {t("st.note")}
                </label>
                <input
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                  placeholder={t("st.notePlaceholder")}
                  className="h-9 w-full rounded-lg border border-stone-300 bg-white px-3 text-sm"
                />
              </div>
            </div>

            <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <div className="relative">
                  <Search className="pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-stone-400" />
                  <input
                    type="search"
                    value={search}
                    onChange={(e) => {
                      setSearch(e.target.value);
                      setSheetPage(1);
                    }}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") e.preventDefault();
                    }}
                    placeholder={t("wh.searchPlaceholder")}
                    className="h-8 w-52 rounded-lg border border-stone-300 bg-white pr-2.5 pl-8 text-xs"
                  />
                </div>

                <div className="inline-flex rounded-lg border border-stone-200 bg-stone-50 p-0.5 text-xs">
                  {(["", "ingredient", "consumable", "resale"] as (ItemType | "")[]).map(
                    (tp) => (
                      <button
                        key={tp || "all"}
                        type="button"
                        onClick={() => {
                          setTypeFilter(tp);
                          setSheetPage(1);
                        }}
                        className={`rounded-md px-2.5 py-1 font-medium ${
                          typeFilter === tp
                            ? "bg-white text-stone-900 shadow-xs"
                            : "text-stone-500"
                        }`}
                      >
                        {t(tp ? `type.${tp}` : "type.all")}
                      </button>
                    ),
                  )}
                </div>
              </div>

              <div className="flex flex-wrap gap-2">
                {pagedSheetItems.some((it) => openItemIds[it.id]) ? (
                  <button
                    type="button"
                    onClick={collapseAllVisible}
                    className="rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 text-xs font-semibold text-stone-600 hover:bg-stone-100"
                  >
                    {t("st.collapseAll")}
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={expandAllVisible}
                    className="rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 text-xs font-semibold text-stone-600 hover:bg-stone-100"
                  >
                    {t("st.expandAll")}
                  </button>
                )}
                <button
                  type="button"
                  onClick={handleFillExpected}
                  className="rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 text-xs font-semibold text-stone-700 hover:bg-stone-100"
                >
                  {t("st.fillExpected")}
                </button>
                <button
                  type="button"
                  onClick={() => setDrafts({})}
                  className="rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 text-xs font-semibold text-stone-600 hover:bg-stone-100"
                >
                  {t("st.clearCounts")}
                </button>
              </div>
            </div>
          </div>

          {filteredItems.length === 0 ? (
            <div className="p-10 text-center text-sm text-stone-500">
              {t("wh.emptyTitle")}
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-sm">
                <thead>
                  <tr className="border-b border-stone-200 bg-stone-50/80 text-xs">
                    <SortableTh
                      label={t("wh.colName")}
                      field="name"
                      sortBy={sheetSortBy}
                      sortDir={sheetSortDir}
                      onSort={handleSheetSort}
                      className="py-2.5"
                    />
                    <SortableTh
                      label={t("st.colExpected")}
                      field="current_stock"
                      sortBy={sheetSortBy}
                      sortDir={sheetSortDir}
                      onSort={handleSheetSort}
                      align="right"
                      className="py-2.5"
                    />
                    <th className="min-w-[160px] px-4 py-2.5 text-right text-xs font-semibold text-stone-500">
                      {t("st.colActual")}
                    </th>
                    <SortableTh
                      label={t("st.colDiffQty")}
                      field="diff_qty"
                      sortBy={sheetSortBy}
                      sortDir={sheetSortDir}
                      onSort={handleSheetSort}
                      align="right"
                      className="py-2.5"
                    />
                    <SortableTh
                      label={t("st.colDiffVal")}
                      field="diff_value"
                      sortBy={sheetSortBy}
                      sortDir={sheetSortDir}
                      onSort={handleSheetSort}
                      align="right"
                      className="py-2.5"
                    />
                  </tr>
                </thead>
                <tbody className="divide-y divide-stone-200/80">
                  {pagedSheetItems.map((item) => {
                    const u = unitLabel(item.unit);
                    const draft = drafts[item.id];
                    const ev = evaluateDraft(item, draft);
                    const actual = ev.actual;
                    const diffQty =
                      actual !== null ? actual - item.current_stock : null;
                    const diffVal =
                      diffQty !== null ? diffQty * item.purchase_price : null;
                    const hasPackages = item.packages.length > 0;
                    const isOpen = Boolean(openItemIds[item.id]);
                    const expectedDecomp = hasPackages
                      ? decomposeQtyToDraft(item, item.current_stock)
                      : null;

                    const expectedParts =
                      expectedDecomp && item.current_stock > 0
                        ? [
                            ...item.packages
                              .filter((p) => Number(expectedDecomp.packs[p.id] || 0) > 0)
                              .map((p) => `${expectedDecomp.packs[p.id]} × ${p.name}`),
                            ...(expectedDecomp.loose
                              ? [`${formatNumber(Number(expectedDecomp.loose), lang)} ${u}`]
                              : []),
                          ]
                        : [];

                    const countedParts = ev.hasAnyInput
                      ? [
                          ...item.packages
                            .filter((p) => Number(draft?.packs[p.id] || 0) > 0)
                            .map((p) => `${formatNumber(Number(draft?.packs[p.id]), lang)} × ${p.name}`),
                          ...(ev.looseVal != null && ev.looseVal > 0
                            ? [`${formatNumber(ev.looseVal, lang)} ${u}`]
                            : []),
                        ]
                      : [];

                    return (
                      <Fragment key={item.id}>
                        {/* Collapsed summary row — click anywhere to expand/collapse */}
                        <tr
                          onClick={() => toggleItemOpen(item.id)}
                          className={`cursor-pointer transition ${
                            isOpen
                              ? "bg-espresso-50/70"
                              : ev.isInvalid
                                ? "bg-red-50/40 hover:bg-red-50/70"
                                : ev.hasAnyInput
                                  ? "bg-emerald-50/25 hover:bg-espresso-50/50"
                                  : "hover:bg-stone-50"
                          }`}
                        >
                          <td className="px-4 py-3">
                            <div className="flex items-start gap-2.5">
                              <span
                                className={`mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded border transition ${
                                  isOpen
                                    ? "border-espresso-700 bg-espresso-700 text-white"
                                    : "border-stone-300 bg-white text-stone-500"
                                }`}
                              >
                                {isOpen ? (
                                  <ChevronDown className="h-3.5 w-3.5" />
                                ) : (
                                  <ChevronRight className="h-3.5 w-3.5" />
                                )}
                              </span>
                              <div className="min-w-0">
                                <div className="flex flex-wrap items-center gap-2">
                                  <span className="font-semibold text-stone-900">
                                    {item.name}
                                  </span>
                                  {hasPackages && (
                                    <span className="inline-flex items-center gap-1 rounded-full bg-espresso-50 px-2 py-0.5 text-[11px] font-medium text-espresso-800">
                                      <Boxes className="h-3 w-3" />
                                      {item.packages.length}
                                    </span>
                                  )}
                                  {ev.hasAnyInput && !ev.isInvalid && (
                                    <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-700">
                                      <Check className="h-3 w-3" />
                                      {t("st.countedBadge")}
                                    </span>
                                  )}
                                </div>
                                <div className="mt-0.5 text-[11px] text-stone-500">
                                  {t(`type.${item.item_type}`)} ·{" "}
                                  {formatMoney(item.purchase_price, settings, lang, {
                                    unitCost: true,
                                  })}{" "}
                                  / {u}
                                </div>
                              </div>
                            </div>
                          </td>

                          <td className="px-4 py-3 text-right whitespace-nowrap">
                            <div className="font-semibold text-stone-800">
                              {formatNumber(item.current_stock, lang)} {u}
                            </div>
                            {expectedParts.length > 0 && (
                              <div className="mt-0.5 text-[11px] text-stone-500">
                                {expectedParts.join(" + ")}
                              </div>
                            )}
                          </td>

                          <td className="px-4 py-3 text-right whitespace-nowrap">
                            {ev.isInvalid ? (
                              <span className="rounded bg-red-50 px-2 py-0.5 text-xs font-semibold text-red-700">
                                {t("val.nonNegativeCount")}
                              </span>
                            ) : actual !== null ? (
                              <div>
                                <div className="font-bold text-espresso-900">
                                  {formatNumber(actual, lang)} {u}
                                </div>
                                {countedParts.length > 0 && (
                                  <div className="mt-0.5 text-[11px] text-espresso-700">
                                    {countedParts.join(" + ")}
                                  </div>
                                )}
                              </div>
                            ) : (
                              <span className="text-xs text-stone-400">
                                {t("st.uncounted")}
                              </span>
                            )}
                          </td>

                          <td
                            className={`px-4 py-3 text-right whitespace-nowrap font-semibold ${
                              diffQty == null || Math.abs(diffQty) < 1e-6
                                ? "text-stone-400"
                                : diffQty < 0
                                  ? "text-red-700"
                                  : "text-emerald-700"
                            }`}
                          >
                            {diffQty == null
                              ? "—"
                              : `${diffQty > 0 ? "+" : ""}${formatNumber(diffQty, lang)} ${u}`}
                          </td>

                          <td
                            className={`px-4 py-3 text-right whitespace-nowrap font-bold ${
                              diffVal == null || Math.abs(diffVal) < 1e-4
                                ? "text-stone-400"
                                : diffVal < 0
                                  ? "text-red-700"
                                  : "text-emerald-700"
                            }`}
                          >
                            {diffVal == null
                              ? "—"
                              : `${diffVal > 0 ? "+" : ""}${formatMoney(diffVal, settings, lang)}`}
                          </td>
                        </tr>

                        {/* Expanded adjustment drawer */}
                        {isOpen && (() => {
                          const pkgQuery = (pkgFilters[item.id] ?? "").trim().toLowerCase();
                          const locale = lang === "uk" ? "uk" : "en";
                          const visiblePackages = [...item.packages]
                            .sort((a, b) =>
                              a.name.localeCompare(b.name, locale, { sensitivity: "base" }),
                            )
                            .filter(
                              (pkg) =>
                                !pkgQuery || pkg.name.toLowerCase().includes(pkgQuery),
                            );

                          return (
                          <tr className="bg-stone-50/90">
                            <td
                              colSpan={5}
                              className="border-l-4 border-espresso-700 px-5 py-4"
                            >
                              <div className="space-y-3.5">
                                {hasPackages && (
                                  <div className="flex flex-wrap items-center justify-between gap-2">
                                    <div className="relative max-w-xs flex-1 min-w-[200px]">
                                      <Search className="pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-stone-400" />
                                      <input
                                        type="search"
                                        value={pkgFilters[item.id] ?? ""}
                                        onChange={(e) =>
                                          setPkgFilters((prev) => ({
                                            ...prev,
                                            [item.id]: e.target.value,
                                          }))
                                        }
                                        onKeyDown={(e) => {
                                          if (e.key === "Enter") e.preventDefault();
                                        }}
                                        placeholder={t("st.searchPackages")}
                                        className="h-8 w-full rounded-lg border border-stone-300 bg-white pr-2.5 pl-8 text-xs focus:border-espresso-700 focus:outline-none"
                                      />
                                    </div>
                                    {pkgQuery && visiblePackages.length === 0 && (
                                      <span className="text-xs text-stone-500">
                                        {t("st.noMatchingPackages")}
                                      </span>
                                    )}
                                  </div>
                                )}

                                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
                                  {visiblePackages.map((pkg) => {
                                    const rawPkg = draft?.packs[pkg.id] ?? "";
                                    const pkgNum = Number(rawPkg);
                                    const pkgInvalid =
                                      rawPkg.trim() !== "" &&
                                      (!Number.isFinite(pkgNum) || pkgNum < 0);
                                    const pkgSubtotal =
                                      rawPkg.trim() !== "" && !pkgInvalid
                                        ? pkgNum * pkg.quantity_in_base
                                        : null;
                                    const cannotHoldFullPack =
                                      item.current_stock + 1e-9 < pkg.quantity_in_base;
                                    const showInput =
                                      !cannotHoldFullPack ||
                                      Boolean(unlockedZeroPkgIds[pkg.id]) ||
                                      rawPkg.trim() !== "";

                                    return (
                                      <div
                                        key={pkg.id}
                                        className={`rounded-xl border p-3 shadow-2xs ${
                                          cannotHoldFullPack && !showInput
                                            ? "border-dashed border-stone-300 bg-stone-50/80"
                                            : "border-stone-200 bg-white"
                                        }`}
                                      >
                                        <div className="flex items-start justify-between gap-2">
                                          <div className="min-w-0">
                                            <div className="truncate text-xs font-semibold text-stone-900">
                                              {pkg.name}
                                            </div>
                                            <div className="text-[11px] text-stone-500">
                                              {formatNumber(pkg.quantity_in_base, lang)} {u} ·{" "}
                                              {formatMoney(
                                                item.purchase_price * pkg.quantity_in_base,
                                                settings,
                                                lang,
                                              )}
                                            </div>
                                          </div>
                                          {pkgSubtotal !== null && pkgSubtotal > 0 && (
                                            <span className="shrink-0 rounded-md bg-espresso-50 px-1.5 py-0.5 text-[11px] font-semibold text-espresso-800">
                                              = {formatNumber(pkgSubtotal, lang)} {u}
                                            </span>
                                          )}
                                        </div>

                                        {!showInput ? (
                                          <div className="mt-3 flex items-center justify-between gap-2">
                                            <span className="text-[11px] text-stone-500">
                                              {t("pkg.zeroInStorage")}
                                            </span>
                                            <div className="flex items-center gap-1.5">
                                              <button
                                                type="button"
                                                onClick={() =>
                                                  setUnlockedZeroPkgIds((prev) => ({
                                                    ...prev,
                                                    [pkg.id]: true,
                                                  }))
                                                }
                                                className="rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 text-xs font-medium text-stone-700 hover:bg-stone-100"
                                              >
                                                {t("pkg.addSurplusCount")}
                                              </button>
                                              <button
                                                type="button"
                                                disabled={deletePackage.isPending}
                                                onClick={() =>
                                                  setDeletePkgTarget({
                                                    itemId: item.id,
                                                    itemName: item.name,
                                                    itemUnit: item.unit,
                                                    pkgId: pkg.id,
                                                    pkgName: pkg.name,
                                                    qtyInBase: pkg.quantity_in_base,
                                                  })
                                                }
                                                className="inline-flex items-center gap-1 rounded-lg border border-red-200 bg-red-50 px-2.5 py-1.5 text-xs font-semibold text-red-700 hover:bg-red-100 disabled:opacity-40"
                                              >
                                                <Trash2 className="h-3.5 w-3.5" />
                                                {t("wh.deleteBtn")}
                                              </button>
                                            </div>
                                          </div>
                                        ) : (
                                          <div className="mt-2.5 flex items-center gap-1.5">
                                            <button
                                              type="button"
                                              onClick={() =>
                                                stepPackCount(item.id, pkg.id, -1)
                                              }
                                              aria-label={`Decrease ${pkg.name}`}
                                              className="grid h-9 w-9 shrink-0 place-items-center rounded-lg border border-stone-300 bg-stone-50 text-stone-700 hover:bg-stone-200"
                                            >
                                              <Minus className="h-4 w-4" />
                                            </button>
                                            <DecimalInput
                                              placeholder="0"
                                              value={rawPkg}
                                              onValueChange={(val) =>
                                                setPackCount(item.id, pkg.id, val)
                                              }
                                              className={`h-9 min-w-0 flex-1 rounded-lg border bg-white px-2.5 text-center text-sm font-semibold focus:outline-none ${
                                                pkgInvalid
                                                  ? "border-red-500 ring-2 ring-red-500/15"
                                                  : "border-stone-300 focus:border-espresso-700 focus:ring-2 focus:ring-espresso-700/15"
                                              }`}
                                            />
                                            <button
                                              type="button"
                                              onClick={() =>
                                                stepPackCount(item.id, pkg.id, 1)
                                              }
                                              aria-label={`Increase ${pkg.name}`}
                                              className="grid h-9 w-9 shrink-0 place-items-center rounded-lg border border-stone-300 bg-stone-50 text-stone-700 hover:bg-stone-200"
                                            >
                                              <Plus className="h-4 w-4" />
                                            </button>
                                          </div>
                                        )}
                                      </div>
                                    );
                                  })}

                                  {/* Base unit / loose remainder card */}
                                  <div className="rounded-xl border border-stone-200 bg-white p-3 shadow-2xs">
                                    <div className="flex items-start justify-between gap-2">
                                      <div>
                                        <div className="text-xs font-semibold text-stone-900">
                                          {hasPackages
                                            ? `${t("pkg.loose")} (${u})`
                                            : `${t("st.baseUnitLabel")} (${u})`}
                                        </div>
                                        <div className="text-[11px] text-stone-500">
                                          {formatMoney(item.purchase_price, settings, lang, {
                                            unitCost: true,
                                          })}{" "}
                                          / {u}
                                        </div>
                                      </div>
                                    </div>
                                    <div className="mt-2.5 flex items-center gap-2">
                                      <DecimalInput
                                        placeholder={
                                          hasPackages
                                            ? "0"
                                            : String(Math.max(0, item.current_stock))
                                        }
                                        value={draft?.loose ?? ""}
                                        onValueChange={(val) =>
                                          setLooseCount(item.id, val)
                                        }
                                        className={`h-9 min-w-0 flex-1 rounded-lg border bg-white px-3 text-right text-sm font-semibold focus:outline-none ${
                                          ev.isLooseInvalid
                                            ? "border-red-500 ring-2 ring-red-500/15"
                                            : "border-stone-300 focus:border-espresso-700 focus:ring-2 focus:ring-espresso-700/15"
                                        }`}
                                      />
                                      <span className="text-xs font-semibold text-stone-500">
                                        {u}
                                      </span>
                                    </div>
                                  </div>
                                </div>

                                {/* Drawer footer: live total + quick actions */}
                                <div className="flex flex-wrap items-center justify-between gap-3 border-t border-stone-200/80 pt-3">
                                  <div className="flex flex-wrap items-center gap-4 text-xs">
                                    <div>
                                      <span className="text-stone-500">
                                        {t("st.colExpected")}:{" "}
                                      </span>
                                      <strong className="text-stone-800">
                                        {formatNumber(item.current_stock, lang)} {u}
                                      </strong>
                                    </div>
                                    <div>
                                      <span className="text-stone-500">
                                        {t("pkg.totalCounted")}:{" "}
                                      </span>
                                      <strong className="text-espresso-900">
                                        {actual !== null
                                          ? `${formatNumber(actual, lang)} ${u}`
                                          : "—"}
                                      </strong>
                                    </div>
                                    {diffQty !== null && diffVal !== null && (
                                      <div
                                        className={`font-semibold ${
                                          Math.abs(diffQty) < 1e-6
                                            ? "text-stone-500"
                                            : diffQty < 0
                                              ? "text-red-700"
                                              : "text-emerald-700"
                                        }`}
                                      >
                                        {diffQty > 0 ? "+" : ""}
                                        {formatNumber(diffQty, lang)} {u} (
                                        {diffVal > 0 ? "+" : ""}
                                        {formatMoney(diffVal, settings, lang)})
                                      </div>
                                    )}
                                  </div>

                                  <div className="flex flex-wrap items-center gap-2">
                                    <button
                                      type="button"
                                      disabled={item.current_stock < 0}
                                      onClick={() => {
                                        if (item.current_stock < 0) return;
                                        setDrafts((prev) => ({
                                          ...prev,
                                          [item.id]: decomposeQtyToDraft(
                                            item,
                                            item.current_stock,
                                          ),
                                        }));
                                      }}
                                      className="rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 text-xs font-semibold text-stone-700 hover:bg-stone-100 disabled:cursor-not-allowed disabled:opacity-40"
                                    >
                                      = {t("st.matchExpected")}
                                    </button>
                                    {ev.hasAnyInput && (
                                      <button
                                        type="button"
                                        onClick={() => clearItemDraft(item.id)}
                                        className="inline-flex items-center gap-1 rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 text-xs font-semibold text-stone-600 hover:bg-red-50 hover:text-red-700"
                                      >
                                        <X className="h-3.5 w-3.5" />
                                        {t("st.clearCounts")}
                                      </button>
                                    )}
                                    <button
                                      type="button"
                                      onClick={() => toggleItemOpen(item.id)}
                                      className="rounded-lg bg-espresso-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-espresso-800"
                                    >
                                      {t("st.doneBtn")}
                                    </button>
                                  </div>
                                </div>
                              </div>
                            </td>
                          </tr>
                          );
                        })()}
                      </Fragment>
                    );
                  })}
                </tbody>
              </table>
              <PaginationBar
                page={safeSheetPage}
                pageSize={sheetPageSize}
                total={filteredItems.length}
                totalPages={sheetTotalPages}
                pageSizes={[25, 50, 100]}
                onPageChange={setSheetPage}
                onPageSizeChange={(sz) => {
                  setSheetPageSize(sz);
                  setSheetPage(1);
                }}
              />
            </div>
          )}

          {/* Footer summary & submit */}
          <div className="flex flex-wrap items-center justify-between gap-4 border-t border-stone-200 bg-stone-50/70 px-5 py-4">
            <div className="flex flex-wrap gap-5 text-sm">
              <div>
                <span className="text-stone-500">{t("st.countedCount")}: </span>
                <strong>{liveSummary.counted}</strong>
              </div>
              <div>
                <span className="text-stone-500">{t("st.shortages")}: </span>
                <strong className="text-red-700">
                  {liveSummary.shortages > 0 ? "-" : ""}
                  {formatMoney(liveSummary.shortages, settings, lang)}
                </strong>
              </div>
              <div>
                <span className="text-stone-500">{t("st.surpluses")}: </span>
                <strong className="text-emerald-700">
                  {liveSummary.surpluses > 0 ? "+" : ""}
                  {formatMoney(liveSummary.surpluses, settings, lang)}
                </strong>
              </div>
              <div>
                <span className="text-stone-500">{t("st.netDiff")}: </span>
                <strong
                  className={
                    liveSummary.net < 0 ? "text-red-700" : "text-emerald-700"
                  }
                >
                  {liveSummary.net > 0 ? "+" : ""}
                  {formatMoney(liveSummary.net, settings, lang)}
                </strong>
              </div>
            </div>

            <button
              type="submit"
              disabled={liveSummary.counted === 0 || createStocktake.isPending}
              className="rounded-lg bg-espresso-700 px-5 py-2.5 text-xs font-semibold text-white hover:bg-espresso-800 disabled:opacity-50"
            >
              {t("st.submit")}
            </button>
          </div>
        </form>
      )}

      {/* TAB 2: STOCKTAKE HISTORY */}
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
              <option value="counted_at">{t("st.date")}</option>
              <option value="shortage_value">{t("st.shortages")}</option>
              <option value="surplus_value">{t("st.surpluses")}</option>
              <option value="net_diff_value">{t("st.netDiff")}</option>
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
          {stocktakes.length === 0 ? (
            <div className="p-10 text-center text-sm text-stone-500">
              {t("st.historyEmpty")}
            </div>
          ) : (
            <div className="divide-y divide-stone-200">
              {stocktakes.map((st) => {
                const expanded = expandedId === st.id;
                return (
                  <div
                    key={st.id}
                    className={st.is_reversed ? "bg-stone-50/70 opacity-60" : ""}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-3.5">
                      <button
                        type="button"
                        onClick={() => setExpandedId(expanded ? null : st.id)}
                        className="flex items-center gap-2.5 text-left"
                      >
                        {expanded ? (
                          <ChevronDown className="h-4 w-4 text-stone-400" />
                        ) : (
                          <ChevronRight className="h-4 w-4 text-stone-400" />
                        )}
                        <div>
                          <div className="flex flex-wrap items-center gap-2 font-semibold text-stone-900">
                            <span>
                              #{st.id} · {formatDateTime(st.counted_at, lang)}
                            </span>
                            {st.is_reversed && (
                              <span className="rounded-full bg-red-50 px-2 py-0.5 text-[11px] font-semibold text-red-700">
                                {t("rcv.reversedBadge")}
                                {st.reversed_at ? ` · ${formatDateTime(st.reversed_at, lang)}` : ""}
                              </span>
                            )}
                          </div>
                          <div className="mt-0.5 text-xs text-stone-500">
                            {st.items_counted} {t("st.itemsLabel")} ·{" "}
                            {st.discrepancies_count} {t("st.diffLabel")}
                            {st.note ? ` · ${st.note}` : ""}
                          </div>
                        </div>
                      </button>

                      <div className="flex flex-wrap items-center gap-5">
                        <div className="text-right text-xs">
                          <div className="text-stone-500">{t("st.shortages")}</div>
                          <div className="text-sm font-bold text-red-700">
                            {st.shortage_value > 0 ? "-" : ""}
                            {formatMoney(st.shortage_value, settings, lang)}
                          </div>
                        </div>
                        <div className="text-right text-xs">
                          <div className="text-stone-500">{t("st.surpluses")}</div>
                          <div className="text-sm font-bold text-emerald-700">
                            {st.surplus_value > 0 ? "+" : ""}
                            {formatMoney(st.surplus_value, settings, lang)}
                          </div>
                        </div>
                        <div className="text-right text-xs">
                          <div className="text-stone-500">{t("st.netDiff")}</div>
                          <div
                            className={`text-sm font-bold ${
                              st.net_diff_value < 0
                                ? "text-red-700"
                                : "text-emerald-700"
                            }`}
                          >
                            {st.net_diff_value > 0 ? "+" : ""}
                            {formatMoney(st.net_diff_value, settings, lang)}
                          </div>
                        </div>
                        {!st.is_reversed && (
                          <button
                            type="button"
                            onClick={() => setReverseTarget(st)}
                            disabled={reverseStocktake.isPending}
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
                                <th className="py-1.5 pr-3">{t("wh.colName")}</th>
                                <th className="py-1.5 pr-3 text-right">{t("st.colExpected")}</th>
                                <th className="py-1.5 pr-3 text-right">{t("st.colActual")}</th>
                                <th className="py-1.5 pr-3 text-right">{t("st.colDiffQty")}</th>
                                <th className="py-1.5 text-right">{t("st.colDiffVal")}</th>
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-stone-100">
                              {st.lines.map((line) => (
                                <tr key={line.id}>
                                  <td className="py-1.5 pr-3 font-medium text-stone-800">
                                    {line.item_name}
                                  </td>
                                  <td className="py-1.5 pr-3 text-right text-stone-600">
                                    {formatNumber(line.expected_qty, lang)}{" "}
                                    {unitLabel(line.item_unit)}
                                  </td>
                                  <td className="py-1.5 pr-3 text-right font-medium text-stone-900">
                                    <div>
                                      {formatNumber(line.actual_qty, lang)}{" "}
                                      {unitLabel(line.item_unit)}
                                    </div>
                                    {(line.package_counts.length > 0 ||
                                      (line.loose_qty != null && line.loose_qty > 0)) && (
                                      <div className="text-[11px] font-normal text-espresso-700">
                                        {[
                                          ...line.package_counts.map(
                                            (pc) =>
                                              `${formatNumber(pc.quantity, lang)} × ${pc.package_name}`,
                                          ),
                                          ...(line.loose_qty != null && line.loose_qty > 0
                                            ? [
                                                `${formatNumber(line.loose_qty, lang)} ${unitLabel(line.item_unit)}`,
                                              ]
                                            : []),
                                        ].join(" + ")}
                                      </div>
                                    )}
                                  </td>
                                  <td
                                    className={`py-1.5 pr-3 text-right font-medium ${
                                      line.diff_qty < 0
                                        ? "text-red-700"
                                        : line.diff_qty > 0
                                          ? "text-emerald-700"
                                          : "text-stone-400"
                                    }`}
                                  >
                                    {line.diff_qty > 0 ? "+" : ""}
                                    {formatNumber(line.diff_qty, lang)}{" "}
                                    {unitLabel(line.item_unit)}
                                  </td>
                                  <td
                                    className={`py-1.5 text-right font-semibold ${
                                      line.diff_value < 0
                                        ? "text-red-700"
                                        : line.diff_value > 0
                                          ? "text-emerald-700"
                                          : "text-stone-400"
                                    }`}
                                  >
                                    {line.diff_value > 0 ? "+" : ""}
                                    {formatMoney(line.diff_value, settings, lang)}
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
          {pagedStocktakes && (
            <PaginationBar
              page={pagedStocktakes.page}
              pageSize={pagedStocktakes.page_size}
              total={pagedStocktakes.total}
              totalPages={pagedStocktakes.total_pages}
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

      {/* TAB 3: PERIOD SUMMARY REPORT */}
      {activeTab === "report" && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-end justify-between gap-3 rounded-xl border border-stone-200 bg-white p-5 shadow-xs">
            <div>
              <h2 className="text-sm font-semibold text-stone-900">
                {t("st.reportTitle")}
              </h2>
            </div>
            <div className="flex flex-wrap items-end gap-3">
              <div>
                <label className="mb-1 block text-[11px] font-semibold text-stone-600">
                  {t("sales.dateFrom")}
                </label>
                <input
                  type="date"
                  value={reportFrom}
                  onChange={(e) => setReportFrom(e.target.value)}
                  className="h-9 rounded-lg border border-stone-300 bg-white px-2.5 text-sm"
                />
              </div>
              <div>
                <label className="mb-1 block text-[11px] font-semibold text-stone-600">
                  {t("sales.dateTo")}
                </label>
                <input
                  type="date"
                  value={reportTo}
                  onChange={(e) => setReportTo(e.target.value)}
                  className="h-9 rounded-lg border border-stone-300 bg-white px-2.5 text-sm"
                />
              </div>
            </div>
          </div>

          {reportError && (
            <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm font-medium text-red-800">
              {localizeErrorMessage(
                reportError instanceof Error ? reportError.message : String(reportError),
                lang,
              )}
            </div>
          )}

          {periodReport && !reportError && (
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
              <div className="rounded-xl border border-stone-200 bg-white p-5 shadow-xs space-y-3">
                <div className="flex items-center justify-between border-b border-stone-100 pb-2.5">
                  <span className="text-sm text-stone-600">
                    {t("st.reportSalesRev")}
                  </span>
                  <strong className="text-lg text-stone-900">
                    {formatMoney(periodReport.sales_revenue, settings, lang)}
                  </strong>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-sm text-stone-600">
                    {t("st.reportDailyRev")}
                  </span>
                  <strong className="text-lg text-emerald-700">
                    {formatMoney(periodReport.daily_revenue_total, settings, lang)}
                  </strong>
                </div>
              </div>

              <div className="rounded-xl border border-stone-200 bg-white p-5 shadow-xs space-y-2.5">
                <div className="flex items-center justify-between text-sm">
                  <span className="text-stone-600">{t("st.reportSalesCogs")}</span>
                  <span className="font-medium text-stone-900">
                    {formatMoney(periodReport.sales_cogs, settings, lang)}
                  </span>
                </div>
                <div className="flex items-center justify-between text-sm">
                  <span className="text-stone-600">{t("st.reportWriteoffs")}</span>
                  <span className="font-medium text-red-700">
                    {formatMoney(periodReport.writeoffs_value, settings, lang)}
                  </span>
                </div>
                <div className="flex items-center justify-between text-sm">
                  <span className="text-stone-600">{t("st.reportShortages")}</span>
                  <span className="font-medium text-red-700">
                    {formatMoney(
                      periodReport.stocktake_shortage_value,
                      settings,
                      lang,
                    )}
                  </span>
                </div>
                <div className="flex items-center justify-between text-sm">
                  <span className="text-stone-600">{t("st.reportSurpluses")}</span>
                  <span className="font-medium text-emerald-700">
                    {periodReport.stocktake_surplus_value > 1e-9 ? "-" : ""}
                    {formatMoney(
                      periodReport.stocktake_surplus_value,
                      settings,
                      lang,
                    )}
                  </span>
                </div>
                {Math.abs(periodReport.manual_adjustments_value) > 1e-9 && (
                  <div className="flex items-center justify-between text-sm">
                    <span className="text-stone-600">{t("st.reportManualAdjust")}</span>
                    <span
                      className={`font-medium ${
                        periodReport.manual_adjustments_value > 0
                          ? "text-red-700"
                          : "text-emerald-700"
                      }`}
                    >
                      {formatMoney(
                        periodReport.manual_adjustments_value,
                        settings,
                        lang,
                      )}
                    </span>
                  </div>
                )}
                <div className="flex items-center justify-between border-t border-stone-200 pt-2.5 text-sm font-bold">
                  <span className="text-stone-900">{t("st.reportTotalOut")}</span>
                  <span className="text-base text-stone-900">
                    {formatMoney(periodReport.total_stock_out_value, settings, lang)}
                  </span>
                </div>
              </div>
            </div>
          )}
        </div>
      )}

      <ConfirmModal
        open={Boolean(deletePkgTarget)}
        title={t("confirm.deletePackage.title")}
        subject={
          deletePkgTarget
            ? `${deletePkgTarget.pkgName} (${formatNumber(deletePkgTarget.qtyInBase, lang)} ${unitLabel(deletePkgTarget.itemUnit)}) — ${deletePkgTarget.itemName}`
            : undefined
        }
        details={[
          t("confirm.deletePackage.d1"),
          t("confirm.deletePackage.d2"),
          t("confirm.deletePackage.d3"),
        ]}
        warningNote={t("confirm.permanentNote")}
        confirmLabel={t("wh.deleteBtn")}
        variant="danger"
        isPending={deletePackage.isPending}
        onConfirm={handleConfirmDeleteZeroPackage}
        onClose={() => setDeletePkgTarget(null)}
      />

      <ConfirmModal
        open={Boolean(reverseTarget)}
        title={t("confirm.reverseStocktake.title")}
        subject={
          reverseTarget
            ? `#${reverseTarget.id} · ${formatDateTime(reverseTarget.counted_at, lang)} · ${reverseTarget.items_counted} ${t("st.itemsLabel")}`
            : undefined
        }
        details={[
          t("confirm.reverseStocktake.d1"),
          t("confirm.reverseStocktake.d2"),
          t("confirm.reverseStocktake.d3"),
          t("confirm.reverseStocktake.d4"),
        ]}
        warningNote={t("confirm.oneWayReverseNote")}
        confirmLabel={t("rcv.reverseBtn")}
        variant="warning"
        icon="reverse"
        isPending={reverseStocktake.isPending}
        onConfirm={handleConfirmReverse}
        onClose={() => setReverseTarget(null)}
      />
    </div>
  );
}
