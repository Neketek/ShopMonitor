import { useMemo, useRef, useState, type FormEvent } from "react";
import { Pencil, Trash2, X } from "lucide-react";
import { api } from "../lib/api";
import {
  useAppSettings,
  useCreateExpense,
  useDailyRevenuesPaged,
  useDeleteDailyRevenue,
  useDeleteExpense,
  useExpensesPaged,
  useFinanceSummary,
  useUpdateDailyRevenue,
  useUpdateExpense,
  useUpsertDailyRevenue,
} from "../lib/queries";
import { formatMoney, formatNumber, safeFiniteNumber } from "../lib/format";
import { localizeErrorMessage } from "../lib/errors";
import { useT } from "../lib/i18n";
import { useUiStore } from "../store/uiStore";
import { ConfirmModal } from "../components/ConfirmModal";
import { DecimalInput } from "../components/DecimalInput";
import { PaginationBar, SortableTh } from "../components/TableControls";
import { toggleSort } from "../lib/table";
import type {
  DailyRevenue,
  ExpenseCategory,
  OperatingExpense,
  SortDir,
} from "../types/api";

type FinanceTab = "revenue" | "expenses";

function todayDateStr(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(
    d.getDate(),
  ).padStart(2, "0")}`;
}

function currentMonthStr(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

function isValidMonthStr(ym: string): boolean {
  const match = /^(\d{4})-(\d{2})$/.exec(ym);
  if (!match) return false;
  const y = Number(match[1]);
  const m = Number(match[2]);
  return y >= 1971 && y <= 2998 && m >= 1 && m <= 12;
}

function monthToBounds(ym: string): { from: string; to: string } {
  const safeYm = isValidMonthStr(ym) ? ym : currentMonthStr();
  const [yStr, mStr] = safeYm.split("-");
  const y = Number(yStr);
  const m = Number(mStr);
  const lastDay = new Date(y, m, 0).getDate();
  return {
    from: `${yStr}-${mStr}-01`,
    to: `${yStr}-${mStr}-${String(lastDay).padStart(2, "0")}`,
  };
}

const CAT_BADGE: Record<ExpenseCategory, string> = {
  recurring: "bg-sky-50 text-sky-800",
  purchases: "bg-amber-50 text-amber-800",
  one_off: "bg-purple-50 text-purple-800",
};

export function FinancesPage() {
  const { t, lang } = useT();
  const { data: settings } = useAppSettings();
  const pushToast = useUiStore((s) => s.pushToast);

  const [month, setMonth] = useState(currentMonthStr);
  const [monthInput, setMonthInput] = useState(currentMonthStr);
  const { from: dateFrom, to: dateTo } = useMemo(() => monthToBounds(month), [month]);

  const [activeTab, setActiveTab] = useState<FinanceTab>("revenue");
  const [catFilter, setCatFilter] = useState<ExpenseCategory | "">("");

  // Server-side pagination & sorting for Daily Revenues
  const [revPage, setRevPage] = useState(1);
  const [revPageSize, setRevPageSize] = useState(20);
  const [revSortBy, setRevSortBy] = useState("revenue_date");
  const [revSortDir, setRevSortDir] = useState<SortDir>("desc");

  // Server-side pagination & sorting for Operating Expenses
  const [expPage, setExpPage] = useState(1);
  const [expPageSize, setExpPageSize] = useState(20);
  const [expSortBy, setExpSortBy] = useState("expense_date");
  const [expSortDir, setExpSortDir] = useState<SortDir>("desc");

  const { data: summary } = useFinanceSummary(dateFrom, dateTo);
  const { data: pagedRevenues, isFetching: revFetching } = useDailyRevenuesPaged({
    page: revPage,
    page_size: revPageSize,
    sort_by: revSortBy,
    sort_dir: revSortDir,
    dateFrom,
    dateTo,
  });
  const revenues = pagedRevenues?.items ?? [];

  const { data: pagedExpenses, isFetching: expFetching } = useExpensesPaged({
    page: expPage,
    page_size: expPageSize,
    sort_by: expSortBy,
    sort_dir: expSortDir,
    dateFrom,
    dateTo,
    category: catFilter || undefined,
  });
  const expenses = pagedExpenses?.items ?? [];

  const handleRevSort = (field: string) => {
    const next = toggleSort(revSortBy, revSortDir, field, "desc");
    setRevSortBy(next.sortBy);
    setRevSortDir(next.sortDir);
    setRevPage(1);
  };

  const handleExpSort = (field: string) => {
    const next = toggleSort(
      expSortBy,
      expSortDir,
      field,
      field === "title" || field === "category" ? "asc" : "desc",
    );
    setExpSortBy(next.sortBy);
    setExpSortDir(next.sortDir);
    setExpPage(1);
  };

  const upsertRevenue = useUpsertDailyRevenue();
  const updateRevenue = useUpdateDailyRevenue();
  const deleteRevenue = useDeleteDailyRevenue();
  const createExpense = useCreateExpense();
  const updateExpense = useUpdateExpense();
  const deleteExpense = useDeleteExpense();

  // Daily revenue form state
  const [editingRevId, setEditingRevId] = useState<number | null>(null);
  const [editingRevDate, setEditingRevDate] = useState<string | null>(null);
  const [revDate, setRevDate] = useState(todayDateStr);
  const [cashAmt, setCashAmt] = useState("");
  const [cardAmt, setCardAmt] = useState("");
  const [receiptsCnt, setReceiptsCnt] = useState("");
  const [revNote, setRevNote] = useState("");
  const [isCheckingDup, setIsCheckingDup] = useState(false);
  const submittingRevRef = useRef(false);
  const submittingExpRef = useRef(false);

  // Expense form state
  const [editingExpId, setEditingExpId] = useState<number | null>(null);
  const [expDate, setExpDate] = useState(todayDateStr);
  const [expCategory, setExpCategory] = useState<ExpenseCategory>("recurring");
  const [expTitle, setExpTitle] = useState("");
  const [expAmount, setExpAmount] = useState("");
  const [expNote, setExpNote] = useState("");

  const liveRevTotal = safeFiniteNumber(cashAmt, 0) + safeFiniteNumber(cardAmt, 0);
  const liveReceipts = safeFiniteNumber(receiptsCnt, 0);
  const liveAvgCheck = liveReceipts > 0 ? liveRevTotal / liveReceipts : null;

  const resetRevenueForm = () => {
    setEditingRevId(null);
    setEditingRevDate(null);
    setRevDate(todayDateStr());
    setCashAmt("");
    setCardAmt("");
    setReceiptsCnt("");
    setRevNote("");
  };

  const [pendingRevConfirm, setPendingRevConfirm] = useState<{
    kind: "overwrite" | "zero";
    editId: number | null;
    payload: {
      revenue_date: string;
      cash_amount: number;
      card_amount: number;
      receipts_count: number;
      note: string;
    };
  } | null>(null);
  const [deleteRevTarget, setDeleteRevTarget] = useState<DailyRevenue | null>(null);
  const [deleteExpTarget, setDeleteExpTarget] = useState<OperatingExpense | null>(null);

  const submitRevenuePayload = async (
    payload: {
      revenue_date: string;
      cash_amount: number;
      card_amount: number;
      receipts_count: number;
      note: string;
    },
    targetEditId: number | null,
    overwrite = false,
  ) => {
    if (submittingRevRef.current) return;
    submittingRevRef.current = true;
    try {
      if (targetEditId !== null) {
        await updateRevenue.mutateAsync({ id: targetEditId, body: payload });
      } else {
        await upsertRevenue.mutateAsync({ ...payload, overwrite });
      }
      setPendingRevConfirm(null);
      const entryMonth = payload.revenue_date.slice(0, 7);
      if (isValidMonthStr(entryMonth) && entryMonth !== month) {
        setMonth(entryMonth);
        setMonthInput(entryMonth);
        setRevPage(1);
        setExpPage(1);
      }
      resetRevenueForm();
      pushToast(t("toast.saved"), "success");
    } catch (err) {
      setPendingRevConfirm(null);
      pushToast(
        localizeErrorMessage(err instanceof Error ? err.message : String(err), lang),
        "error",
      );
    } finally {
      submittingRevRef.current = false;
    }
  };

  const handleSaveRevenue = async (e: FormEvent) => {
    e.preventDefault();
    if (
      submittingRevRef.current ||
      isCheckingDup ||
      upsertRevenue.isPending ||
      updateRevenue.isPending
    ) {
      return;
    }
    if (!revDate) {
      pushToast(t("val.invalidDate"), "error");
      return;
    }
    if (cashAmt.trim() === "" && cardAmt.trim() === "" && receiptsCnt.trim() === "") {
      pushToast(t("val.enterRevenueAmount"), "error");
      return;
    }
    const cash = cashAmt.trim() === "" ? 0 : Number(cashAmt);
    const card = cardAmt.trim() === "" ? 0 : Number(cardAmt);
    const receipts = receiptsCnt.trim() === "" ? 0 : Number(receiptsCnt);
    if (!Number.isFinite(cash) || cash < 0 || !Number.isFinite(card) || card < 0) {
      pushToast(t("val.nonNegativeAmount"), "error");
      return;
    }
    if (!Number.isInteger(receipts) || receipts < 0) {
      pushToast(t("val.nonNegativeInteger"), "error");
      return;
    }
    const payload = {
      revenue_date: revDate,
      cash_amount: cash,
      card_amount: card,
      receipts_count: receipts,
      note: revNote.trim(),
    };
    const snapshotEditId = editingRevId;
    if (snapshotEditId === null) {
      let existsForDate = revenues.some((r) => r.revenue_date === revDate);
      if (!existsForDate && editingRevDate !== revDate) {
        setIsCheckingDup(true);
        try {
          const matches = await api.listDailyRevenues(revDate, revDate);
          existsForDate = matches.some((r) => r.revenue_date === revDate);
        } catch (lookupErr) {
          pushToast(
            localizeErrorMessage(
              lookupErr instanceof Error ? lookupErr.message : String(lookupErr),
              lang,
            ),
            "error",
          );
          return;
        } finally {
          setIsCheckingDup(false);
        }
      }
      if (existsForDate) {
        setPendingRevConfirm({ kind: "overwrite", editId: null, payload });
        return;
      }
      if (cash === 0 && card === 0) {
        setPendingRevConfirm({ kind: "zero", editId: null, payload });
        return;
      }
    } else if (cash === 0 && card === 0) {
      setPendingRevConfirm({ kind: "zero", editId: snapshotEditId, payload });
      return;
    }
    await submitRevenuePayload(payload, snapshotEditId, false);
  };

  const handleEditRevenue = (rev: DailyRevenue) => {
    setEditingRevId(rev.id);
    setEditingRevDate(rev.revenue_date);
    setRevDate(rev.revenue_date);
    setCashAmt(String(rev.cash_amount));
    setCardAmt(String(rev.card_amount));
    setReceiptsCnt(String(rev.receipts_count));
    setRevNote(rev.note);
  };

  const handleConfirmDeleteRevenue = async () => {
    if (!deleteRevTarget) return;
    try {
      await deleteRevenue.mutateAsync(deleteRevTarget.id);
      if (editingRevId === deleteRevTarget.id) {
        resetRevenueForm();
      }
      setDeleteRevTarget(null);
      pushToast(t("toast.deleted"), "success");
    } catch (err) {
      setDeleteRevTarget(null);
      pushToast(
        localizeErrorMessage(err instanceof Error ? err.message : String(err), lang),
        "error",
      );
    }
  };

  const resetExpenseForm = () => {
    setEditingExpId(null);
    setExpDate(todayDateStr());
    setExpCategory("recurring");
    setExpTitle("");
    setExpAmount("");
    setExpNote("");
  };

  const handleSaveExpense = async (e: FormEvent) => {
    e.preventDefault();
    if (submittingExpRef.current || createExpense.isPending || updateExpense.isPending) {
      return;
    }
    if (!expDate) {
      pushToast(t("val.invalidDate"), "error");
      return;
    }
    const cleanedTitle = expTitle.trim();
    const amount = Number(expAmount);
    if (!cleanedTitle) {
      pushToast(t("val.nonEmptyName"), "error");
      return;
    }
    if (!Number.isFinite(amount) || amount <= 0) {
      pushToast(t("val.positiveAmount"), "error");
      return;
    }
    submittingExpRef.current = true;
    try {
      if (editingExpId != null) {
        await updateExpense.mutateAsync({
          id: editingExpId,
          body: {
            expense_date: expDate,
            category: expCategory,
            title: cleanedTitle,
            amount,
            note: expNote.trim(),
          },
        });
      } else {
        await createExpense.mutateAsync({
          expense_date: expDate,
          category: expCategory,
          title: cleanedTitle,
          amount,
          note: expNote.trim(),
        });
      }
      const entryMonth = expDate.slice(0, 7);
      if (isValidMonthStr(entryMonth) && entryMonth !== month) {
        setMonth(entryMonth);
        setMonthInput(entryMonth);
        setRevPage(1);
        setExpPage(1);
      }
      resetExpenseForm();
      pushToast(t("toast.saved"), "success");
    } catch (err) {
      pushToast(
        localizeErrorMessage(err instanceof Error ? err.message : String(err), lang),
        "error",
      );
    } finally {
      submittingExpRef.current = false;
    }
  };

  const handleEditExpense = (exp: OperatingExpense) => {
    setEditingExpId(exp.id);
    setExpDate(exp.expense_date);
    setExpCategory(exp.category);
    setExpTitle(exp.title);
    setExpAmount(String(exp.amount));
    setExpNote(exp.note);
  };

  const handleConfirmDeleteExpense = async () => {
    if (!deleteExpTarget) return;
    try {
      await deleteExpense.mutateAsync(deleteExpTarget.id);
      if (editingExpId === deleteExpTarget.id) resetExpenseForm();
      setDeleteExpTarget(null);
      pushToast(t("toast.deleted"), "success");
    } catch (err) {
      setDeleteExpTarget(null);
      pushToast(
        localizeErrorMessage(err instanceof Error ? err.message : String(err), lang),
        "error",
      );
    }
  };

  const sym = settings?.currency_symbol || "$";

  return (
    <div className="space-y-5">
      {/* Month selector + tabs */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="inline-flex rounded-lg border border-stone-200 bg-white p-1">
          {(
            [
              ["revenue", `${t("fin.tabRevenue")} (${pagedRevenues?.total ?? 0})`],
              [
                "expenses",
                `${t("fin.tabExpenses")} (${summary?.expenses_count ?? pagedExpenses?.total ?? 0})`,
              ],
            ] as [FinanceTab, string][]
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

        <div className="flex items-center gap-2">
          <label className="text-xs font-semibold text-stone-600">
            {t("fin.periodMonth")}:
          </label>
          <input
            type="month"
            value={monthInput}
            onChange={(e) => {
              const raw = e.target.value;
              setMonthInput(raw);
              if (isValidMonthStr(raw)) {
                setMonth(raw);
                setRevPage(1);
                setExpPage(1);
              }
            }}
            onBlur={() => {
              if (!isValidMonthStr(monthInput)) {
                setMonthInput(month);
              }
            }}
            className="h-9 rounded-lg border border-stone-300 bg-white px-3 text-sm"
          />
        </div>
      </div>

      {/* Monthly KPI summary */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-xl border border-stone-200 bg-white p-4 shadow-xs">
          <div className="text-xs font-medium text-stone-500">
            {t("fin.totalRevenue")}
          </div>
          <div className="mt-1.5 text-2xl font-bold text-stone-900">
            {formatMoney(summary?.total_daily_revenue ?? 0, settings, lang)}
          </div>
          <div className="mt-1 text-xs text-stone-500">
            {t("fin.cash")}: {formatMoney(summary?.cash_revenue ?? 0, settings, lang)} ·{" "}
            {t("fin.card")}: {formatMoney(summary?.card_revenue ?? 0, settings, lang)}
          </div>
        </div>

        <div className="rounded-xl border border-stone-200 bg-white p-4 shadow-xs">
          <div className="text-xs font-medium text-stone-500">
            {t("fin.receipts")}
          </div>
          <div className="mt-1.5 text-2xl font-bold text-stone-900">
            {formatNumber(summary?.total_receipts ?? 0, lang, 0)}
          </div>
          <div className="mt-1 text-xs text-stone-500">
            {t("fin.avgReceipt")}:{" "}
            {summary?.avg_receipt != null
              ? formatMoney(summary.avg_receipt, settings, lang)
              : "—"}
          </div>
        </div>

        <div className="rounded-xl border border-stone-200 bg-white p-4 shadow-xs">
          <div className="text-xs font-medium text-stone-500">
            {t("fin.totalExpenses")}
          </div>
          <div className="mt-1.5 text-2xl font-bold text-red-700">
            {formatMoney(summary?.total_expenses ?? 0, settings, lang)}
          </div>
          <div className="mt-1 text-[11px] text-stone-500">
            {formatMoney(summary?.expenses_recurring ?? 0, settings, lang)} ·{" "}
            {formatMoney(summary?.expenses_purchases ?? 0, settings, lang)} ·{" "}
            {formatMoney(summary?.expenses_one_off ?? 0, settings, lang)}
          </div>
        </div>

        <div className="rounded-xl border border-stone-200 bg-white p-4 shadow-xs">
          <div className="text-xs font-medium text-stone-500">
            {t("fin.netCashflow")}
          </div>
          <div
            className={`mt-1.5 text-2xl font-bold ${
              (summary?.net_cashflow ?? 0) >= 0
                ? "text-emerald-700"
                : "text-red-700"
            }`}
          >
            {formatMoney(summary?.net_cashflow ?? 0, settings, lang)}
          </div>
          <div className="mt-1 text-xs text-stone-500">
            {dateFrom} — {dateTo}
          </div>
        </div>
      </div>

      {/* TAB 1: DAILY REVENUE */}
      {activeTab === "revenue" && (
        <div className="space-y-5">
          <div className="rounded-xl border border-stone-200 bg-white p-5 shadow-xs">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-sm font-semibold text-stone-900">
                {editingRevDate != null ? t("fin.revEditTitle") : t("fin.revFormTitle")}
              </h2>
              {editingRevDate != null && (
                <button
                  type="button"
                  onClick={resetRevenueForm}
                  className="inline-flex items-center gap-1 text-xs font-medium text-stone-500 hover:text-stone-800"
                >
                  <X className="h-3.5 w-3.5" />
                  {t("common.cancel")}
                </button>
              )}
            </div>
            <form noValidate onSubmit={handleSaveRevenue} className="space-y-3">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
                <div>
                  <label className="mb-1 block text-xs font-semibold text-stone-600">
                    {t("fin.revDate")}
                  </label>
                  <input
                    type="date"
                    required
                    value={revDate}
                    onChange={(e) => setRevDate(e.target.value)}
                    className="h-9 w-full rounded-lg border border-stone-300 bg-white px-2.5 text-sm"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs font-semibold text-stone-600">
                    {t("fin.cash")} ({sym})
                  </label>
                  <DecimalInput
                    value={cashAmt}
                    onValueChange={setCashAmt}
                    placeholder="0"
                    className="h-9 w-full rounded-lg border border-stone-300 bg-white px-2.5 text-sm"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs font-semibold text-stone-600">
                    {t("fin.card")} ({sym})
                  </label>
                  <DecimalInput
                    value={cardAmt}
                    onValueChange={setCardAmt}
                    placeholder="0"
                    className="h-9 w-full rounded-lg border border-stone-300 bg-white px-2.5 text-sm"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs font-semibold text-stone-600">
                    {t("fin.receipts")}
                  </label>
                  <input
                    type="text"
                    inputMode="numeric"
                    autoComplete="off"
                    value={receiptsCnt}
                    onChange={(e) => {
                      const raw = e.target.value.trim();
                      if (/^\d*$/.test(raw)) {
                        setReceiptsCnt(raw);
                      }
                    }}
                    placeholder="0"
                    className="h-9 w-full rounded-lg border border-stone-300 bg-white px-2.5 text-sm"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs font-semibold text-stone-600">
                    {t("sales.note")}
                  </label>
                  <input
                    value={revNote}
                    onChange={(e) => setRevNote(e.target.value)}
                    className="h-9 w-full rounded-lg border border-stone-300 bg-white px-2.5 text-sm"
                  />
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
                <div className="flex flex-wrap gap-5 text-sm">
                  <div>
                    <span className="text-stone-500">{t("fin.revTotal")}: </span>
                    <strong className="text-base text-stone-900">
                      {formatMoney(liveRevTotal, settings, lang)}
                    </strong>
                  </div>
                  {liveAvgCheck != null && (
                    <div>
                      <span className="text-stone-500">{t("fin.avgReceipt")}: </span>
                      <strong>{formatMoney(liveAvgCheck, settings, lang)}</strong>
                    </div>
                  )}
                </div>

                <button
                  type="submit"
                  disabled={
                    isCheckingDup || upsertRevenue.isPending || updateRevenue.isPending
                  }
                  className="rounded-lg bg-espresso-700 px-4 py-2 text-xs font-semibold text-white hover:bg-espresso-800 disabled:opacity-50"
                >
                  {t("fin.revSave")}
                </button>
              </div>
            </form>
          </div>

          <div className="overflow-hidden rounded-xl border border-stone-200 bg-white shadow-xs">
            {revenues.length === 0 ? (
              <div className="p-8 text-center text-sm text-stone-500">
                {t("fin.revEmpty")}
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-sm">
                  <thead>
                    <tr className="border-b border-stone-200 bg-stone-50/80 text-xs">
                      <SortableTh
                        label={t("fin.revDate")}
                        field="revenue_date"
                        sortBy={revSortBy}
                        sortDir={revSortDir}
                        onSort={handleRevSort}
                      />
                      <SortableTh
                        label={t("fin.cash")}
                        field="cash_amount"
                        sortBy={revSortBy}
                        sortDir={revSortDir}
                        onSort={handleRevSort}
                        align="right"
                      />
                      <SortableTh
                        label={t("fin.card")}
                        field="card_amount"
                        sortBy={revSortBy}
                        sortDir={revSortDir}
                        onSort={handleRevSort}
                        align="right"
                      />
                      <SortableTh
                        label={t("fin.revTotal")}
                        field="total_amount"
                        sortBy={revSortBy}
                        sortDir={revSortDir}
                        onSort={handleRevSort}
                        align="right"
                      />
                      <SortableTh
                        label={t("fin.receipts")}
                        field="receipts_count"
                        sortBy={revSortBy}
                        sortDir={revSortDir}
                        onSort={handleRevSort}
                        align="right"
                      />
                      <SortableTh
                        label={t("fin.avgReceipt")}
                        field="avg_receipt"
                        sortBy={revSortBy}
                        sortDir={revSortDir}
                        onSort={handleRevSort}
                        align="right"
                      />
                      <th className="px-4 py-3 text-left text-xs font-semibold text-stone-500">
                        {t("sales.note")}
                      </th>
                      <th className="px-4 py-3 text-right"></th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-stone-100">
                    {revenues.map((r) => (
                      <tr key={r.id} className="hover:bg-espresso-50/40">
                        <td className="px-4 py-2.5 font-semibold text-stone-900">
                          {r.revenue_date}
                        </td>
                        <td className="px-4 py-2.5 text-right whitespace-nowrap">
                          {formatMoney(r.cash_amount, settings, lang)}
                        </td>
                        <td className="px-4 py-2.5 text-right whitespace-nowrap">
                          {formatMoney(r.card_amount, settings, lang)}
                        </td>
                        <td className="px-4 py-2.5 text-right whitespace-nowrap font-bold text-stone-900">
                          {formatMoney(r.total_amount, settings, lang)}
                        </td>
                        <td className="px-4 py-2.5 text-right">
                          {formatNumber(r.receipts_count, lang, 0)}
                        </td>
                        <td className="px-4 py-2.5 text-right whitespace-nowrap text-stone-500">
                          {r.avg_receipt != null
                            ? formatMoney(r.avg_receipt, settings, lang)
                            : "—"}
                        </td>
                        <td className="px-4 py-2.5 text-xs text-stone-500">
                          {r.note || "—"}
                        </td>
                        <td className="px-4 py-2.5">
                          <div className="flex justify-end gap-1.5">
                            <button
                              type="button"
                              onClick={() => handleEditRevenue(r)}
                              disabled={isCheckingDup}
                              aria-label="Edit"
                              className="rounded-md border border-stone-200 p-1.5 text-stone-600 hover:bg-stone-100 disabled:opacity-50"
                            >
                              <Pencil className="h-3.5 w-3.5" />
                            </button>
                            <button
                              type="button"
                              onClick={() => setDeleteRevTarget(r)}
                              disabled={deleteRevenue.isPending}
                              aria-label={t("wh.deleteBtn")}
                              className="rounded-md border border-stone-200 p-1.5 text-stone-500 hover:bg-red-50 hover:text-red-700 disabled:opacity-50"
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
            {pagedRevenues && (
              <PaginationBar
                page={pagedRevenues.page}
                pageSize={pagedRevenues.page_size}
                total={pagedRevenues.total}
                totalPages={pagedRevenues.total_pages}
                isFetching={revFetching}
                onPageChange={setRevPage}
                onPageSizeChange={(sz) => {
                  setRevPageSize(sz);
                  setRevPage(1);
                }}
              />
            )}
          </div>
        </div>
      )}

      {/* TAB 2: OPERATING EXPENSES */}
      {activeTab === "expenses" && (
        <div className="space-y-5">
          <div className="rounded-xl border border-stone-200 bg-white p-5 shadow-xs">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-sm font-semibold text-stone-900">
                {editingExpId != null ? t("fin.expEditTitle") : t("fin.expFormTitle")}
              </h2>
              {editingExpId != null && (
                <button
                  type="button"
                  onClick={resetExpenseForm}
                  className="inline-flex items-center gap-1 text-xs font-medium text-stone-500 hover:text-stone-800"
                >
                  <X className="h-3.5 w-3.5" />
                  {t("common.cancel")}
                </button>
              )}
            </div>

            <form noValidate onSubmit={handleSaveExpense} className="space-y-3">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
                <div>
                  <label className="mb-1 block text-xs font-semibold text-stone-600">
                    {t("fin.expDate")}
                  </label>
                  <input
                    type="date"
                    required
                    value={expDate}
                    onChange={(e) => setExpDate(e.target.value)}
                    className="h-9 w-full rounded-lg border border-stone-300 bg-white px-2.5 text-sm"
                  />
                </div>

                <div>
                  <label className="mb-1 block text-xs font-semibold text-stone-600">
                    {t("fin.expCategory")}
                  </label>
                  <select
                    value={expCategory}
                    onChange={(e) =>
                      setExpCategory(e.target.value as ExpenseCategory)
                    }
                    className="h-9 w-full rounded-lg border border-stone-300 bg-white px-2.5 text-sm"
                  >
                    <option value="recurring">{t("fin.cat.recurring")}</option>
                    <option value="purchases">{t("fin.cat.purchases")}</option>
                    <option value="one_off">{t("fin.cat.one_off")}</option>
                  </select>
                </div>

                <div>
                  <label className="mb-1 block text-xs font-semibold text-stone-600">
                    {t("fin.expTitle")}
                  </label>
                  <input
                    required
                    value={expTitle}
                    onChange={(e) => setExpTitle(e.target.value)}
                    placeholder={t("fin.expTitlePlaceholder")}
                    className="h-9 w-full rounded-lg border border-stone-300 bg-white px-2.5 text-sm"
                  />
                </div>

                <div>
                  <label className="mb-1 block text-xs font-semibold text-stone-600">
                    {t("fin.expAmount")} ({sym})
                  </label>
                  <DecimalInput
                    required
                    value={expAmount}
                    onValueChange={setExpAmount}
                    className="h-9 w-full rounded-lg border border-stone-300 bg-white px-2.5 text-sm"
                  />
                </div>

                <div>
                  <label className="mb-1 block text-xs font-semibold text-stone-600">
                    {t("sales.note")}
                  </label>
                  <input
                    value={expNote}
                    onChange={(e) => setExpNote(e.target.value)}
                    className="h-9 w-full rounded-lg border border-stone-300 bg-white px-2.5 text-sm"
                  />
                </div>
              </div>

              <div className="flex justify-end">
                <button
                  type="submit"
                  disabled={createExpense.isPending || updateExpense.isPending}
                  className="rounded-lg bg-espresso-700 px-4 py-2 text-xs font-semibold text-white hover:bg-espresso-800 disabled:opacity-50"
                >
                  {t("common.save")}
                </button>
              </div>
            </form>
          </div>

          {/* Category filter pills + category totals */}
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="inline-flex flex-wrap rounded-lg border border-stone-200 bg-white p-1">
              {(["", "recurring", "purchases", "one_off"] as (ExpenseCategory | "")[]).map(
                (cat) => (
                  <button
                    key={cat || "all"}
                    type="button"
                    onClick={() => {
                      setCatFilter(cat);
                      setExpPage(1);
                    }}
                    className={`rounded-md px-3 py-1.5 text-xs font-medium ${
                      catFilter === cat
                        ? "bg-espresso-100 font-semibold text-espresso-800"
                        : "text-stone-600 hover:text-stone-900"
                    }`}
                  >
                    {cat ? t(`fin.cat.${cat}`) : t("fin.catAll")}
                  </button>
                ),
              )}
            </div>

            <div className="flex flex-wrap gap-4 text-xs text-stone-600">
              <span>
                {t("fin.cat.recurring")}:{" "}
                <strong>
                  {formatMoney(summary?.expenses_recurring ?? 0, settings, lang)}
                </strong>
              </span>
              <span>
                {t("fin.cat.purchases")}:{" "}
                <strong>
                  {formatMoney(summary?.expenses_purchases ?? 0, settings, lang)}
                </strong>
              </span>
              <span>
                {t("fin.cat.one_off")}:{" "}
                <strong>
                  {formatMoney(summary?.expenses_one_off ?? 0, settings, lang)}
                </strong>
              </span>
            </div>
          </div>

          <div className="overflow-hidden rounded-xl border border-stone-200 bg-white shadow-xs">
            {expenses.length === 0 ? (
              <div className="p-8 text-center text-sm text-stone-500">
                {t("fin.expEmpty")}
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-sm">
                  <thead>
                    <tr className="border-b border-stone-200 bg-stone-50/80 text-xs">
                      <SortableTh
                        label={t("fin.expDate")}
                        field="expense_date"
                        sortBy={expSortBy}
                        sortDir={expSortDir}
                        onSort={handleExpSort}
                      />
                      <SortableTh
                        label={t("fin.expCategory")}
                        field="category"
                        sortBy={expSortBy}
                        sortDir={expSortDir}
                        onSort={handleExpSort}
                      />
                      <SortableTh
                        label={t("fin.expTitle")}
                        field="title"
                        sortBy={expSortBy}
                        sortDir={expSortDir}
                        onSort={handleExpSort}
                      />
                      <SortableTh
                        label={t("fin.expAmount")}
                        field="amount"
                        sortBy={expSortBy}
                        sortDir={expSortDir}
                        onSort={handleExpSort}
                        align="right"
                      />
                      <th className="px-4 py-3 text-left text-xs font-semibold text-stone-500">
                        {t("sales.note")}
                      </th>
                      <th className="px-4 py-3 text-right"></th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-stone-100">
                    {expenses.map((exp) => (
                      <tr key={exp.id} className="hover:bg-espresso-50/40">
                        <td className="px-4 py-2.5 whitespace-nowrap text-xs text-stone-600">
                          {exp.expense_date}
                        </td>
                        <td className="px-4 py-2.5 whitespace-nowrap">
                          <span
                            className={`inline-flex rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                              CAT_BADGE[exp.category]
                            }`}
                          >
                            {t(`fin.cat.${exp.category}`)}
                          </span>
                        </td>
                        <td className="px-4 py-2.5 font-medium text-stone-900">
                          {exp.title}
                        </td>
                        <td className="px-4 py-2.5 text-right whitespace-nowrap font-semibold text-red-700">
                          {formatMoney(exp.amount, settings, lang)}
                        </td>
                        <td className="px-4 py-2.5 text-xs text-stone-500">
                          {exp.note || "—"}
                        </td>
                        <td className="px-4 py-2.5">
                          <div className="flex justify-end gap-1.5">
                            <button
                              type="button"
                              onClick={() => handleEditExpense(exp)}
                              aria-label="Edit"
                              className="rounded-md border border-stone-200 p-1.5 text-stone-600 hover:bg-stone-100"
                            >
                              <Pencil className="h-3.5 w-3.5" />
                            </button>
                            <button
                              type="button"
                              onClick={() => setDeleteExpTarget(exp)}
                              disabled={deleteExpense.isPending}
                              aria-label={t("wh.deleteBtn")}
                              className="rounded-md border border-stone-200 p-1.5 text-stone-500 hover:bg-red-50 hover:text-red-700 disabled:opacity-50"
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
            {pagedExpenses && (
              <PaginationBar
                page={pagedExpenses.page}
                pageSize={pagedExpenses.page_size}
                total={pagedExpenses.total}
                totalPages={pagedExpenses.total_pages}
                isFetching={expFetching}
                onPageChange={setExpPage}
                onPageSizeChange={(sz) => {
                  setExpPageSize(sz);
                  setExpPage(1);
                }}
              />
            )}
          </div>
        </div>
      )}

      <ConfirmModal
        open={Boolean(pendingRevConfirm)}
        title={
          pendingRevConfirm?.kind === "overwrite"
            ? t("confirm.overwriteRevenue.title")
            : t("confirm.zeroRevenue.title")
        }
        subject={
          pendingRevConfirm
            ? `${pendingRevConfirm.payload.revenue_date} · ${formatMoney(
                pendingRevConfirm.payload.cash_amount + pendingRevConfirm.payload.card_amount,
                settings,
                lang,
              )}`
            : undefined
        }
        details={
          pendingRevConfirm?.kind === "overwrite"
            ? [
                t("confirm.overwriteRevenue.d1"),
                t("confirm.overwriteRevenue.d2"),
              ]
            : [t("confirm.zeroRevenue.d1"), t("confirm.zeroRevenue.d2")]
        }
        confirmLabel={
          pendingRevConfirm?.kind === "overwrite"
            ? t("confirm.overwriteRevenue.confirmBtn")
            : t("confirm.zeroRevenue.confirmBtn")
        }
        variant="warning"
        isPending={upsertRevenue.isPending || updateRevenue.isPending}
        onConfirm={() => {
          if (pendingRevConfirm) {
            void submitRevenuePayload(
              pendingRevConfirm.payload,
              pendingRevConfirm.editId,
              pendingRevConfirm.kind === "overwrite",
            );
          }
        }}
        onClose={() => setPendingRevConfirm(null)}
      />

      <ConfirmModal
        open={Boolean(deleteRevTarget)}
        title={t("confirm.deleteRevenue.title")}
        subject={
          deleteRevTarget
            ? `${deleteRevTarget.revenue_date} · ${formatMoney(deleteRevTarget.total_amount, settings, lang)}`
            : undefined
        }
        details={[
          t("confirm.deleteRevenue.d1"),
          t("confirm.deleteRevenue.d2"),
          t("confirm.deleteRevenue.d3"),
        ]}
        warningNote={t("confirm.permanentNote")}
        confirmLabel={t("wh.deleteBtn")}
        variant="danger"
        isPending={deleteRevenue.isPending}
        onConfirm={handleConfirmDeleteRevenue}
        onClose={() => setDeleteRevTarget(null)}
      />

      <ConfirmModal
        open={Boolean(deleteExpTarget)}
        title={t("confirm.deleteExpense.title")}
        subject={
          deleteExpTarget
            ? `${deleteExpTarget.title} · ${deleteExpTarget.expense_date} · ${formatMoney(deleteExpTarget.amount, settings, lang)}`
            : undefined
        }
        details={[
          t("confirm.deleteExpense.d1"),
          t("confirm.deleteExpense.d2"),
        ]}
        warningNote={t("confirm.permanentNote")}
        confirmLabel={t("wh.deleteBtn")}
        variant="danger"
        isPending={deleteExpense.isPending}
        onConfirm={handleConfirmDeleteExpense}
        onClose={() => setDeleteExpTarget(null)}
      />
    </div>
  );
}
