import { useMemo, useState } from "react";
import { ArrowDown, ArrowUp, Plus, Search } from "lucide-react";
import { useAppSettings, useCategories, useRecipes, useUpdateRecipe } from "../lib/queries";
import { formatMoney, formatNumber } from "../lib/format";
import { localizeErrorMessage } from "../lib/errors";
import { useT } from "../lib/i18n";
import { useUiStore } from "../store/uiStore";
import { RecipeModal } from "../components/RecipeModal";
import type { Recipe, SortDir } from "../types/api";

type RecipeSortField = "name" | "cost_price" | "sale_price" | "margin_percent";

export function RecipesPage() {
  const { t, unitLabel, lang } = useT();
  const { data: settings } = useAppSettings();
  const { data: categories = [], isLoading: categoriesLoading } = useCategories();
  const { data: recipes = [], isLoading } = useRecipes();
  const updateRecipe = useUpdateRecipe();

  const search = useUiStore((s) => s.recipesSearch);
  const categoryFilter = useUiStore((s) => s.recipesCategory);
  const setSearch = useUiStore((s) => s.setRecipesSearch);
  const setCategoryFilter = useUiStore((s) => s.setRecipesCategory);
  const pushToast = useUiStore((s) => s.pushToast);

  const [modalOpen, setModalOpen] = useState(false);
  const [editingRecipe, setEditingRecipe] = useState<Recipe | null>(null);
  const [showArchived, setShowArchived] = useState(false);
  const [sortBy, setSortBy] = useState<RecipeSortField>("name");
  const [sortDir, setSortDir] = useState<SortDir>("asc");

  const visibleRecipes = useMemo(
    () => (showArchived ? recipes : recipes.filter((r) => r.is_active)),
    [recipes, showArchived],
  );

  const sortedCategories = useMemo(() => {
    const locale = lang === "uk" ? "uk" : "en";
    return [...categories].sort((a, b) =>
      a.name.localeCompare(b.name, locale, { sensitivity: "base" }),
    );
  }, [categories, lang]);

  const effectiveCategoryFilter =
    categoryFilter &&
    (categoriesLoading ||
      categories.some((c) => String(c.id) === categoryFilter))
      ? categoryFilter
      : "";

  const handleToggleArchive = async (rec: Recipe) => {
    try {
      await updateRecipe.mutateAsync({
        id: rec.id,
        body: { is_active: !rec.is_active },
      });
      pushToast(t("toast.saved"), "success");
    } catch (err) {
      pushToast(
        localizeErrorMessage(err instanceof Error ? err.message : String(err), lang),
        "error",
      );
    }
  };

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    const locale = lang === "uk" ? "uk" : "en";
    const mult = sortDir === "asc" ? 1 : -1;
    return visibleRecipes
      .filter((r) => {
        if (
          effectiveCategoryFilter &&
          String(r.category_id ?? "") !== effectiveCategoryFilter
        ) {
          return false;
        }
        if (
          q &&
          !r.name.toLowerCase().includes(q) &&
          !r.category_name.toLowerCase().includes(q)
        ) {
          return false;
        }
        return true;
      })
      .sort((a, b) => {
        if (sortBy === "cost_price") return (a.cost_price - b.cost_price) * mult;
        if (sortBy === "sale_price") return (a.sale_price - b.sale_price) * mult;
        if (sortBy === "margin_percent") {
          const aVal = a.margin_percent ?? Number.NEGATIVE_INFINITY;
          const bVal = b.margin_percent ?? Number.NEGATIVE_INFINITY;
          if (aVal === bVal) return 0;
          return (aVal < bVal ? -1 : 1) * mult;
        }
        return a.name.localeCompare(b.name, locale, { sensitivity: "base" }) * mult;
      });
  }, [visibleRecipes, effectiveCategoryFilter, search, lang, sortBy, sortDir]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2.5">
          <div className="relative">
            <Search className="pointer-events-none absolute top-1/2 left-2.5 h-4 w-4 -translate-y-1/2 text-stone-400" />
            <input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder={t("rec.searchPlaceholder")}
              className="h-9 w-56 rounded-lg border border-stone-300 bg-white pr-3 pl-8 text-sm focus:border-espresso-700 focus:ring-2 focus:ring-espresso-700/15 focus:outline-none"
            />
          </div>

          <select
            value={effectiveCategoryFilter}
            onChange={(e) => setCategoryFilter(e.target.value)}
            className="h-9 rounded-lg border border-stone-300 bg-white px-3 text-sm focus:border-espresso-700 focus:outline-none"
          >
            <option value="">{t("rec.allCategories")}</option>
            {sortedCategories.map((c) => (
              <option key={c.id} value={String(c.id)}>
                {c.name}
              </option>
            ))}
          </select>

          <div className="inline-flex items-center gap-1">
            <select
              value={sortBy}
              onChange={(e) => setSortBy(e.target.value as RecipeSortField)}
              aria-label={t("table.sortBy")}
              className="h-9 rounded-lg border border-stone-300 bg-white px-2.5 text-sm focus:border-espresso-700 focus:outline-none"
            >
              <option value="name">{t("rec.sortName")}</option>
              <option value="cost_price">{t("rec.sortCost")}</option>
              <option value="sale_price">{t("rec.sortSale")}</option>
              <option value="margin_percent">{t("rec.sortMargin")}</option>
            </select>
            <button
              type="button"
              onClick={() => setSortDir((d) => (d === "asc" ? "desc" : "asc"))}
              className="grid h-9 w-9 place-items-center rounded-lg border border-stone-300 bg-white text-stone-700 hover:bg-stone-100"
              aria-label={t("table.sortBy")}
            >
              {sortDir === "asc" ? (
                <ArrowUp className="h-4 w-4" />
              ) : (
                <ArrowDown className="h-4 w-4" />
              )}
            </button>
          </div>

          <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs font-medium text-stone-600 select-none">
            <input
              type="checkbox"
              checked={showArchived}
              onChange={(e) => setShowArchived(e.target.checked)}
              className="h-3.5 w-3.5 rounded border-stone-300 accent-espresso-700"
            />
            {t("wh.showArchived")}
          </label>
        </div>

        <button
          type="button"
          onClick={() => {
            setEditingRecipe(null);
            setModalOpen(true);
          }}
          className="inline-flex items-center gap-1.5 rounded-lg bg-espresso-700 px-3.5 py-2 text-xs font-semibold text-white hover:bg-espresso-800"
        >
          <Plus className="h-4 w-4" />
          {t("rec.addRecipe")}
        </button>
      </div>

      {isLoading ? (
        <div className="rounded-xl border border-stone-200 bg-white p-8 text-center text-sm text-stone-500">
          {t("common.loading")}
        </div>
      ) : filtered.length === 0 ? (
        <div className="rounded-xl border border-stone-200 bg-white px-6 py-12 text-center shadow-xs">
          <h3 className="text-sm font-semibold text-stone-900">
            {t("rec.emptyTitle")}
          </h3>
          <p className="mt-1 text-sm text-stone-500">{t("rec.emptyText")}</p>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
          {filtered.map((rec) => {
            const marginBadge =
              rec.margin_percent == null
                ? "bg-stone-100 text-stone-600"
                : rec.margin_percent >= 50
                  ? "bg-emerald-50 text-emerald-700"
                  : rec.margin_percent >= 25
                    ? "bg-amber-50 text-amber-800"
                    : "bg-red-50 text-red-700";

            return (
              <div
                key={rec.id}
                className={`flex flex-col rounded-xl border border-stone-200 bg-white shadow-xs ${
                  rec.is_active ? "" : "opacity-65"
                }`}
              >
                <div className="flex items-start justify-between gap-2 border-b border-stone-200 px-4 py-3.5">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <h3 className="truncate text-base font-bold text-stone-900">
                        {rec.name}
                      </h3>
                      {!rec.is_active && (
                        <span className="shrink-0 rounded-full bg-stone-200 px-2 py-0.5 text-[10px] font-semibold text-stone-700">
                          {t("wh.archivedBadge")}
                        </span>
                      )}
                    </div>
                    {rec.category_name && (
                      <div className="text-xs text-stone-500">{rec.category_name}</div>
                    )}
                  </div>
                  <span
                    className={`shrink-0 rounded-full px-2.5 py-0.5 text-xs font-semibold ${marginBadge}`}
                  >
                    {rec.margin_percent != null ? `${rec.margin_percent}%` : "—"}
                  </span>
                </div>

                <div className="grid grid-cols-3 gap-2 border-b border-stone-200 bg-stone-50/80 px-4 py-2.5">
                  <div>
                    <div className="text-[11px] text-stone-500">
                      {t("rec.costPrice")}
                    </div>
                    <div className="text-sm font-bold text-stone-900">
                      {formatMoney(rec.cost_price, settings, lang)}
                    </div>
                  </div>
                  <div>
                    <div className="text-[11px] text-stone-500">
                      {t("rec.salePrice")}
                    </div>
                    <div className="text-sm font-bold text-stone-900">
                      {formatMoney(rec.sale_price, settings, lang)}
                    </div>
                  </div>
                  <div>
                    <div className="text-[11px] text-stone-500">
                      {t("rec.margin")}
                    </div>
                    <div
                      className={`text-sm font-bold ${
                        rec.margin >= 0 ? "text-emerald-700" : "text-red-700"
                      }`}
                    >
                      {formatMoney(rec.margin, settings, lang)}
                    </div>
                  </div>
                </div>

                <div className="flex-1 divide-y divide-dashed divide-stone-200/80 px-4 py-2.5">
                  {rec.ingredients.length === 0 ? (
                    <div className="py-2 text-xs text-stone-400">
                      {t("rec.noIngredients")}
                    </div>
                  ) : (
                    rec.ingredients.map((ing) => (
                      <div
                        key={ing.item_id}
                        className="flex items-baseline justify-between gap-2 py-1.5 text-xs"
                      >
                        <span className="text-stone-800">
                          {ing.item_name}{" "}
                          <span className="text-stone-400">
                            · {formatNumber(ing.quantity, lang)}{" "}
                            {unitLabel(ing.unit)}
                          </span>
                        </span>
                        <span className="shrink-0 text-stone-500">
                          {formatMoney(ing.line_cost, settings, lang)}
                        </span>
                      </div>
                    ))
                  )}
                </div>

                <div className="flex justify-end gap-2 border-t border-stone-100 px-4 py-2.5">
                  <button
                    type="button"
                    disabled={updateRecipe.isPending}
                    onClick={() => handleToggleArchive(rec)}
                    className="rounded-md border border-stone-300 bg-white px-3 py-1 text-xs font-medium text-stone-600 hover:bg-stone-100 disabled:opacity-50"
                  >
                    {rec.is_active ? t("wh.archiveBtn") : t("wh.restoreBtn")}
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setEditingRecipe(rec);
                      setModalOpen(true);
                    }}
                    className="rounded-md border border-stone-300 bg-white px-3 py-1 text-xs font-semibold text-stone-700 hover:bg-stone-100"
                  >
                    {t("wh.editBtn")}
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}

      <RecipeModal
        open={modalOpen}
        recipe={editingRecipe}
        onClose={() => setModalOpen(false)}
      />
    </div>
  );
}
