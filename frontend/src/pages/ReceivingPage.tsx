import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { Plus, Trash2, RotateCcw } from "lucide-react";
import {
  useAppSettings,
  useCreatePackage,
  useCreateReceipts,
  useItems,
  useMovementsPaged,
  useReverseMovement,
  useSuppliers,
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
import { SupplierSelectWithCreate } from "../components/SupplierSelectWithCreate";
import { PaginationBar, SortableTh } from "../components/TableControls";
import { toggleSort } from "../lib/table";
import type { SortDir, StockMovement, StockReceiptLineInput } from "../types/api";

interface ReceiptDraftLine {
  key: number;
  item_id: string;
  package_id: string;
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
  const { data: suppliers } = useSuppliers();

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
  const createPackage = useCreatePackage();
  const reverseMovement = useReverseMovement();
  const pushToast = useUiStore((s) => s.pushToast);
  const pendingReceiveItemId = useUiStore((s) => s.pendingReceiveItemId);
  const setPendingReceiveItemId = useUiStore((s) => s.setPendingReceiveItemId);

  // Quick-add package inline state per line key
  const [quickPkgLineKey, setQuickPkgLineKey] = useState<number | null>(null);
  const quickPkgLineKeyRef = useRef<number | null>(null);
  useEffect(() => {
    quickPkgLineKeyRef.current = quickPkgLineKey;
  }, [quickPkgLineKey]);
  const [quickPkgName, setQuickPkgName] = useState("");
  const [quickPkgSize, setQuickPkgSize] = useState("");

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
  const [supplierId, setSupplierId] = useState("");
  const effectiveSupplierId = useMemo(() => {
    if (!supplierId) return "";
    if (!suppliers) return supplierId;
    return suppliers.some((s) => String(s.id) === supplierId) ? supplierId : "";
  }, [supplierId, suppliers]);
  const [comment, setComment] = useState("");
  const [rawLines, setRawLines] = useState<ReceiptDraftLine[]>(() => [
    {
      key: lineSeq++,
      item_id: pendingReceiveItemId != null ? String(pendingReceiveItemId) : "",
      package_id: "",
      quantity: "",
      mode: "total",
      amount: "",
      sale_price: "",
    },
  ]);

  // Clear one-shot navigation handoff in Zustand after consuming it
  useEffect(() => {
    if (pendingReceiveItemId != null) {
      setPendingReceiveItemId(null);
    }
  }, [pendingReceiveItemId, setPendingReceiveItemId]);

  const defaultItemId = stockItems[0] ? String(stockItems[0].id) : "";
  const lines = useMemo(
    () =>
      rawLines.map((l) =>
        l.item_id || !defaultItemId ? l : { ...l, item_id: defaultItemId },
      ),
    [rawLines, defaultItemId],
  );

  const batchTotal = useMemo(() => {
    let sum = 0;
    for (const line of lines) {
      const qty = Number(line.quantity);
      const amt = line.amount === "" ? null : Number(line.amount);
      const item = itemById.get(Number(line.item_id));
      const pkg =
        item && line.package_id
          ? item.packages.find((p) => String(p.id) === line.package_id)
          : undefined;
      const baseQty = pkg ? qty * pkg.quantity_in_base : qty;
      if (qty > 0 && amt !== null && amt >= 0) {
        sum += line.mode === "total" ? amt : amt * qty;
      } else if (baseQty > 0 && item) {
        sum += baseQty * item.purchase_price;
      }
    }
    return sum;
  }, [lines, itemById]);

  const addLine = () => {
    setRawLines((prev) => [
      ...prev,
      {
        key: lineSeq++,
        item_id: defaultItemId,
        package_id: "",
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
    if (field === "item_id" && quickPkgLineKey === key) {
      setQuickPkgLineKey(null);
      setQuickPkgName("");
      setQuickPkgSize("");
    }
    setRawLines((prev) =>
      prev.map((l) => {
        if (l.key !== key) return l;
        const base = { ...l, item_id: l.item_id || defaultItemId, [field]: value };
        if (field === "item_id") {
          base.package_id = "";
          base.sale_price = "";
        }
        return base;
      }),
    );
  };

  const handleQuickCreatePackage = async (lineKey: number, itemIdNum: number) => {
    const cleaned = quickPkgName.trim();
    const sizeNum = Number(quickPkgSize);
    if (!cleaned) {
      pushToast(t("val.nonEmptyName"), "error");
      return;
    }
    if (!Number.isFinite(sizeNum) || sizeNum <= 0) {
      pushToast(t("val.positiveQty"), "error");
      return;
    }
    try {
      const created = await createPackage.mutateAsync({
        item_id: itemIdNum,
        name: cleaned,
        quantity_in_base: sizeNum,
      });
      // Guard against item switch while mutation was in flight
      setRawLines((prev) =>
        prev.map((l) => {
          if (l.key !== lineKey) return l;
          const curItemId = l.item_id || defaultItemId;
          if (Number(curItemId) !== itemIdNum) return l;
          return { ...l, item_id: curItemId, package_id: String(created.id) };
        }),
      );
      if (quickPkgLineKeyRef.current === lineKey) {
        setQuickPkgLineKey(null);
        setQuickPkgName("");
        setQuickPkgSize("");
      }
      pushToast(t("toast.saved"), "success");
    } catch (err) {
      pushToast(
        localizeErrorMessage(err instanceof Error ? err.message : String(err), lang),
        "error",
      );
    }
  };

  const removeLine = (key: number) => {
    if (quickPkgLineKey === key) {
      setQuickPkgLineKey(null);
      setQuickPkgName("");
      setQuickPkgSize("");
    }
    setRawLines((prev) => (prev.length > 1 ? prev.filter((l) => l.key !== key) : prev));
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (submittingRef.current) return;
    const payloadLines: StockReceiptLineInput[] = [];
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
      const entry: StockReceiptLineInput = {
        item_id: itemId,
        quantity: qty,
        package_id: validPkg ? validPkg.id : undefined,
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

    const cleanedComment = comment.trim();
    if (cleanedComment.length > 255) {
      pushToast(t("val.commentTooLong"), "error");
      return;
    }

    submittingRef.current = true;
    try {
      const isoOccurredAt = dateTouched
        ? localDateTimeInputToIso(occurredAt)
        : null;
      await createReceipts.mutateAsync({
        occurred_at: isoOccurredAt,
        supplier_id: effectiveSupplierId ? Number(effectiveSupplierId) : null,
        comment: cleanedComment,
        lines: payloadLines,
      });
      setOccurredAt(currentLocalDateTimeInput());
      setDateTouched(false);
      setSupplierId("");
      setComment("");
      setRawLines([
        {
          key: lineSeq++,
          item_id: defaultItemId,
          package_id: "",
          quantity: "",
          mode: "total",
          amount: "",
          sale_price: "",
        },
      ]);
      pushToast(t("toast.receiptDone"), "success");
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
                    onChange={(e) => {
                      setOccurredAt(e.target.value);
                      setDateTouched(true);
                    }}
                    className="h-9 w-full rounded-lg border border-stone-300 bg-white px-3 text-sm focus:border-espresso-700 focus:outline-none"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs font-semibold text-stone-600">
                    {t("rcv.supplier")}
                  </label>
                  <SupplierSelectWithCreate
                    value={effectiveSupplierId}
                    onChange={setSupplierId}
                  />
                </div>
              </div>

              <div>
                <div className="mb-1 flex items-center justify-between">
                  <label className="block text-xs font-semibold text-stone-600">
                    {t("rcv.comment")}
                  </label>
                  <span
                    className={`text-[11px] ${
                      comment.length >= 255 ? "font-semibold text-amber-700" : "text-stone-400"
                    }`}
                  >
                    {comment.length} / 255
                  </span>
                </div>
                <input
                  maxLength={255}
                  value={comment}
                  onChange={(e) => setComment(e.target.value)}
                  placeholder={t("rcv.commentPlaceholder")}
                  className="h-9 w-full rounded-lg border border-stone-300 bg-white px-3 text-sm focus:border-espresso-700 focus:outline-none"
                />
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
                  const amt = line.amount === "" ? null : Number(line.amount);
                  const hasCalc = qty > 0 && amt !== null && amt >= 0;
                  const calcTotal = hasCalc
                    ? line.mode === "total"
                      ? amt
                      : amt * qty
                    : null;
                  const calcUnit =
                    hasCalc && calcTotal !== null && baseQty > 0
                      ? calcTotal / baseQty
                      : null;

                  return (
                    <div
                      key={line.key}
                      className="rounded-lg border border-stone-200 bg-stone-50/70 p-3"
                    >
                      <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-[1.6fr_1.3fr_95px_120px_110px_105px_36px] lg:items-end">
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
                          <div className="mb-1 flex items-center justify-between">
                            <label className="block text-[11px] font-semibold text-stone-600">
                              {t("pkg.unitOrPack")}
                            </label>
                            {item && (
                              <button
                                type="button"
                                onClick={() => {
                                  if (quickPkgLineKey === line.key) {
                                    setQuickPkgLineKey(null);
                                  } else {
                                    setQuickPkgLineKey(line.key);
                                    setQuickPkgName("");
                                    setQuickPkgSize("");
                                  }
                                }}
                                className="text-[11px] font-semibold text-espresso-700 hover:underline"
                              >
                                {t("pkg.quickAdd")}
                              </button>
                            )}
                          </div>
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
                            <option value="unit">
                              {selectedPkg ? t("pkg.perPack") : t("rcv.modeUnit")}
                            </option>
                          </select>
                        </div>

                        <div>
                          <label className="mb-1 block text-[11px] font-semibold text-stone-600">
                            {t("rcv.amount")} ({sym})
                          </label>
                          <DecimalInput
                            value={line.amount}
                            onValueChange={(val) =>
                              updateLine(line.key, "amount", val)
                            }
                            className="h-9 w-full rounded-lg border border-stone-300 bg-white px-2.5 text-sm focus:border-espresso-700 focus:outline-none"
                          />
                        </div>

                        <div>
                          <label className="mb-1 block text-[11px] font-semibold text-stone-600">
                            {t("rcv.newSalePrice")}
                          </label>
                          <DecimalInput
                            placeholder="—"
                            value={line.sale_price}
                            onValueChange={(val) =>
                              updateLine(line.key, "sale_price", val)
                            }
                            className="h-9 w-full rounded-lg border border-stone-300 bg-white px-2.5 text-sm focus:border-espresso-700 focus:outline-none"
                          />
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

                      {quickPkgLineKey === line.key && item && (
                        <div className="mt-2.5 flex flex-wrap items-center gap-2 rounded-lg border border-espresso-200 bg-white p-2.5">
                          <input
                            value={quickPkgName}
                            onChange={(e) => setQuickPkgName(e.target.value)}
                            onKeyDown={(e) => {
                              if (e.key === "Enter") {
                                e.preventDefault();
                                handleQuickCreatePackage(line.key, item.id);
                              }
                            }}
                            placeholder={t("pkg.namePlaceholder")}
                            className="h-8 min-w-[160px] flex-1 rounded-md border border-stone-300 px-2.5 text-xs focus:border-espresso-700 focus:outline-none"
                          />
                          <DecimalInput
                            value={quickPkgSize}
                            onValueChange={setQuickPkgSize}
                            onKeyDown={(e) => {
                              if (e.key === "Enter") {
                                e.preventDefault();
                                handleQuickCreatePackage(line.key, item.id);
                              }
                            }}
                            placeholder={`${t("pkg.size")} (${u})`}
                            className="h-8 w-36 rounded-md border border-stone-300 px-2.5 text-xs focus:border-espresso-700 focus:outline-none"
                          />
                          <button
                            type="button"
                            onClick={() => handleQuickCreatePackage(line.key, item.id)}
                            disabled={createPackage.isPending}
                            className="h-8 rounded-md bg-espresso-700 px-3 text-xs font-semibold text-white hover:bg-espresso-800 disabled:opacity-50"
                          >
                            {t("common.add")}
                          </button>
                          <button
                            type="button"
                            onClick={() => setQuickPkgLineKey(null)}
                            className="h-8 rounded-md border border-stone-300 px-2.5 text-xs text-stone-600 hover:bg-stone-100"
                          >
                            {t("common.cancel")}
                          </button>
                        </div>
                      )}

                      <div className="mt-2 flex flex-wrap items-start justify-between gap-2 text-xs text-stone-500">
                        <div>
                          {item && selectedPkg ? (
                            <>
                              <span className="font-medium text-stone-700">
                                {t("rcv.prevPrice")}:{" "}
                                {formatMoney(
                                  item.purchase_price * selectedPkg.quantity_in_base,
                                  settings,
                                  lang,
                                )}{" "}
                                / {selectedPkg.name}
                              </span>
                              <span className="ml-1.5 text-[11px] text-stone-400">
                                ({formatMoney(item.purchase_price, settings, lang, { unitCost: true })} / {u})
                              </span>
                            </>
                          ) : item ? (
                            <span>
                              {t("rcv.prevPrice")}:{" "}
                              {formatMoney(item.purchase_price, settings, lang, { unitCost: true })} / {u}
                            </span>
                          ) : null}
                          {selectedPkg && qty > 0 && (
                            <span className="ml-2 font-medium text-espresso-700">
                              = {formatNumber(baseQty, lang)} {u}
                            </span>
                          )}
                        </div>
                        {calcUnit !== null && calcTotal !== null && (
                          <div className="text-right">
                            {selectedPkg ? (
                              <>
                                <div className="font-semibold text-espresso-800">
                                  {t("rcv.calcUnit")}:{" "}
                                  {formatMoney(
                                    calcUnit * selectedPkg.quantity_in_base,
                                    settings,
                                    lang,
                                  )}{" "}
                                  / {selectedPkg.name} · {formatMoney(calcTotal, settings, lang)}
                                </div>
                                <div className="text-[11px] text-stone-400">
                                  {formatMoney(calcUnit, settings, lang, { unitCost: true })} / {u}
                                </div>
                              </>
                            ) : (
                              <span className="font-semibold text-espresso-800">
                                {t("rcv.calcUnit")}:{" "}
                                {formatMoney(calcUnit, settings, lang, { unitCost: true })}{" "}
                                / {u} · {formatMoney(calcTotal, settings, lang)}
                              </span>
                            )}
                          </div>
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
                    label={t("rcv.colSupplier")}
                    field="supplier_name"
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
                            ? m.reference_type === "manual_edit"
                              ? { cls: "bg-indigo-50 text-indigo-800", label: t("rcv.typeManualEdit") }
                              : { cls: "bg-purple-50 text-purple-800", label: t("rcv.typeAdjust") }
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
                        <div className="flex flex-col items-start gap-1">
                          <span
                            className={`inline-flex rounded-full px-2.5 py-0.5 text-xs font-semibold ${typeStyle.cls}`}
                          >
                            {typeStyle.label}
                          </span>
                          {m.is_reversed && (
                            <span className="inline-flex rounded-full bg-red-50 px-2 py-0.5 text-[11px] font-semibold text-red-700">
                              {t("rcv.reversedBadge")}
                              {m.reversed_at ? ` · ${formatDateTime(m.reversed_at, lang)}` : ""}
                            </span>
                          )}
                        </div>
                      </td>
                      <td className="px-4 py-3 font-medium text-stone-900">
                        {m.item_name}
                      </td>
                      <td className="px-4 py-3 text-xs text-stone-600">
                        {m.supplier_name || "—"}
                      </td>
                      <td className="px-4 py-3 text-right whitespace-nowrap">
                        <div>
                          {m.quantity_delta >= 0 ? "+" : ""}
                          {formatNumber(m.quantity_delta, lang)}{" "}
                          {unitLabel(m.item_unit)}
                        </div>
                        {m.package_name_snapshot && m.package_quantity != null && (
                          <div className="text-[11px] text-espresso-700">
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
                      <td className="px-4 py-3 text-right whitespace-nowrap font-medium">
                        {formatMoney(m.total_cost, settings, lang)}
                      </td>
                      <td className="max-w-xs px-4 py-3 text-xs break-words text-stone-500">
                        {m.reason || "—"}
                      </td>
                      <td className="px-4 py-3 text-right whitespace-nowrap">
                        {!m.is_reversed &&
                          (m.movement_type === "receipt" ||
                            (m.movement_type === "inventory_adjust" &&
                              m.reference_type === "manual_edit")) && (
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

      <ConfirmModal
        open={Boolean(reverseTarget)}
        title={
          reverseTarget?.movement_type === "inventory_adjust"
            ? t("confirm.reverseManualEdit.title")
            : t("confirm.reverseReceipt.title")
        }
        subject={
          reverseTarget
            ? `${reverseTarget.item_name} · ${reverseTarget.quantity_delta >= 0 ? "+" : ""}${formatNumber(reverseTarget.quantity_delta, lang)} ${unitLabel(reverseTarget.item_unit)} · ${formatMoney(reverseTarget.total_cost, settings, lang)} · ${formatDateTime(reverseTarget.occurred_at, lang)}`
            : undefined
        }
        details={
          reverseTarget?.movement_type === "inventory_adjust"
            ? [
                t("confirm.reverseManualEdit.d1"),
                t("confirm.reverseManualEdit.d2"),
                t("confirm.reverseManualEdit.d3"),
              ]
            : [
                t("confirm.reverseReceipt.d1"),
                t("confirm.reverseReceipt.d2"),
                t("confirm.reverseReceipt.d3"),
                t("confirm.reverseReceipt.d4"),
              ]
        }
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
