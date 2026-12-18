import { useMemo, useRef, useState, type FormEvent } from "react";
import { Plus, Trash2, RotateCcw } from "lucide-react";
import {
  useAppSettings,
  useCreateWriteoffs,
  useItems,
  useMovementsPaged,
  useReverseMovement,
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
import { SearchableItemSelect } from "../components/SearchableItemSelect";
import { PaginationBar, SortableTh } from "../components/TableControls";
import { toggleSort } from "../lib/table";
import type { SortDir, StockMovement } from "../types/api";

interface WriteoffDraftLine {
  key: number;
  item_id: string;
  package_id: string;
  quantity: string;
  reason: string;
}

let woSeq = 1;

export function WriteoffsPage() {
  const { t, unitLabel, lang } = useT();
  const { data: settings } = useAppSettings();
  const { data: items = [] } = useItems();

  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [sortBy, setSortBy] = useState("occurred_at");
  const [sortDir, setSortDir] = useState<SortDir>("desc");

  const { data: pagedWriteoffs, isFetching } = useMovementsPaged({
    page,
    page_size: pageSize,
    sort_by: sortBy,
    sort_dir: sortDir,
    movement_type: "writeoff",
  });
  const writeoffs = pagedWriteoffs?.items ?? [];

  const handleSort = (field: string) => {
    const next = toggleSort(
      sortBy,
      sortDir,
      field,
      field === "occurred_at" ? "desc" : "asc",
    );
    setSortBy(next.sortBy);
    setSortDir(next.sortDir);
    setPage(1);
  };

  const createWriteoffs = useCreateWriteoffs();
  const reverseMovement = useReverseMovement();
  const pushToast = useUiStore((s) => s.pushToast);

  const stockItems = useMemo(
    () => items.filter((i) => i.is_active && i.track_stock),
    [items],
  );
  const itemById = useMemo(
    () => new Map(stockItems.map((i) => [i.id, i])),
    [stockItems],
  );

  const [occurredAt, setOccurredAt] = useState(currentLocalDateTimeInput);
  const [dateTouched, setDateTouched] = useState(false);
  const submittingRef = useRef(false);
  const [defaultReason, setDefaultReason] = useState("");
  const [rawLines, setRawLines] = useState<WriteoffDraftLine[]>(() => [
    {
      key: woSeq++,
      item_id: "",
      package_id: "",
      quantity: "",
      reason: "",
    },
  ]);

  const defaultItemId = stockItems[0] ? String(stockItems[0].id) : "";
  const lines = useMemo(
    () =>
      rawLines.map((l) =>
        l.item_id || !defaultItemId ? l : { ...l, item_id: defaultItemId },
      ),
    [rawLines, defaultItemId],
  );

  const totalLoss = useMemo(() => {
    let sum = 0;
    for (const line of lines) {
      const item = itemById.get(Number(line.item_id));
      const qty = Number(line.quantity);
      const pkg =
        item && line.package_id
          ? item.packages.find((p) => String(p.id) === line.package_id)
          : undefined;
      const baseQty = pkg ? qty * pkg.quantity_in_base : qty;
      if (item && baseQty > 0) {
        sum += baseQty * item.purchase_price;
      }
    }
    return sum;
  }, [lines, itemById]);

  const addLine = () => {
    setRawLines((prev) => [
      ...prev,
      {
        key: woSeq++,
        item_id: defaultItemId,
        package_id: "",
        quantity: "",
        reason: "",
      },
    ]);
  };

  const updateLine = (
    key: number,
    field: keyof Omit<WriteoffDraftLine, "key">,
    value: string,
  ) => {
    setRawLines((prev) =>
      prev.map((l) => {
        if (l.key !== key) return l;
        const next = { ...l, item_id: l.item_id || defaultItemId, [field]: value };
        if (field === "item_id") {
          next.package_id = "";
        }
        return next;
      }),
    );
  };

  const removeLine = (key: number) => {
    setRawLines((prev) => (prev.length > 1 ? prev.filter((l) => l.key !== key) : prev));
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (submittingRef.current) return;
    const validatedLines = [];
    for (const l of lines) {
      const itemId = Number(l.item_id);
      const qty = Number(l.quantity);
      if (!(itemId > 0) || !Number.isFinite(qty) || qty <= 0) {
        pushToast(t("val.positiveQty"), "error");
        return;
      }
      const item = itemById.get(itemId);
      const validPkg =
        item && l.package_id
          ? item.packages.find((p) => String(p.id) === l.package_id)
          : undefined;
      if (l.package_id && !validPkg) {
        pushToast(t("val.packageDeleted"), "error");
        return;
      }
      validatedLines.push({
        item_id: itemId,
        quantity: qty,
        package_id: validPkg ? validPkg.id : undefined,
        reason: l.reason.trim(),
      });
    }

    submittingRef.current = true;
    try {
      const isoOccurredAt = dateTouched
        ? localDateTimeInputToIso(occurredAt)
        : null;
      await createWriteoffs.mutateAsync({
        occurred_at: isoOccurredAt,
        reason: defaultReason.trim(),
        lines: validatedLines,
      });
      setOccurredAt(currentLocalDateTimeInput());
      setDateTouched(false);
      setDefaultReason("");
      setRawLines([
        {
          key: woSeq++,
          item_id: defaultItemId,
          package_id: "",
          quantity: "",
          reason: "",
        },
      ]);
      pushToast(t("toast.writeoffDone"), "success");
    } catch (err) {
      pushToast(
        localizeErrorMessage(err instanceof Error ? err.message : String(err), lang),
        "error",
      );
    } finally {
      submittingRef.current = false;
    }
  };

  const [reverseTarget, setReverseTarget] = useState<StockMovement | null>(null);

  const handleConfirmReverse = async () => {
    if (!reverseTarget) return;
    try {
      await reverseMovement.mutateAsync(reverseTarget.id);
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
    <div className="space-y-5">
      <div className="rounded-xl border border-stone-200 bg-white shadow-xs">
        <div className="border-b border-stone-200 px-5 py-4">
          <h2 className="text-sm font-semibold text-stone-900">
            {t("wo.formTitle")}
          </h2>
          <p className="mt-0.5 text-xs text-stone-500">{t("wo.hint")}</p>
        </div>

        <div className="p-5">
          {stockItems.length === 0 ? (
            <p className="text-sm text-stone-500">{t("wo.noItemsHint")}</p>
          ) : (
            <form noValidate onSubmit={handleSubmit} className="space-y-4">
              <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-xs font-semibold text-stone-600">
                    {t("wo.date")}
                  </label>
                  <input
                    type="datetime-local"
                    value={occurredAt}
                    onChange={(e) => {
                      setOccurredAt(e.target.value);
                      setDateTouched(true);
                    }}
                    className="h-9 w-full rounded-lg border border-stone-300 bg-white px-3 text-sm focus:border-espresso-700 focus:outline-none"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs font-semibold text-stone-600">
                    {t("wo.reason")}
                  </label>
                  <input
                    value={defaultReason}
                    onChange={(e) => setDefaultReason(e.target.value)}
                    placeholder={t("wo.reasonPlaceholder")}
                    className="h-9 w-full rounded-lg border border-stone-300 bg-white px-3 text-sm focus:border-espresso-700 focus:outline-none"
                  />
                </div>
              </div>

              <div className="space-y-2.5">
                {lines.map((line) => {
                  const item = itemById.get(Number(line.item_id));
                  const u = item ? unitLabel(item.unit) : "";
                  const selectedPkg =
                    item && line.package_id
                      ? item.packages.find((p) => String(p.id) === line.package_id)
                      : undefined;
                  const qty = Number(line.quantity);
                  const baseQty = selectedPkg ? qty * selectedPkg.quantity_in_base : qty;
                  const loss =
                    item && baseQty > 0 ? baseQty * item.purchase_price : null;

                  return (
                    <div
                      key={line.key}
                      className="grid grid-cols-1 gap-2.5 rounded-lg border border-stone-200 bg-stone-50/70 p-3 sm:grid-cols-2 lg:grid-cols-[1.6fr_1.2fr_105px_1.3fr_120px_36px] lg:items-end"
                    >
                      <div>
                        <label className="mb-1 block text-[11px] font-semibold text-stone-600">
                          {t("rcv.item")}
                        </label>
                        <SearchableItemSelect
                          items={stockItems}
                          value={line.item_id}
                          settings={settings}
                          placeholder={t("pkg.selectItem")}
                          onChange={(val) => updateLine(line.key, "item_id", val)}
                        />
                      </div>

                      <div>
                        <label className="mb-1 block text-[11px] font-semibold text-stone-600">
                          {t("pkg.unitOrPack")}
                        </label>
                        <select
                          value={selectedPkg ? line.package_id : ""}
                          onChange={(e) =>
                            updateLine(line.key, "package_id", e.target.value)
                          }
                          className="h-9 w-full rounded-lg border border-stone-300 bg-white px-2 text-sm focus:border-espresso-700 focus:outline-none"
                        >
                          <option value="">
                            {t("pkg.baseUnitOption")} ({u})
                          </option>
                          {item?.packages.map((pkg) => (
                            <option key={pkg.id} value={pkg.id}>
                              {pkg.name} ({formatNumber(pkg.quantity_in_base, lang)} {u})
                            </option>
                          ))}
                        </select>
                      </div>

                      <div>
                        <label className="mb-1 block text-[11px] font-semibold text-stone-600">
                          {t("rcv.qty")}{" "}
                          {selectedPkg ? `(${selectedPkg.name})` : u ? `(${u})` : ""}
                        </label>
                        <DecimalInput
                          required
                          value={line.quantity}
                          onValueChange={(val) =>
                            updateLine(line.key, "quantity", val)
                          }
                          className="h-9 w-full rounded-lg border border-stone-300 bg-white px-2.5 text-sm focus:border-espresso-700 focus:outline-none"
                        />
                      </div>

                      <div>
                        <label className="mb-1 block text-[11px] font-semibold text-stone-600">
                          {t("wo.reason")}
                        </label>
                        <input
                          value={line.reason}
                          onChange={(e) =>
                            updateLine(line.key, "reason", e.target.value)
                          }
                          placeholder={defaultReason || t("wo.reasonPlaceholder")}
                          className="h-9 w-full rounded-lg border border-stone-300 bg-white px-2.5 text-sm focus:border-espresso-700 focus:outline-none"
                        />
                      </div>

                      <div className="text-right">
                        <div className="text-[11px] text-stone-500">
                          {selectedPkg && qty > 0
                            ? `-${formatNumber(baseQty, lang)} ${u}`
                            : t("wo.estLoss")}
                        </div>
                        <div className="text-sm font-bold text-red-700">
                          {loss != null
                            ? formatMoney(loss, settings, lang)
                            : "—"}
                        </div>
                        {item && selectedPkg && (
                          <div className="mt-0.5 leading-tight">
                            <div className="text-xs font-medium text-stone-700">
                              {formatMoney(
                                item.purchase_price * selectedPkg.quantity_in_base,
                                settings,
                                lang,
                              )}{" "}
                              / {selectedPkg.name}
                            </div>
                            <div className="text-[10px] text-stone-400">
                              {formatMoney(item.purchase_price, settings, lang, {
                                unitCost: true,
                              })}{" "}
                              / {u}
                            </div>
                          </div>
                        )}
                      </div>

                      <button
                        type="button"
                        onClick={() => removeLine(line.key)}
                        disabled={lines.length <= 1}
                        aria-label={t("wh.deleteBtn")}
                        className="grid h-9 w-9 place-items-center rounded-lg border border-stone-200 bg-white text-stone-500 hover:bg-red-50 hover:text-red-700 disabled:opacity-40"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  );
                })}
              </div>

              <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
                <button
                  type="button"
                  onClick={addLine}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-stone-300 bg-white px-3 py-2 text-xs font-semibold text-stone-700 hover:bg-stone-100"
                >
                  <Plus className="h-3.5 w-3.5" />
                  {t("rcv.addLine")}
                </button>

                <div className="flex items-center gap-4">
                  <div className="text-sm">
                    <span className="text-stone-500">{t("wo.totalLoss")}: </span>
                    <strong className="text-base text-red-700">
                      {formatMoney(totalLoss, settings, lang)}
                    </strong>
                  </div>
                  <button
                    type="submit"
                    disabled={createWriteoffs.isPending}
                    className="rounded-lg bg-red-700 px-4 py-2 text-xs font-semibold text-white hover:bg-red-800 disabled:opacity-50"
                  >
                    {t("wo.submit")}
                  </button>
                </div>
              </div>
            </form>
          )}
        </div>
      </div>

      {/* Write-off History */}
      <div className="overflow-hidden rounded-xl border border-stone-200 bg-white shadow-xs">
        <div className="border-b border-stone-200 px-5 py-3.5">
          <h3 className="text-sm font-semibold text-stone-900">
            {t("wo.historyTitle")}
          </h3>
        </div>
        {writeoffs.length === 0 ? (
          <div className="p-5 text-sm text-stone-500">{t("wo.historyEmpty")}</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-sm">
              <thead>
                <tr className="border-b border-stone-200 bg-stone-50/80 text-xs">
                  <SortableTh
                    label={t("rcv.colDate")}
                    field="occurred_at"
                    sortBy={sortBy}
                    sortDir={sortDir}
                    onSort={handleSort}
                  />
                  <SortableTh
                    label={t("rcv.colItem")}
                    field="item_name"
                    sortBy={sortBy}
                    sortDir={sortDir}
                    onSort={handleSort}
                  />
                  <SortableTh
                    label={t("rcv.colQty")}
                    field="quantity_delta"
                    sortBy={sortBy}
                    sortDir={sortDir}
                    onSort={handleSort}
                    align="right"
                  />
                  <SortableTh
                    label={t("rcv.colUnitCost")}
                    field="unit_cost"
                    sortBy={sortBy}
                    sortDir={sortDir}
                    onSort={handleSort}
                    align="right"
                  />
                  <SortableTh
                    label={t("wo.estLoss")}
                    field="total_cost"
                    sortBy={sortBy}
                    sortDir={sortDir}
                    onSort={handleSort}
                    align="right"
                  />
                  <th className="px-4 py-3 text-left text-xs font-semibold text-stone-500">
                    {t("wo.reason")}
                  </th>
                  <th className="px-4 py-3 text-right"></th>
                </tr>
              </thead>
              <tbody className="divide-y divide-stone-100">
                {writeoffs.map((m) => (
                  <tr
                    key={m.id}
                    className={`hover:bg-espresso-50/40 ${
                      m.is_reversed ? "opacity-50" : ""
                    }`}
                  >
                    <td className="px-4 py-3 whitespace-nowrap text-xs text-stone-600">
                      {formatDateTime(m.occurred_at, lang)}
                    </td>
                    <td className="px-4 py-3 font-medium text-stone-900">
                      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                        <span>{m.item_name}</span>
                        {m.is_reversed && (
                          <span className="rounded-full bg-red-50 px-2 py-0.5 text-[11px] font-semibold text-red-700">
                            {t("rcv.reversedBadge")}
                            {m.reversed_at ? ` · ${formatDateTime(m.reversed_at, lang)}` : ""}
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="px-4 py-3 text-right whitespace-nowrap text-red-700">
                      <div>
                        {formatNumber(m.quantity_delta, lang)}{" "}
                        {unitLabel(m.item_unit)}
                      </div>
                      {m.package_name_snapshot && m.package_quantity != null && (
                        <div className="text-[11px] text-stone-500">
                          {formatNumber(m.package_quantity, lang)} ×{" "}
                          {m.package_name_snapshot}
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-3 text-right whitespace-nowrap">
                      {m.package_name_snapshot && m.package_size_snapshot != null ? (
                        <>
                          <div className="font-medium text-stone-900">
                            {formatMoney(
                              m.unit_cost * m.package_size_snapshot,
                              settings,
                              lang,
                            )}{" "}
                            <span className="text-xs font-normal text-stone-500">
                              / {m.package_name_snapshot}
                            </span>
                          </div>
                          <div className="text-[11px] text-stone-400">
                            {formatMoney(m.unit_cost, settings, lang, { unitCost: true })} /{" "}
                            {unitLabel(m.item_unit)}
                          </div>
                        </>
                      ) : (
                        <span>
                          {formatMoney(m.unit_cost, settings, lang, { unitCost: true })}
                          <span className="ml-1 text-xs text-stone-400">
                            / {unitLabel(m.item_unit)}
                          </span>
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3 text-right whitespace-nowrap font-semibold text-red-700">
                      {formatMoney(m.total_cost, settings, lang)}
                    </td>
                    <td className="px-4 py-3 text-xs text-stone-500">
                      {m.reason || "—"}
                    </td>
                    <td className="px-4 py-3 text-right whitespace-nowrap">
                      {!m.is_reversed && (
                        <button
                          type="button"
                          onClick={() => setReverseTarget(m)}
                          disabled={reverseMovement.isPending}
                          className="inline-flex items-center gap-1 rounded-md border border-stone-300 bg-white px-2.5 py-1 text-xs font-semibold text-stone-700 hover:bg-stone-100"
                        >
                          <RotateCcw className="h-3 w-3" />
                          {t("rcv.reverseBtn")}
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {pagedWriteoffs && (
          <PaginationBar
            page={pagedWriteoffs.page}
            pageSize={pagedWriteoffs.page_size}
            total={pagedWriteoffs.total}
            totalPages={pagedWriteoffs.total_pages}
            isFetching={isFetching}
            onPageChange={setPage}
            onPageSizeChange={(sz) => {
              setPageSize(sz);
              setPage(1);
            }}
          />
        )}
      </div>

      <ConfirmModal
        open={Boolean(reverseTarget)}
        title={t("confirm.reverseWriteoff.title")}
        subject={
          reverseTarget
            ? `${reverseTarget.item_name} · ${formatNumber(reverseTarget.quantity_delta, lang)} ${unitLabel(reverseTarget.item_unit)} · ${formatMoney(reverseTarget.total_cost, settings, lang)} · ${formatDateTime(reverseTarget.occurred_at, lang)}`
            : undefined
        }
        details={[
          t("confirm.reverseWriteoff.d1"),
          t("confirm.reverseWriteoff.d2"),
          t("confirm.reverseWriteoff.d3"),
          t("confirm.reverseWriteoff.d4"),
        ]}
        warningNote={t("confirm.oneWayReverseNote")}
        confirmLabel={t("rcv.reverseBtn")}
        variant="warning"
        icon="reverse"
        isPending={reverseMovement.isPending}
        onConfirm={handleConfirmReverse}
        onClose={() => setReverseTarget(null)}
      />
    </div>
  );
}
