import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Plus, Search } from "lucide-react";
import {
  useAppSettings,
  useCategories,
  useItemsPaged,
  useUpdateItem,
} from "../lib/queries";
import { formatMoney, formatNumber } from "../lib/format";
import { useT } from "../lib/i18n";
import { useUiStore } from "../store/uiStore";
import { ItemModal } from "../components/ItemModal";
import { PaginationBar, SortableTh } from "../components/TableControls";
import { toggleSort } from "../lib/table";
import type { Item, ItemType, SortDir } from "../types/api";

const ITEM_TYPES: (ItemType | "")[] = [
  "",
  "ingredient",
  "consumable",
  "resale",
  "utility",
];

const TYPE_BADGE_CLASS: Record<ItemType, string> = {
  ingredient: "bg-emerald-50 text-emerald-800",
  consumable: "bg-sky-50 text-sky-800",
  resale: "bg-amber-50 text-amber-800",
  utility: "bg-purple-50 text-purple-800",
};

export function WarehousePage() {
  const { t, unitLabel, lang } = useT();
  const navigate = useNavigate();

  const { data: settings } = useAppSettings();
  const { data: categories = [], isLoading: categoriesLoading } = useCategories();
  const updateItem = useUpdateItem();

  const typeFilter = useUiStore((s) => s.warehouseTypeFilter);
  const categoryFilter = useUiStore((s) => s.warehouseCategoryFilter);
  const search = useUiStore((s) => s.warehouseSearch);
  const showArchived = useUiStore((s) => s.warehouseShowArchived);
  const setTypeFilter = useUiStore((s) => s.setWarehouseTypeFilter);
  const setCategoryFilter = useUiStore((s) => s.setWarehouseCategoryFilter);
  const setSearch = useUiStore((s) => s.setWarehouseSearch);
  const setShowArchived = useUiStore((s) => s.setWarehouseShowArchived);
  const setPendingReceiveItemId = useUiStore((s) => s.setPendingReceiveItemId);
  const pushToast = useUiStore((s) => s.pushToast);

  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [sortBy, setSortBy] = useState("name");
  const [sortDir, setSortDir] = useState<SortDir>("asc");

  const effectiveCategoryFilter =
    categoryFilter &&
    (categoriesLoading ||
      categories.some((c) => String(c.id) === categoryFilter))
      ? categoryFilter
      : "";

  const { data: paged, isLoading, isFetching } = useItemsPaged({
    page,
    page_size: pageSize,
    sort_by: sortBy,
    sort_dir: sortDir,
    item_type: typeFilter || undefined,
    category_id: effectiveCategoryFilter
      ? Number(effectiveCategoryFilter)
      : undefined,
    search: search || undefined,
    include_inactive: showArchived,
  });

  const filtered = paged?.items ?? [];

  const [modalOpen, setModalOpen] = useState(false);
  const [editingItem, setEditingItem] = useState<Item | null>(null);

  const sortedCategories = useMemo(() => {
    const locale = lang === "uk" ? "uk" : "en";
    return [...categories].sort((a, b) =>
      a.name.localeCompare(b.name, locale, { sensitivity: "base" }),
    );
  }, [categories, lang]);

  const handleSort = (field: string) => {
    const next = toggleSort(sortBy, sortDir, field, "asc");
    setSortBy(next.sortBy);
    setSortDir(next.sortDir);
    setPage(1);
  };

  const handleToggleActive = async (item: Item) => {
    try {
      await updateItem.mutateAsync({
        id: item.id,
        body: { is_active: !item.is_active },
      });
      pushToast(t("toast.saved"), "success");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
    }
  };

  const handleReceive = (itemId: number) => {
    setPendingReceiveItemId(itemId);
    navigate("/receiving");
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2.5">
          <div className="inline-flex flex-wrap rounded-lg border border-stone-200 bg-white p-1">
            {ITEM_TYPES.map((tp) => (
              <button
                key={tp || "all"}
                type="button"
                onClick={() => {
                  setTypeFilter(tp);
                  setPage(1);
                }}
                className={`rounded-md px-3 py-1.5 text-xs font-medium transition ${
                  typeFilter === tp
                    ? "bg-espresso-100 font-semibold text-espresso-800"
                    : "text-stone-600 hover:text-stone-900"
                }`}
              >
                {t(tp ? `type.${tp}` : "type.all")}
              </button>
            ))}
          </div>

          <div className="relative">
            <Search className="pointer-events-none absolute top-1/2 left-2.5 h-4 w-4 -translate-y-1/2 text-stone-400" />
            <input
              type="search"
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setPage(1);
              }}
              placeholder={t("wh.searchPlaceholder")}
              className="h-9 w-52 rounded-lg border border-stone-300 bg-white pr-3 pl-8 text-sm focus:border-espresso-700 focus:ring-2 focus:ring-espresso-700/15 focus:outline-none"
            />
          </div>

          <select
            value={effectiveCategoryFilter}
            onChange={(e) => {
              setCategoryFilter(e.target.value);
              setPage(1);
            }}
            className="h-9 rounded-lg border border-stone-300 bg-white px-2.5 text-sm focus:border-espresso-700 focus:outline-none"
          >
            <option value="">{t("rec.allCategories")}</option>
            {sortedCategories.map((c) => (
              <option key={c.id} value={String(c.id)}>
                {c.name}
              </option>
            ))}
          </select>

          <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-stone-600">
            <input
              type="checkbox"
              checked={showArchived}
              onChange={(e) => {
                setShowArchived(e.target.checked);
                setPage(1);
              }}
              className="rounded border-stone-300 accent-espresso-700"
            />
            <span>{t("wh.showArchived")}</span>
          </label>
        </div>

        <button
          type="button"
          onClick={() => {
            setEditingItem(null);
            setModalOpen(true);
          }}
          className="inline-flex items-center gap-1.5 rounded-lg bg-espresso-700 px-3.5 py-2 text-xs font-semibold text-white hover:bg-espresso-800"
        >
          <Plus className="h-4 w-4" />
          {t("wh.addItem")}
        </button>
      </div>

      <div className="overflow-hidden rounded-xl border border-stone-200 bg-white shadow-xs">
        {isLoading ? (
          <div className="p-8 text-center text-sm text-stone-500">
            {t("common.loading")}
          </div>
        ) : filtered.length === 0 ? (
          <div className="px-6 py-12 text-center">
            <h3 className="text-sm font-semibold text-stone-900">
              {t("wh.emptyTitle")}
            </h3>
            <p className="mt-1 text-sm text-stone-500">{t("wh.emptyText")}</p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-sm">
              <thead>
                <tr className="border-b border-stone-200 bg-stone-50/80 text-xs">
                  <SortableTh
                    label={t("wh.colName")}
                    field="name"
                    sortBy={sortBy}
                    sortDir={sortDir}
                    onSort={handleSort}
                  />
                  <SortableTh
                    label={t("wh.colType")}
                    field="item_type"
                    sortBy={sortBy}
                    sortDir={sortDir}
                    onSort={handleSort}
                  />
                  <SortableTh
                    label={t("wh.colStock")}
                    field="current_stock"
                    sortBy={sortBy}
                    sortDir={sortDir}
                    onSort={handleSort}
                    align="right"
                  />
                  <SortableTh
                    label={t("wh.colCost")}
                    field="purchase_price"
                    sortBy={sortBy}
                    sortDir={sortDir}
                    onSort={handleSort}
                    align="right"
                  />
                  <SortableTh
                    label={t("wh.colSale")}
                    field="sale_price"
                    sortBy={sortBy}
                    sortDir={sortDir}
                    onSort={handleSort}
                    align="right"
                  />
                  <SortableTh
                    label={t("wh.colValue")}
                    field="stock_value"
                    sortBy={sortBy}
                    sortDir={sortDir}
                    onSort={handleSort}
                    align="right"
                  />
                  <th className="px-4 py-3 text-right text-xs font-semibold text-stone-500">
                    {t("wh.colActions")}
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-stone-100">
                {filtered.map((item) => {
                  const u = unitLabel(item.unit);
                  return (
                    <tr key={item.id} className="hover:bg-espresso-50/40">
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-2 font-medium text-stone-900">
                          <span>{item.name}</span>
                          {!item.is_active && (
                            <span className="rounded-full bg-stone-100 px-2 py-0.5 text-[11px] font-medium text-stone-500">
                              {t("wh.archivedBadge")}
                            </span>
                          )}
                        </div>
                        {(item.used_in_recipes > 0 || item.notes) && (
                          <div className="mt-0.5 text-xs text-stone-500">
                            {item.used_in_recipes > 0
                              ? `${item.used_in_recipes} ${t("wh.inRecipes")}`
                              : ""}
                            {item.used_in_recipes > 0 && item.notes ? " · " : ""}
                            {item.notes}
                          </div>
                        )}
                        {item.packages.length > 0 && (
                          <div className="mt-1 flex flex-wrap gap-1">
                            {item.packages.map((pkg) => (
                              <span
                                key={pkg.id}
                                className="inline-flex rounded bg-espresso-50 px-1.5 py-0.5 text-[11px] font-medium text-espresso-800"
                              >
                                {pkg.name} ({formatNumber(pkg.quantity_in_base, lang)} {u})
                              </span>
                            ))}
                          </div>
                        )}
                      </td>

                      <td className="px-4 py-3">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span
                            className={`inline-flex rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                              TYPE_BADGE_CLASS[item.item_type]
                            }`}
                          >
                            {t(`type.${item.item_type}`)}
                          </span>
                          {item.category_name && (
                            <span className="inline-flex rounded-full bg-stone-100 px-2 py-0.5 text-[11px] font-medium text-stone-700">
                              {item.category_name}
                            </span>
                          )}
                        </div>
                      </td>

                      <td className="px-4 py-3 text-right whitespace-nowrap">
                        {item.track_stock ? (
                          <span className="inline-flex items-center gap-1.5">
                            <span>
                              {formatNumber(item.current_stock, lang)} {u}
                            </span>
                            {item.is_low_stock && (
                              <span className="rounded-full bg-red-50 px-2 py-0.5 text-[11px] font-semibold text-red-700">
                                {t("wh.lowBadge")}
                              </span>
                            )}
                          </span>
                        ) : (
                          <span className="text-xs text-stone-400">
                            {t("wh.noTrack")}
                          </span>
                        )}
                      </td>

                      <td className="px-4 py-3 text-right whitespace-nowrap">
                        {formatMoney(item.purchase_price, settings, lang, {
                          unitCost: true,
                        })}{" "}
                        <span className="text-xs text-stone-400">/ {u}</span>
                      </td>

                      <td className="px-4 py-3 text-right whitespace-nowrap">
                        {item.sale_price != null ? (
                          <div>
                            <div>{formatMoney(item.sale_price, settings, lang)}</div>
                            {item.margin_percent != null && (
                              <div className="text-[11px] text-stone-400">
                                {item.margin_percent}%
                              </div>
                            )}
                          </div>
                        ) : (
                          <span className="text-stone-400">—</span>
                        )}
                      </td>

                      <td className="px-4 py-3 text-right whitespace-nowrap font-medium">
                        {item.track_stock
                          ? formatMoney(item.stock_value, settings, lang)
                          : "—"}
                      </td>

                      <td className="px-4 py-3">
                        <div className="flex justify-end gap-1.5">
                          {item.track_stock && item.is_active && (
                            <button
                              type="button"
                              onClick={() => handleReceive(item.id)}
                              className="rounded-md border border-stone-300 bg-white px-2.5 py-1 text-xs font-semibold text-stone-700 hover:bg-stone-100"
                            >
                              {t("wh.receiveBtn")}
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={() => {
                              setEditingItem(item);
                              setModalOpen(true);
                            }}
                            className="rounded-md border border-stone-300 bg-white px-2.5 py-1 text-xs font-semibold text-stone-700 hover:bg-stone-100"
                          >
                            {t("wh.editBtn")}
                          </button>
                          <button
                            type="button"
                            onClick={() => handleToggleActive(item)}
                            disabled={updateItem.isPending}
                            className="rounded-md border border-stone-300 bg-white px-2.5 py-1 text-xs font-semibold text-stone-600 hover:bg-stone-100 disabled:opacity-50"
                          >
                            {item.is_active ? t("wh.archiveBtn") : t("wh.restoreBtn")}
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
        {paged && (
          <PaginationBar
            page={paged.page}
            pageSize={paged.page_size}
            total={paged.total}
            totalPages={paged.total_pages}
            isFetching={isFetching}
            onPageChange={setPage}
            onPageSizeChange={(sz) => {
              setPageSize(sz);
              setPage(1);
            }}
          />
        )}
      </div>

      <ItemModal
        open={modalOpen}
        item={editingItem}
        onClose={() => setModalOpen(false)}
      />
    </div>
  );
}
