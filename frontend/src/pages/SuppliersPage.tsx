import { useState, type FormEvent } from "react";
import { Pencil, Search, Trash2, Truck, X } from "lucide-react";
import {
  useCreateSupplier,
  useDeleteSupplier,
  useSuppliersPaged,
  useUpdateSupplier,
} from "../lib/queries";
import { localizeErrorMessage } from "../lib/errors";
import { useT } from "../lib/i18n";
import { useUiStore } from "../store/uiStore";
import { ConfirmModal } from "../components/ConfirmModal";
import { PaginationBar, SortableTh } from "../components/TableControls";
import { toggleSort } from "../lib/table";
import type { SortDir, Supplier } from "../types/api";

export function SuppliersPage() {
  const { t, lang } = useT();
  const createSupplier = useCreateSupplier();
  const updateSupplier = useUpdateSupplier();
  const deleteSupplier = useDeleteSupplier();
  const pushToast = useUiStore((s) => s.pushToast);

  const [editingId, setEditingId] = useState<number | null>(null);
  const [name, setName] = useState("");
  const [contact, setContact] = useState("");
  const [notes, setNotes] = useState("");
  const [search, setSearch] = useState("");

  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [sortBy, setSortBy] = useState("name");
  const [sortDir, setSortDir] = useState<SortDir>("asc");

  const { data: paged, isLoading, isFetching } = useSuppliersPaged({
    page,
    page_size: pageSize,
    sort_by: sortBy,
    sort_dir: sortDir,
    search: search || undefined,
  });

  const rows = paged?.items ?? [];

  const handleSort = (field: string) => {
    const next = toggleSort(sortBy, sortDir, field, "asc");
    setSortBy(next.sortBy);
    setSortDir(next.sortDir);
    setPage(1);
  };

  const resetForm = () => {
    setEditingId(null);
    setName("");
    setContact("");
    setNotes("");
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    const cleaned = name.trim();
    if (!cleaned) {
      pushToast(t("val.nonEmptyName"), "error");
      return;
    }
    try {
      if (editingId != null) {
        await updateSupplier.mutateAsync({
          id: editingId,
          body: {
            name: cleaned,
            contact: contact.trim(),
            notes: notes.trim(),
          },
        });
      } else {
        await createSupplier.mutateAsync({
          name: cleaned,
          contact: contact.trim(),
          notes: notes.trim(),
        });
      }
      resetForm();
      pushToast(t("toast.saved"), "success");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
    }
  };

  const handleEdit = (sup: Supplier) => {
    setEditingId(sup.id);
    setName(sup.name);
    setContact(sup.contact);
    setNotes(sup.notes);
  };

  const [deleteTarget, setDeleteTarget] = useState<Supplier | null>(null);

  const handleConfirmDelete = async () => {
    if (!deleteTarget) return;
    try {
      await deleteSupplier.mutateAsync(deleteTarget.id);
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
              <Truck className="h-4 w-4 text-espresso-700" />
              {editingId != null ? t("sup.editTitle") : t("sup.addTitle")}
            </h2>
            <p className="mt-0.5 text-xs text-stone-500">{t("sup.hint")}</p>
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
          className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-[1.2fr_1fr_1.4fr_auto] lg:items-end"
        >
          <div>
            <label className="mb-1 block text-xs font-semibold text-stone-600">
              {t("sup.name")}
            </label>
            <input
              required
              maxLength={120}
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder={t("sup.namePlaceholder")}
              className="h-9 w-full rounded-lg border border-stone-300 bg-white px-3 text-sm focus:border-espresso-700 focus:outline-none"
            />
          </div>

          <div>
            <label className="mb-1 block text-xs font-semibold text-stone-600">
              {t("sup.contact")}
            </label>
            <input
              maxLength={120}
              value={contact}
              onChange={(e) => setContact(e.target.value)}
              placeholder={t("sup.contactPlaceholder")}
              className="h-9 w-full rounded-lg border border-stone-300 bg-white px-3 text-sm focus:border-espresso-700 focus:outline-none"
            />
          </div>

          <div>
            <label className="mb-1 block text-xs font-semibold text-stone-600">
              {t("sup.notes")}
            </label>
            <input
              maxLength={300}
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              className="h-9 w-full rounded-lg border border-stone-300 bg-white px-3 text-sm focus:border-espresso-700 focus:outline-none"
            />
          </div>

          <button
            type="submit"
            disabled={createSupplier.isPending || updateSupplier.isPending}
            className="h-9 rounded-lg bg-espresso-700 px-5 text-xs font-semibold text-white hover:bg-espresso-800 disabled:opacity-50"
          >
            {t("common.save")}
          </button>
        </form>
      </div>

      {/* Search + list */}
      <div className="space-y-3">
        <div className="relative w-64">
          <Search className="pointer-events-none absolute top-1/2 left-2.5 h-4 w-4 -translate-y-1/2 text-stone-400" />
          <input
            type="search"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setPage(1);
            }}
            placeholder={t("sup.searchPlaceholder")}
            className="h-9 w-full rounded-lg border border-stone-300 bg-white pr-3 pl-8 text-sm focus:border-espresso-700 focus:outline-none"
          />
        </div>

        <div className="overflow-hidden rounded-xl border border-stone-200 bg-white shadow-xs">
          {isLoading ? (
            <div className="p-8 text-center text-sm text-stone-500">
              {t("common.loading")}
            </div>
          ) : rows.length === 0 ? (
            <div className="p-10 text-center text-sm text-stone-500">
              {t("sup.empty")}
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-sm">
                <thead>
                  <tr className="border-b border-stone-200 bg-stone-50/80 text-xs">
                    <SortableTh
                      label={t("sup.name")}
                      field="name"
                      sortBy={sortBy}
                      sortDir={sortDir}
                      onSort={handleSort}
                    />
                    <SortableTh
                      label={t("sup.contact")}
                      field="contact"
                      sortBy={sortBy}
                      sortDir={sortDir}
                      onSort={handleSort}
                    />
                    <th className="px-4 py-3 text-left text-xs font-semibold text-stone-500">
                      {t("sup.notes")}
                    </th>
                    <SortableTh
                      label={t("sup.colReceipts")}
                      field="receipts_count"
                      sortBy={sortBy}
                      sortDir={sortDir}
                      onSort={handleSort}
                    />
                    <th className="px-4 py-3 text-right text-xs font-semibold text-stone-500">
                      {t("wh.colActions")}
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-stone-100">
                  {rows.map((sup) => (
                    <tr key={sup.id} className="hover:bg-espresso-50/40">
                      <td className="px-4 py-3 font-semibold text-stone-900">
                        {sup.name}
                      </td>
                      <td className="px-4 py-3 text-xs text-stone-600">
                        {sup.contact || "—"}
                      </td>
                      <td className="px-4 py-3 text-xs text-stone-500">
                        {sup.notes || "—"}
                      </td>
                      <td className="px-4 py-3 whitespace-nowrap text-xs text-stone-600">
                        <span className="rounded-full bg-espresso-100 px-2.5 py-0.5 font-medium text-espresso-800">
                          {sup.receipts_count} {t("sup.receiptsCount")}
                        </span>
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex justify-end gap-1.5">
                          <button
                            type="button"
                            onClick={() => handleEdit(sup)}
                            aria-label="Edit"
                            className="rounded-md border border-stone-200 p-1.5 text-stone-600 hover:bg-stone-100"
                          >
                            <Pencil className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            onClick={() => setDeleteTarget(sup)}
                            disabled={deleteSupplier.isPending}
                            aria-label={t("wh.deleteBtn")}
                            className="rounded-md border border-stone-200 p-1.5 text-stone-500 hover:bg-red-50 hover:text-red-700"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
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
        title={t("confirm.deleteSupplier.title")}
        subject={
          deleteTarget
            ? `${deleteTarget.name} (${t("sup.colReceipts")}: ${deleteTarget.receipts_count})`
            : undefined
        }
        details={[
          t("confirm.deleteSupplier.d1"),
          t("confirm.deleteSupplier.d2"),
        ]}
        warningNote={t("confirm.permanentNote")}
        confirmLabel={t("wh.deleteBtn")}
        variant="danger"
        isPending={deleteSupplier.isPending}
        onConfirm={handleConfirmDelete}
        onClose={() => setDeleteTarget(null)}
      />
    </div>
  );
}
