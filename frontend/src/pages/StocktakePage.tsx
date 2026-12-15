import { useMemo, useState, type FormEvent } from "react";
import {
  ArrowDown,
  ArrowUp,
  Search,
  RotateCcw,
  ChevronDown,
  ChevronRight,
  ClipboardCheck,
} from "lucide-react";
import {
  useAppSettings,
  useCreateStocktake,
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
} from "../lib/format";
import { useT } from "../lib/i18n";
import { useUiStore } from "../store/uiStore";
import { PaginationBar, SortableTh } from "../components/TableControls";
import { toggleSort } from "../lib/table";
import type { ItemType, SortDir } from "../types/api";

type StocktakeTab = "new" | "history" | "report";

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
  const pushToast = useUiStore((s) => s.pushToast);

  const [activeTab, setActiveTab] = useState<StocktakeTab>("new");

  // New stocktake draft state
  const [countedAt, setCountedAt] = useState(currentLocalDateTimeInput);
  const [note, setNote] = useState("");
  const [search, setSearch] = useState("");
  const [typeFilter, setTypeFilter] = useState<ItemType | "">("");
  const [counts, setCounts] = useState<Record<number, string>>({});

  // History expand
  const [expandedId, setExpandedId] = useState<number | null>(null);

  // Period report dates
  const initBounds = useMemo(() => monthBounds(currentMonthStr()), []);
  const [reportFrom, setReportFrom] = useState(initBounds.from);
  const [reportTo, setReportTo] = useState(initBounds.to);
  const { data: periodReport } = usePeriodInventoryReport(reportFrom, reportTo);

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
          const getDiff = (it: typeof a) => {
            const raw = counts[it.id] ?? "";
            if (!raw.trim() || !Number.isFinite(Number(raw))) return -1e18;
            const dq = Number(raw) - it.current_stock;
            return sheetSortBy === "diff_qty" ? dq : dq * it.purchase_price;
          };
          return (getDiff(a) - getDiff(b)) * mult;
        }
        return a.name.localeCompare(b.name, locale, { sensitivity: "base" }) * mult;
      });
  }, [stockItems, typeFilter, search, lang, sheetSortBy, sheetSortDir, counts]);

  const sheetTotalPages = Math.max(1, Math.ceil(filteredItems.length / sheetPageSize));
  const safeSheetPage = Math.min(sheetPage, sheetTotalPages);
  const pagedSheetItems = useMemo(() => {
    const start = (safeSheetPage - 1) * sheetPageSize;
    return filteredItems.slice(start, start + sheetPageSize);
  }, [filteredItems, safeSheetPage, sheetPageSize]);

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
      const raw = counts[item.id];
      if (raw === undefined || raw.trim() === "") continue;
      const actual = Number(raw);
      if (!Number.isFinite(actual) || actual < 0) continue;
      counted++;
      const diffQty = actual - item.current_stock;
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
  }, [stockItems, counts]);

  const handleFillExpected = () => {
    const next: Record<number, string> = {};
    for (const item of stockItems) {
      next[item.id] = String(item.current_stock);
    }
    setCounts(next);
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    const lines = [];
    for (const item of stockItems) {
      const raw = counts[item.id];
      if (raw === undefined || raw.trim() === "") continue;
      const actual = Number(raw);
      if (!Number.isFinite(actual) || actual < 0) {
        pushToast(t("val.nonNegativeCount"), "error");
        return;
      }
      lines.push({ item_id: item.id, actual_qty: actual });
    }

    if (lines.length === 0) return;

    try {
      await createStocktake.mutateAsync({
        counted_at: countedAt ? new Date(countedAt).toISOString() : null,
        note: note.trim(),
        lines,
      });
      setCounts({});
      setNote("");
      setCountedAt(currentLocalDateTimeInput());
      pushToast(t("toast.stocktakeDone"), "success");
      setActiveTab("history");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
    }
  };

  const handleReverse = async (id: number) => {
    if (!window.confirm(t("st.confirmReverse"))) return;
    try {
      await reverseStocktake.mutateAsync(id);
      pushToast(t("toast.reversed"), "success");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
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
                  onChange={(e) => setCountedAt(e.target.value)}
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
                    onChange={(e) => setSearch(e.target.value)}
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
                        onClick={() => setTypeFilter(tp)}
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

              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={handleFillExpected}
                  className="rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 text-xs font-semibold text-stone-700 hover:bg-stone-100"
                >
                  {t("st.fillExpected")}
                </button>
                <button
                  type="button"
                  onClick={() => setCounts({})}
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
                    <th className="w-36 px-4 py-2.5 text-right text-xs font-semibold text-stone-500">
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
                <tbody className="divide-y divide-stone-100">
                  {pagedSheetItems.map((item) => {
                    const u = unitLabel(item.unit);
                    const raw = counts[item.id] ?? "";
                    const hasInput = raw.trim() !== "";
                    const parsedNum = Number(raw);
                    const isInvalid =
                      hasInput && (!Number.isFinite(parsedNum) || parsedNum < 0);
                    const actual = hasInput && !isInvalid ? parsedNum : null;
                    const diffQty =
                      actual !== null ? actual - item.current_stock : null;
                    const diffVal =
                      diffQty !== null ? diffQty * item.purchase_price : null;

                    return (
                      <tr key={item.id} className="hover:bg-espresso-50/30">
                        <td className="px-4 py-2">
                          <div className="font-medium text-stone-900">
                            {item.name}
                          </div>
                          <div className="text-[11px] text-stone-400">
                            {t(`type.${item.item_type}`)} ·{" "}
                            {formatMoney(item.purchase_price, settings, lang, {
                              unitCost: true,
                            })}{" "}
                            / {u}
                          </div>
                        </td>
                        <td className="px-4 py-2 text-right whitespace-nowrap text-stone-600">
                          {formatNumber(item.current_stock, lang)} {u}
                        </td>
                        <td className="px-4 py-2">
                          <input
                            type="number"
                            step="any"
                            min="0"
                            placeholder={String(item.current_stock)}
                            value={raw}
                            onChange={(e) =>
                              setCounts((prev) => ({
                                ...prev,
                                [item.id]: e.target.value,
                              }))
                            }
                            className={`h-8 w-full rounded-md border bg-white px-2.5 text-right text-sm focus:outline-none ${
                              isInvalid
                                ? "border-red-500 ring-2 ring-red-500/15 focus:border-red-600"
                                : "border-stone-300 focus:border-espresso-700"
                            }`}
                          />
                        </td>
                        <td
                          className={`px-4 py-2 text-right whitespace-nowrap font-medium ${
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
                          className={`px-4 py-2 text-right whitespace-nowrap font-semibold ${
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
                  -{formatMoney(liveSummary.shortages, settings, lang)}
                </strong>
              </div>
              <div>
                <span className="text-stone-500">{t("st.surpluses")}: </span>
                <strong className="text-emerald-700">
                  +{formatMoney(liveSummary.surpluses, settings, lang)}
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
                          <div className="flex items-center gap-2 font-semibold text-stone-900">
                            <span>
                              #{st.id} · {formatDateTime(st.counted_at, lang)}
                            </span>
                            {st.is_reversed && (
                              <span className="rounded-full bg-red-50 px-2 py-0.5 text-[11px] font-semibold text-red-700">
                                {t("rcv.reversedBadge")}
                              </span>
                            )}
                          </div>
                          <div className="mt-0.5 text-xs text-stone-500">
                            {st.items_counted} items · {st.discrepancies_count} diff
                            {st.note ? ` · ${st.note}` : ""}
                          </div>
                        </div>
                      </button>

                      <div className="flex flex-wrap items-center gap-5">
                        <div className="text-right text-xs">
                          <div className="text-stone-500">{t("st.shortages")}</div>
                          <div className="text-sm font-bold text-red-700">
                            -{formatMoney(st.shortage_value, settings, lang)}
                          </div>
                        </div>
                        <div className="text-right text-xs">
                          <div className="text-stone-500">{t("st.surpluses")}</div>
                          <div className="text-sm font-bold text-emerald-700">
                            +{formatMoney(st.surplus_value, settings, lang)}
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
                            onClick={() => handleReverse(st.id)}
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
                                    {formatNumber(line.actual_qty, lang)}{" "}
                                    {unitLabel(line.item_unit)}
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

          {periodReport && (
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
                    -
                    {formatMoney(
                      periodReport.stocktake_surplus_value,
                      settings,
                      lang,
                    )}
                  </span>
                </div>
                <div className="flex items-center justify-between border-t border-stone-200 pt-2.5 text-sm font-bold">
                  <span className="text-stone-900">{t("st.reportTotalOut")}</span>
                  <span className="text-base text-stone-900">
                    {formatMoney(periodReport.total_stock_out_value, settings, lang)}
                  </span>
                </div>
              </div>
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
    </div>
  );
}
