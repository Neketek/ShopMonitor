import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { Plus, PackagePlus, BookOpen, AlertTriangle, ShoppingBag, Trash2 } from "lucide-react";
import { useAppSettings, useDashboard, useItems, useMovements } from "../lib/queries";
import { formatDateTime, formatMoney, formatNumber } from "../lib/format";
import { useT } from "../lib/i18n";
import { useUiStore } from "../store/uiStore";
import { ItemModal } from "../components/ItemModal";
import { RecipeModal } from "../components/RecipeModal";

export function DashboardPage() {
  const { t, unitLabel, lang } = useT();
  const navigate = useNavigate();
  const setPendingReceiveItemId = useUiStore((s) => s.setPendingReceiveItemId);

  const { data: settings } = useAppSettings();
  const { data: dashboard } = useDashboard();
  const { data: items = [] } = useItems();
  const { data: recentReceipts = [] } = useMovements(6, "receipt");

  const [itemModalOpen, setItemModalOpen] = useState(false);
  const [recipeModalOpen, setRecipeModalOpen] = useState(false);

  const lowStock = items.filter((i) => i.is_active && i.is_low_stock);

  const handleQuickReceive = (itemId: number) => {
    setPendingReceiveItemId(itemId);
    navigate("/receiving");
  };

  return (
    <div className="space-y-5">
      {/* KPI cards */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5">
        <div className="rounded-xl border border-stone-200 bg-white p-4 shadow-xs">
          <div className="text-xs font-medium text-stone-500">
            {t("dash.inventoryValue")}
          </div>
          <div className="mt-1.5 text-2xl font-bold tracking-tight text-stone-900">
            {formatMoney(dashboard?.total_inventory_value ?? 0, settings, lang)}
          </div>
          <div className="mt-1 text-xs text-stone-500">
            {t("dash.inventoryValueSub")}
          </div>
        </div>

        <div className="rounded-xl border border-stone-200 bg-white p-4 shadow-xs">
          <div className="text-xs font-medium text-stone-500">
            {t("dash.catalogItems")}
          </div>
          <div className="mt-1.5 text-2xl font-bold tracking-tight text-stone-900">
            {dashboard?.total_items ?? 0}
          </div>
          <div className="mt-1 text-xs text-stone-500">
            {dashboard?.tracked_items ?? 0} {t("dash.trackedSuffix")}
          </div>
        </div>

        <div className="rounded-xl border border-stone-200 bg-white p-4 shadow-xs">
          <div className="text-xs font-medium text-stone-500">
            {t("dash.recipesCount")}
          </div>
          <div className="mt-1.5 text-2xl font-bold tracking-tight text-stone-900">
            {dashboard?.total_recipes ?? 0}
          </div>
          <div className="mt-1 text-xs text-stone-500">
            {t("dash.avgMargin")}:{" "}
            {dashboard?.avg_recipe_margin_percent != null
              ? `${dashboard.avg_recipe_margin_percent}%`
              : "—"}
          </div>
        </div>

        <div className="rounded-xl border border-stone-200 bg-white p-4 shadow-xs">
          <div className="text-xs font-medium text-stone-500">
            {t("dash.recentSales")}
          </div>
          <div className="mt-1.5 text-2xl font-bold tracking-tight text-stone-900">
            {formatMoney(dashboard?.recent_sales_revenue ?? 0, settings, lang)}
          </div>
          <div className="mt-1 text-xs text-stone-500">
            {t("dash.grossProfit")}:{" "}
            {formatMoney(
              (dashboard?.recent_sales_revenue ?? 0) -
                (dashboard?.recent_sales_cogs ?? 0),
              settings,
              lang,
            )}
          </div>
        </div>

        <div className="rounded-xl border border-stone-200 bg-white p-4 shadow-xs">
          <div className="text-xs font-medium text-stone-500">
            {t("dash.recentWriteoffs")}
          </div>
          <div className="mt-1.5 text-2xl font-bold tracking-tight text-red-700">
            {formatMoney(dashboard?.recent_writeoffs_total ?? 0, settings, lang)}
          </div>
          <div className="mt-1 text-xs text-stone-500">
            {t("dash.recentReceipts")}:{" "}
            {formatMoney(dashboard?.recent_receipts_total ?? 0, settings, lang)}
          </div>
        </div>
      </div>

      {/* Quick actions */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-stone-200 bg-white px-5 py-4 shadow-xs">
        <h2 className="text-sm font-semibold text-stone-900">{t("dash.quickActions")}</h2>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => navigate("/sales")}
            className="inline-flex items-center gap-1.5 rounded-lg bg-espresso-700 px-3.5 py-2 text-xs font-semibold text-white hover:bg-espresso-800"
          >
            <ShoppingBag className="h-3.5 w-3.5" />
            {t("nav.sales")}
          </button>
          <button
            type="button"
            onClick={() => navigate("/receiving")}
            className="inline-flex items-center gap-1.5 rounded-lg border border-stone-300 bg-white px-3.5 py-2 text-xs font-semibold text-stone-700 hover:bg-stone-100"
          >
            <PackagePlus className="h-3.5 w-3.5" />
            {t("nav.receiving")}
          </button>
          <button
            type="button"
            onClick={() => navigate("/writeoffs")}
            className="inline-flex items-center gap-1.5 rounded-lg border border-stone-300 bg-white px-3.5 py-2 text-xs font-semibold text-stone-700 hover:bg-stone-100"
          >
            <Trash2 className="h-3.5 w-3.5" />
            {t("nav.writeoffs")}
          </button>
          <button
            type="button"
            onClick={() => setItemModalOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-stone-300 bg-white px-3.5 py-2 text-xs font-semibold text-stone-700 hover:bg-stone-100"
          >
            <Plus className="h-3.5 w-3.5" />
            {t("wh.addItem")}
          </button>
          <button
            type="button"
            onClick={() => setRecipeModalOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-stone-300 bg-white px-3.5 py-2 text-xs font-semibold text-stone-700 hover:bg-stone-100"
          >
            <BookOpen className="h-3.5 w-3.5" />
            {t("rec.addRecipe")}
          </button>
        </div>
      </div>

      {/* Bottom 2 columns */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        <div className="rounded-xl border border-stone-200 bg-white shadow-xs">
          <div className="flex items-center justify-between border-b border-stone-200 px-5 py-3.5">
            <h3 className="flex items-center gap-2 text-sm font-semibold text-stone-900">
              <AlertTriangle className="h-4 w-4 text-amber-600" />
              {t("dash.lowStockTitle")} ({lowStock.length})
            </h3>
          </div>
          <div className="p-5">
            {lowStock.length === 0 ? (
              <p className="text-sm text-stone-500">{t("dash.lowStockEmpty")}</p>
            ) : (
              <div className="divide-y divide-stone-100">
                {lowStock.map((item) => (
                  <div
                    key={item.id}
                    className="flex items-center justify-between gap-3 py-2.5 first:pt-0 last:pb-0"
                  >
                    <div className="min-w-0">
                      <div className="truncate text-sm font-medium text-stone-900">
                        {item.name}
                      </div>
                      <div className="text-xs text-stone-500">
                        {t("dash.minPrefix")} {formatNumber(item.min_stock, lang)}{" "}
                        {unitLabel(item.unit)}
                      </div>
                    </div>
                    <div className="flex items-center gap-2.5">
                      <span className="rounded-full bg-red-50 px-2.5 py-0.5 text-xs font-semibold text-red-700">
                        {formatNumber(item.current_stock, lang)} {unitLabel(item.unit)}
                      </span>
                      <button
                        type="button"
                        onClick={() => handleQuickReceive(item.id)}
                        className="rounded-lg border border-stone-300 bg-white px-2.5 py-1 text-xs font-semibold text-stone-700 hover:bg-stone-100"
                      >
                        {t("wh.receiveBtn")}
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>

        <div className="rounded-xl border border-stone-200 bg-white shadow-xs">
          <div className="border-b border-stone-200 px-5 py-3.5">
            <h3 className="text-sm font-semibold text-stone-900">
              {t("dash.recentMovements")}
            </h3>
          </div>
          <div className="p-5">
            {recentReceipts.length === 0 ? (
              <p className="text-sm text-stone-500">{t("dash.noMovements")}</p>
            ) : (
              <div className="divide-y divide-stone-100">
                {recentReceipts.map((m) => (
                  <div
                    key={m.id}
                    className={`flex items-center justify-between gap-3 py-2.5 first:pt-0 last:pb-0 ${
                      m.is_reversed ? "opacity-50" : ""
                    }`}
                  >
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                        <span className="truncate text-sm font-medium text-stone-900">
                          {m.item_name}
                        </span>
                        {m.is_reversed && (
                          <span className="shrink-0 rounded-full bg-red-50 px-2 py-0.5 text-[11px] font-semibold text-red-700">
                            {t("rcv.reversedBadge")}
                            {m.reversed_at ? ` · ${formatDateTime(m.reversed_at, lang)}` : ""}
                          </span>
                        )}
                      </div>
                      <div className="text-xs text-stone-500">
                        {formatDateTime(m.occurred_at, lang)}
                      </div>
                    </div>
                    <div className="text-right text-sm">
                      <div className="font-medium text-emerald-700">
                        +{formatNumber(m.quantity_delta, lang)} {unitLabel(m.item_unit)}
                      </div>
                      <div className="text-xs text-stone-500">
                        {formatMoney(m.total_cost, settings, lang)}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>

      <ItemModal
        open={itemModalOpen}
        item={null}
        onClose={() => setItemModalOpen(false)}
      />
      <RecipeModal
        open={recipeModalOpen}
        recipe={null}
        onClose={() => setRecipeModalOpen(false)}
      />
    </div>
  );
}
