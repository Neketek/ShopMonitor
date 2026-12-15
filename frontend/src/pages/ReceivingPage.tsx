import { useEffect, useMemo, useState, type FormEvent } from "react";
import { Plus, Trash2, RotateCcw } from "lucide-react";
import {
  useAppSettings,
  useCreateReceipts,
  useItems,
  useMovementsPaged,
  useReverseMovement,
} from "../lib/queries";
import {
  currentLocalDateTimeInput,
  formatDateTime,
  formatMoney,
  formatNumber,
} from "../lib/format";
import { useT } from "../lib/i18n";
import { useUiStore } from "../store/uiStore";
import { PaginationBar, SortableTh, toggleSort } from "../components/TableControls";
import type { SortDir, StockReceiptLineInput } from "../types/api";

interface ReceiptDraftLine {
  key: number;
  item_id: string;
  quantity: string;
  mode: "total" | "unit";
  amount: string;
  sale_price: string;
}

let lineSeq = 1;

export function ReceivingPage() {
  const { t, unitLabel, lang } = useT();
  const { data: settings } = useAppSettings();
  const { data: items = [] } = useItems();

  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [sortBy, setSortBy] = useState("occurred_at");
  const [sortDir, setSortDir] = useState<SortDir>("desc");

  const { data: pagedMovements, isFetching } = useMovementsPaged({
    page,
    page_size: pageSize,
    sort_by: sortBy,
    sort_dir: sortDir,
  });
  const movements = pagedMovements?.items ?? [];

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

  const createReceipts = useCreateReceipts();
  const reverseMovement = useReverseMovement();
  const pushToast = useUiStore((s) => s.pushToast);
  const pendingReceiveItemId = useUiStore((s) => s.pendingReceiveItemId);
  const setPendingReceiveItemId = useUiStore((s) => s.setPendingReceiveItemId);

  const stockItems = useMemo(
    () => items.filter((i) => i.is_active && i.track_stock),
    [items],
  );
  const itemById = useMemo(
    () => new Map(stockItems.map((i) => [i.id, i])),
    [stockItems],
  );

  const [occurredAt, setOccurredAt] = useState(currentLocalDateTimeInput);
  const [note, setNote] = useState("");
  const [lines, setLines] = useState<ReceiptDraftLine[]>([]);

  // Initialize default or pre-selected line
  useEffect(() => {
    if (stockItems.length === 0) return;

    if (pendingReceiveItemId != null) {
      setLines([
        {
          key: lineSeq++,
          item_id: String(pendingReceiveItemId),
          quantity: "",
          mode: "total",
          amount: "",
          sale_price: "",
        },
      ]);
      setPendingReceiveItemId(null);
      return;
    }

    if (lines.length === 0) {
      setLines([
        {
          key: lineSeq++,
          item_id: String(stockItems[0].id),
          quantity: "",
          mode: "total",
          amount: "",
          sale_price: "",
        },
      ]);
    }
  }, [stockItems, pendingReceiveItemId, setPendingReceiveItemId, lines.length]);

  const batchTotal = useMemo(() => {
    let sum = 0;
    for (const line of lines) {
      const qty = Number(line.quantity);
      const amt = line.amount === "" ? null : Number(line.amount);
      if (qty > 0 && amt !== null && amt >= 0) {
        sum += line.mode === "total" ? amt : amt * qty;
      } else if (qty > 0) {
        const item = itemById.get(Number(line.item_id));
        if (item) sum += qty * item.purchase_price;
      }
    }
    return sum;
  }, [lines, itemById]);

  const addLine = () => {
    setLines((prev) => [
      ...prev,
      {
        key: lineSeq++,
        item_id: stockItems[0] ? String(stockItems[0].id) : "",
        quantity: "",
        mode: "total",
        amount: "",
        sale_price: "",
      },
    ]);
  };

  const updateLine = <K extends keyof ReceiptDraftLine>(
    key: number,
    field: K,
    value: ReceiptDraftLine[K],
  ) => {
    setLines((prev) =>
      prev.map((l) => (l.key === key ? { ...l, [field]: value } : l)),
    );
  };

  const removeLine = (key: number) => {
    setLines((prev) => (prev.length > 1 ? prev.filter((l) => l.key !== key) : prev));
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    const payloadLines: StockReceiptLineInput[] = [];
    for (const l of lines) {
      const itemId = Number(l.item_id);
      const qty = Number(l.quantity);
      if (!(itemId > 0) || !Number.isFinite(qty) || qty <= 0) {
        pushToast(t("val.positiveQty"), "error");
        return;
      }
      const entry: StockReceiptLineInput = {
        item_id: itemId,
        quantity: qty,
      };
      if (l.amount.trim() !== "") {
        const amt = Number(l.amount);
        if (!Number.isFinite(amt) || amt < 0) {
          pushToast(t("val.nonNegativeAmount"), "error");
          return;
        }
        if (l.mode === "total") entry.total_cost = amt;
        else entry.unit_cost = amt;
      }
      if (l.sale_price.trim() !== "") {
        const sp = Number(l.sale_price);
        if (!Number.isFinite(sp) || sp < 0) {
          pushToast(t("val.nonNegativeAmount"), "error");
          return;
        }
        entry.sale_price = sp;
      }
      payloadLines.push(entry);
    }

    try {
      await createReceipts.mutateAsync({
        occurred_at: occurredAt ? new Date(occurredAt).toISOString() : null,
        note: note.trim(),
        lines: payloadLines,
      });
      setOccurredAt(currentLocalDateTimeInput());
      setNote("");
      setLines(
        stockItems[0]
          ? [
              {
                key: lineSeq++,
                item_id: String(stockItems[0].id),
                quantity: "",
                mode: "total",
                amount: "",
                sale_price: "",
              },
            ]
          : [],
      );
      pushToast(t("toast.receiptDone"), "success");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
    }
  };

  const handleReverse = async (id: number) => {
    if (!window.confirm(t("rcv.confirmReverse"))) return;
    try {
      await reverseMovement.mutateAsync(id);
      pushToast(t("toast.reversed"), "success");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
    }
  };

  const sym = settings?.currency_symbol || "$";

  return (
    <div className="space-y-5">
      {/* Delivery form */}
      <div className="rounded-xl border border-stone-200 bg-white shadow-xs">
        <div className="border-b border-stone-200 px-5 py-4">
          <h2 className="text-sm font-semibold text-stone-900">
            {t("rcv.formTitle")}
          </h2>
          <p className="mt-0.5 text-xs text-stone-500">{t("rcv.ruleHint")}</p>
        </div>

        <div className="p-5">
          {stockItems.length === 0 ? (
            <p className="text-sm text-stone-500">{t("rcv.noItemsHint")}</p>
          ) : (
            <form noValidate onSubmit={handleSubmit} className="space-y-4">
              <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-xs font-semibold text-stone-600">
                    {t("rcv.date")}
                  </label>
                  <input
                    type="datetime-local"
                    value={occurredAt}
                    onChange={(e) => setOccurredAt(e.target.value)}
                    className="h-9 w-full rounded-lg border border-stone-300 bg-white px-3 text-sm focus:border-espresso-700 focus:outline-none"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs font-semibold text-stone-600">
                    {t("rcv.note")}
                  </label>
                  <input
                    value={note}
                    onChange={(e) => setNote(e.target.value)}
                    placeholder={t("rcv.notePlaceholder")}
                    className="h-9 w-full rounded-lg border border-stone-300 bg-white px-3 text-sm focus:border-espresso-700 focus:outline-none"
                  />
                </div>
              </div>

              <div className="space-y-2.5">
                {lines.map((line) => {
                  const item = itemById.get(Number(line.item_id));
                  const u = item ? unitLabel(item.unit) : "";
                  const qty = Number(line.quantity);
                  const amt = line.amount === "" ? null : Number(line.amount);
                  const hasCalc = qty > 0 && amt !== null && amt >= 0;
                  const calcTotal = hasCalc
                    ? line.mode === "total"
                      ? amt
                      : amt * qty
                    : null;
                  const calcUnit = hasCalc
                    ? line.mode === "total"
                      ? amt / qty
                      : amt
                    : null;

                  return (
                    <div
                      key={line.key}
                      className="rounded-lg border border-stone-200 bg-stone-50/70 p-3"
                    >
                      <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-[2fr_105px_120px_115px_110px_36px] lg:items-end">
                        <div>
                          <label className="mb-1 block text-[11px] font-semibold text-stone-600">
                            {t("rcv.item")}
                          </label>
                          <select
                            value={line.item_id}
                            onChange={(e) =>
                              updateLine(line.key, "item_id", e.target.value)
                            }
                            className="h-9 w-full rounded-lg border border-stone-300 bg-white px-2.5 text-sm focus:border-espresso-700 focus:outline-none"
                          >
                            {stockItems.map((i) => (
                              <option key={i.id} value={i.id}>
                                {i.name} ({unitLabel(i.unit)})
                              </option>
                            ))}
                          </select>
                        </div>

                        <div>
                          <label className="mb-1 block text-[11px] font-semibold text-stone-600">
                            {t("rcv.qty")} {u ? `(${u})` : ""}
                          </label>
                          <input
                            type="number"
                            step="any"
                            min="0.0001"
                            required
                            value={line.quantity}
                            onChange={(e) =>
                              updateLine(line.key, "quantity", e.target.value)
                            }
                            className="h-9 w-full rounded-lg border border-stone-300 bg-white px-2.5 text-sm focus:border-espresso-700 focus:outline-none"
                          />
                        </div>

                        <div>
                          <label className="mb-1 block text-[11px] font-semibold text-stone-600">
                            {t("rcv.priceMode")}
                          </label>
                          <select
                            value={line.mode}
                            onChange={(e) =>
                              updateLine(
                                line.key,
                                "mode",
                                e.target.value as "total" | "unit",
                              )
                            }
                            className="h-9 w-full rounded-lg border border-stone-300 bg-white px-2 text-sm focus:border-espresso-700 focus:outline-none"
                          >
                            <option value="total">{t("rcv.modeTotal")}</option>
                            <option value="unit">{t("rcv.modeUnit")}</option>
                          </select>
                        </div>

                        <div>
                          <label className="mb-1 block text-[11px] font-semibold text-stone-600">
                            {t("rcv.amount")} ({sym})
                          </label>
                          <input
                            type="number"
                            step="any"
                            min="0"
                            value={line.amount}
                            onChange={(e) =>
                              updateLine(line.key, "amount", e.target.value)
                            }
                            className="h-9 w-full rounded-lg border border-stone-300 bg-white px-2.5 text-sm focus:border-espresso-700 focus:outline-none"
                          />
                        </div>

                        <div>
                          <label className="mb-1 block text-[11px] font-semibold text-stone-600">
                            {t("rcv.newSalePrice")}
                          </label>
                          <input
                            type="number"
                            step="any"
                            min="0"
                            placeholder="—"
                            value={line.sale_price}
                            onChange={(e) =>
                              updateLine(line.key, "sale_price", e.target.value)
                            }
                            className="h-9 w-full rounded-lg border border-stone-300 bg-white px-2.5 text-sm focus:border-espresso-700 focus:outline-none"
                          />
                        </div>

                        <button
                          type="button"
                          onClick={() => removeLine(line.key)}
                          disabled={lines.length <= 1}
                          aria-label="Remove line"
                          className="grid h-9 w-9 place-items-center rounded-lg border border-stone-200 bg-white text-stone-500 hover:bg-red-50 hover:text-red-700 disabled:opacity-40"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>

                      <div className="mt-2 flex flex-wrap justify-between gap-2 text-xs text-stone-500">
                        <span>
                          {item
                            ? `${t("rcv.prevPrice")}: ${formatMoney(item.purchase_price, settings, lang, { unitCost: true })} / ${u}`
                            : ""}
                        </span>
                        {calcUnit !== null && calcTotal !== null && (
                          <span className="font-semibold text-espresso-800">
                            {t("rcv.calcUnit")}:{" "}
                            {formatMoney(calcUnit, settings, lang, { unitCost: true })}{" "}
                            / {u} · {formatMoney(calcTotal, settings, lang)}
                          </span>
                        )}
                      </div>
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
                    <span className="text-stone-500">{t("rcv.totalBatch")}: </span>
                    <strong className="text-base text-stone-900">
                      {formatMoney(batchTotal, settings, lang)}
                    </strong>
                  </div>
                  <button
                    type="submit"
                    disabled={createReceipts.isPending}
                    className="rounded-lg bg-espresso-700 px-4 py-2 text-xs font-semibold text-white hover:bg-espresso-800 disabled:opacity-50"
                  >
                    {t("rcv.submit")}
                  </button>
                </div>
              </div>
            </form>
          )}
        </div>
      </div>

      {/* History */}
      <div className="overflow-hidden rounded-xl border border-stone-200 bg-white shadow-xs">
        <div className="border-b border-stone-200 px-5 py-3.5">
          <h3 className="text-sm font-semibold text-stone-900">
            {t("rcv.historyTitle")}
          </h3>
        </div>
        {movements.length === 0 ? (
          <div className="p-5 text-sm text-stone-500">{t("dash.noMovements")}</div>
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
                    label={t("rcv.colType")}
                    field="movement_type"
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
                    label={t("rcv.colTotal")}
                    field="total_cost"
                    sortBy={sortBy}
                    sortDir={sortDir}
                    onSort={handleSort}
                    align="right"
                  />
                  <th className="px-4 py-3 text-left text-xs font-semibold text-stone-500">
                    {t("rcv.colReason")}
                  </th>
                  <th className="px-4 py-3 text-right"></th>
                </tr>
              </thead>
              <tbody className="divide-y divide-stone-100">
                {movements.map((m) => {
                  const typeStyle =
                    m.movement_type === "receipt"
                      ? { cls: "bg-emerald-50 text-emerald-700", label: t("rcv.typeReceipt") }
                      : m.movement_type === "sale"
                        ? { cls: "bg-sky-50 text-sky-800", label: t("rcv.typeSale") }
                        : m.movement_type === "writeoff"
                          ? { cls: "bg-amber-50 text-amber-800", label: t("rcv.typeWriteoff") }
                          : m.movement_type === "inventory_adjust"
                            ? { cls: "bg-purple-50 text-purple-800", label: t("rcv.typeAdjust") }
                            : { cls: "bg-red-50 text-red-700", label: t("rcv.typeReversal") };
                  return (
                    <tr
                      key={m.id}
                      className={`hover:bg-espresso-50/40 ${
                        m.is_reversed ? "opacity-50" : ""
                      }`}
                    >
                      <td className="px-4 py-3 whitespace-nowrap text-xs text-stone-600">
                        {formatDateTime(m.occurred_at, lang)}
                      </td>
                      <td className="px-4 py-3 whitespace-nowrap">
                        <span
                          className={`inline-flex rounded-full px-2.5 py-0.5 text-xs font-semibold ${typeStyle.cls}`}
                        >
                          {typeStyle.label}
                        </span>
                        {m.is_reversed && (
                          <span className="ml-1.5 rounded-full bg-stone-100 px-2 py-0.5 text-[11px] font-medium text-stone-500">
                            {t("rcv.reversedBadge")}
                          </span>
                        )}
                      </td>
                      <td className="px-4 py-3 font-medium text-stone-900">
                        {m.item_name}
                      </td>
                      <td className="px-4 py-3 text-right whitespace-nowrap">
                        {m.quantity_delta >= 0 ? "+" : ""}
                        {formatNumber(m.quantity_delta, lang)}{" "}
                        {unitLabel(m.item_unit)}
                      </td>
                      <td className="px-4 py-3 text-right whitespace-nowrap">
                        {formatMoney(m.unit_cost, settings, lang, { unitCost: true })}
                      </td>
                      <td className="px-4 py-3 text-right whitespace-nowrap font-medium">
                        {formatMoney(m.total_cost, settings, lang)}
                      </td>
                      <td className="px-4 py-3 text-xs text-stone-500">
                        {m.reason || "—"}
                      </td>
                      <td className="px-4 py-3 text-right whitespace-nowrap">
                        {m.movement_type === "receipt" && !m.is_reversed && (
                          <button
                            type="button"
                            onClick={() => handleReverse(m.id)}
                            disabled={reverseMovement.isPending}
                            className="inline-flex items-center gap-1 rounded-md border border-stone-300 bg-white px-2.5 py-1 text-xs font-semibold text-stone-700 hover:bg-stone-100"
                          >
                            <RotateCcw className="h-3 w-3" />
                            {t("rcv.reverseBtn")}
                          </button>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
        {pagedMovements && (
          <PaginationBar
            page={pagedMovements.page}
            pageSize={pagedMovements.page_size}
            total={pagedMovements.total}
            totalPages={pagedMovements.total_pages}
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
  );
}
