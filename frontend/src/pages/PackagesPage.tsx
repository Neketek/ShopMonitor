import { useMemo, useState, type FormEvent } from "react";
import { Boxes, Pencil, Search, Trash2, X } from "lucide-react";
import {
  useAppSettings,
  useCreatePackage,
  useDeletePackage,
  useItems,
  usePackagesPaged,
  useUpdatePackage,
} from "../lib/queries";
import { formatNumber } from "../lib/format";
import { localizeErrorMessage } from "../lib/errors";
import { useT } from "../lib/i18n";
import { useUiStore } from "../store/uiStore";
import { ConfirmModal } from "../components/ConfirmModal";
import { SearchableItemSelect } from "../components/SearchableItemSelect";
import { DecimalInput } from "../components/DecimalInput";
import { PaginationBar, SortableTh } from "../components/TableControls";
import { toggleSort } from "../lib/table";
import type { ItemPackage, SortDir } from "../types/api";

export function PackagesPage() {
  const { t, lang, unitLabel } = useT();
  const { data: settings } = useAppSettings();
  const { data: items = [] } = useItems();
  const createPackage = useCreatePackage();
  const updatePackage = useUpdatePackage();
  const deletePackage = useDeletePackage();
  const pushToast = useUiStore((s) => s.pushToast);

  const stockItems = useMemo(
    () => items.filter((i) => i.is_active && i.track_stock),
    [items],
  );
  const itemById = useMemo(() => new Map(items.map((i) => [i.id, i])), [items]);

  const sortedStockItems = useMemo(() => {
    const locale = lang === "uk" ? "uk" : "en";
    return [...stockItems].sort((a, b) =>
      a.name.localeCompare(b.name, locale, { sensitivity: "base" }),
    );
  }, [stockItems, lang]);

  // Form state
  const [editingId, setEditingId] = useState<number | null>(null);
  const [itemId, setItemId] = useState("");
  const [name, setName] = useState("");
  const [quantityInBase, setQuantityInBase] = useState("");
  const [notes, setNotes] = useState("");

  // Filters & server-side pagination/sorting
  const [search, setSearch] = useState("");
  const [itemFilter, setItemFilter] = useState("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [sortBy, setSortBy] = useState("item_name");
  const [sortDir, setSortDir] = useState<SortDir>("asc");

  const effectiveItemFilter =
    itemFilter && stockItems.some((i) => String(i.id) === itemFilter)
      ? itemFilter
      : "";

  const { data: paged, isLoading, isFetching } = usePackagesPaged({
    page,
    page_size: pageSize,
    sort_by: sortBy,
    sort_dir: sortDir,
    item_id: effectiveItemFilter ? Number(effectiveItemFilter) : undefined,
    search: search || undefined,
  });

  const rows = paged?.items ?? [];
  const selectedItem = itemId ? itemById.get(Number(itemId)) : undefined;
  const selectableItems = useMemo(() => {
    if (!selectedItem || stockItems.some((i) => i.id === selectedItem.id)) {
      return stockItems;
    }
    return [...stockItems, selectedItem];
  }, [stockItems, selectedItem]);

  const handleSort = (field: string) => {
    const next = toggleSort(sortBy, sortDir, field, "asc");
    setSortBy(next.sortBy);
    setSortDir(next.sortDir);
    setPage(1);
  };

  const resetForm = () => {
    setEditingId(null);
    setItemId("");
    setName("");
    setQuantityInBase("");
    setNotes("");
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    const parsedItemId = Number(itemId);
    const cleanedName = name.trim();
    const parsedQty = Number(quantityInBase);

    if (!(parsedItemId > 0) || !cleanedName) {
      pushToast(t("val.requiredFields"), "error");
      return;
    }
    if (!Number.isFinite(parsedQty) || parsedQty <= 0) {
      pushToast(t("val.positiveQty"), "error");
      return;
    }

    try {
      if (editingId != null) {
        await updatePackage.mutateAsync({
          id: editingId,
          body: {
            item_id: parsedItemId,
            name: cleanedName,
            quantity_in_base: parsedQty,
            notes: notes.trim(),
          },
        });
      } else {
        await createPackage.mutateAsync({
          item_id: parsedItemId,
          name: cleanedName,
          quantity_in_base: parsedQty,
          notes: notes.trim(),
        });
      }
      resetForm();
      pushToast(t("toast.saved"), "success");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
    }
  };

  const handleEdit = (pkg: ItemPackage) => {
    setEditingId(pkg.id);
    setItemId(String(pkg.item_id));
    setName(pkg.name);
    setQuantityInBase(String(pkg.quantity_in_base));
    setNotes(pkg.notes);
  };

  const [deleteTarget, setDeleteTarget] = useState<ItemPackage | null>(null);

  const handleConfirmDelete = async () => {
    if (!deleteTarget) return;
    try {
      await deletePackage.mutateAsync(deleteTarget.id);
      if (editingId === deleteTarget.id) resetForm();
      setDeleteTarget(null);
      pushToast(t("toast.deleted"), "success");
    } catch (err) {
      setDeleteTarget(null);
      pushToast(
        localizeErrorMessage(err instanceof Error ? err.message : String(err), lang),
        "error",
      );
    }
  };

  return (
    <div className="space-y-5">
      {/* Add / Edit form */}
      <div className="rounded-xl border border-stone-200 bg-white p-5 shadow-xs">
        <div className="mb-3 flex items-center justify-between">
          <div>
            <h2 className="flex items-center gap-2 text-sm font-semibold text-stone-900">
              <Boxes className="h-4 w-4 text-espresso-700" />
              {editingId != null ? t("pkg.editTitle") : t("pkg.addTitle")}
            </h2>
            <p className="mt-0.5 text-xs text-stone-500">{t("pkg.hint")}</p>
          </div>
          {editingId != null && (
            <button
              type="button"
              onClick={resetForm}
              className="inline-flex items-center gap-1 text-xs font-medium text-stone-500 hover:text-stone-800"
            >
              <X className="h-3.5 w-3.5" />
              {t("common.cancel")}
            </button>
          )}
        </div>

        <form
          noValidate
          onSubmit={handleSubmit}
          className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-[1.4fr_1.3fr_0.9fr_1.1fr_auto] lg:items-end"
        >
          <div>
            <label className="mb-1 block text-xs font-semibold text-stone-600">
              {t("pkg.item")}
            </label>
            <SearchableItemSelect
              items={selectableItems}
              value={itemId}
              settings={settings}
              onChange={setItemId}
              placeholder={t("pkg.selectItem")}
            />
          </div>

          <div>
            <label className="mb-1 block text-xs font-semibold text-stone-600">
              {t("pkg.name")}
            </label>
            <input
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder={t("pkg.namePlaceholder")}
              className="h-9 w-full rounded-lg border border-stone-300 bg-white px-3 text-sm focus:border-espresso-700 focus:ring-2 focus:ring-espresso-700/15 focus:outline-none"
            />
          </div>

          <div>
            <label className="mb-1 block text-xs font-semibold text-stone-600">
              {t("pkg.size")}
              {selectedItem ? ` (${unitLabel(selectedItem.unit)})` : ""}
            </label>
            <DecimalInput
              required
              value={quantityInBase}
              onValueChange={setQuantityInBase}
              placeholder="1000"
              className="h-9 w-full rounded-lg border border-stone-300 bg-white px-3 text-sm focus:border-espresso-700 focus:ring-2 focus:ring-espresso-700/15 focus:outline-none"
            />
          </div>

          <div>
            <label className="mb-1 block text-xs font-semibold text-stone-600">
              {t("pkg.notes")}
            </label>
            <input
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder={t("pkg.notesPlaceholder")}
              className="h-9 w-full rounded-lg border border-stone-300 bg-white px-3 text-sm focus:border-espresso-700 focus:ring-2 focus:ring-espresso-700/15 focus:outline-none"
            />
          </div>

          <button
            type="submit"
            disabled={createPackage.isPending || updatePackage.isPending}
            className="h-9 rounded-lg bg-espresso-700 px-4 text-xs font-semibold text-white hover:bg-espresso-800 disabled:opacity-50"
          >
            {editingId != null ? t("common.save") : t("common.add")}
          </button>
        </form>
      </div>

      {/* Filters & table */}
      <div className="space-y-3">
        <div className="flex flex-wrap items-center gap-2.5">
          <div className="relative max-w-xs flex-1 min-w-[200px]">
            <Search className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-stone-400" />
            <input
              type="search"
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setPage(1);
              }}
              placeholder={t("pkg.search")}
              className="h-9 w-full rounded-lg border border-stone-300 bg-white pr-3 pl-9 text-sm focus:border-espresso-700 focus:ring-2 focus:ring-espresso-700/15 focus:outline-none"
            />
          </div>

          <select
            value={effectiveItemFilter}
            onChange={(e) => {
              setItemFilter(e.target.value);
              setPage(1);
            }}
            className="h-9 rounded-lg border border-stone-300 bg-white px-2.5 text-sm text-stone-700 focus:border-espresso-700 focus:outline-none"
          >
            <option value="">{t("pkg.allItems")}</option>
            {sortedStockItems.map((it) => (
              <option key={it.id} value={it.id}>
                {it.name} ({unitLabel(it.unit)})
              </option>
            ))}
          </select>
        </div>

        <div className="overflow-hidden rounded-xl border border-stone-200 bg-white shadow-xs">
          {isLoading ? (
            <div className="p-8 text-center text-sm text-stone-500">
              {t("common.loading")}
            </div>
          ) : rows.length === 0 ? (
            <div className="p-10 text-center text-sm text-stone-500">
              {t("pkg.empty")}
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-stone-200 bg-stone-50 text-xs tracking-wider text-stone-500 uppercase">
                  <tr>
                    <SortableTh
                      label={t("pkg.item")}
                      field="item_name"
                      sortBy={sortBy}
                      sortDir={sortDir}
                      onSort={handleSort}
                    />
                    <SortableTh
                      label={t("pkg.name")}
                      field="name"
                      sortBy={sortBy}
                      sortDir={sortDir}
                      onSort={handleSort}
                    />
                    <SortableTh
                      label={t("pkg.size")}
                      field="quantity_in_base"
                      sortBy={sortBy}
                      sortDir={sortDir}
                      onSort={handleSort}
                      align="right"
                    />
                    <th className="px-4 py-3 font-semibold">{t("pkg.notes")}</th>
                    <th className="px-4 py-3 text-right font-semibold">
                      {t("common.actions")}
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-stone-100">
                  {rows.map((pkg) => (
                    <tr key={pkg.id} className="hover:bg-espresso-50/40">
                      <td className="px-4 py-3 font-medium text-stone-900">
                        {pkg.item_name}
                        <span className="ml-1.5 text-xs font-normal text-stone-400">
                          ({unitLabel(pkg.item_unit)})
                        </span>
                      </td>
                      <td className="px-4 py-3">
                        <span className="inline-flex items-center gap-1.5 rounded-full bg-espresso-50 px-2.5 py-0.5 text-xs font-semibold text-espresso-800">
                          <Boxes className="h-3 w-3" />
                          {pkg.name}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-right font-semibold whitespace-nowrap text-stone-800">
                        {formatNumber(pkg.quantity_in_base, lang)}{" "}
                        <span className="text-xs font-normal text-stone-500">
                          {unitLabel(pkg.item_unit)}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-xs text-stone-500">
                        {pkg.notes || "—"}
                      </td>
                      <td className="px-4 py-3 text-right whitespace-nowrap">
                        <div className="inline-flex items-center gap-1.5">
                          <button
                            type="button"
                            onClick={() => handleEdit(pkg)}
                            className="inline-flex items-center gap-1 rounded-md border border-stone-300 bg-white px-2.5 py-1 text-xs font-medium text-stone-700 hover:bg-stone-100"
                          >
                            <Pencil className="h-3 w-3" />
                            {t("wh.editBtn")}
                          </button>
                          <button
                            type="button"
                            onClick={() => setDeleteTarget(pkg)}
                            disabled={deletePackage.isPending}
                            className="inline-flex items-center gap-1 rounded-md border border-red-200 bg-red-50 px-2.5 py-1 text-xs font-medium text-red-700 hover:bg-red-100 disabled:opacity-50"
                          >
                            <Trash2 className="h-3 w-3" />
                            {t("wh.deleteBtn")}
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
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
      </div>

      <ConfirmModal
        open={Boolean(deleteTarget)}
        title={t("confirm.deletePackage.title")}
        subject={
          deleteTarget
            ? `${deleteTarget.name} (${formatNumber(deleteTarget.quantity_in_base, lang)} ${unitLabel(deleteTarget.item_unit)}) — ${deleteTarget.item_name}`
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
        onConfirm={handleConfirmDelete}
        onClose={() => setDeleteTarget(null)}
      />
    </div>
  );
}
