import { useMemo, useState, type FormEvent } from "react";
import { Plus, Trash2 } from "lucide-react";
import { Modal } from "./Modal";
import { ConfirmModal } from "./ConfirmModal";
import { CategorySelectWithCreate } from "./CategorySelectWithCreate";
import { DecimalInput } from "./DecimalInput";
import { SearchableItemSelect } from "./SearchableItemSelect";
import {
  useAppSettings,
  useCreateRecipe,
  useDeleteRecipe,
  useItems,
  useUpdateRecipe,
} from "../lib/queries";
import { formatMoney, formatNumber, safeFiniteNumber } from "../lib/format";
import { localizeErrorMessage } from "../lib/errors";
import { useT } from "../lib/i18n";
import { useUiStore } from "../store/uiStore";
import type { Recipe } from "../types/api";

interface DraftRow {
  key: number;
  item_id: string;
  quantity: string;
}

interface RecipeModalProps {
  open: boolean;
  recipe: Recipe | null;
  initialValues?: {
    name?: string;
    category_id?: number | null;
    sale_price?: number;
  };
  onSaved?: (saved: Recipe) => void;
  onClose: () => void;
}

let rowSeq = 1;

export function RecipeModal(props: RecipeModalProps) {
  if (!props.open) return null;
  const formKey = props.recipe
    ? `edit-${props.recipe.id}`
    : `new-${props.initialValues?.name ?? ""}-${props.initialValues?.sale_price ?? ""}`;
  return <RecipeModalForm key={formKey} {...props} />;
}

function RecipeModalForm({
  open,
  recipe,
  initialValues,
  onSaved,
  onClose,
}: RecipeModalProps) {
  const { t, unitLabel, lang } = useT();
  const { data: settings } = useAppSettings();
  const { data: items = [] } = useItems();
  const pushToast = useUiStore((s) => s.pushToast);

  const createRecipe = useCreateRecipe();
  const updateRecipe = useUpdateRecipe();
  const deleteRecipe = useDeleteRecipe();

  const [name, setName] = useState(recipe ? recipe.name : (initialValues?.name ?? ""));
  const [categoryId, setCategoryId] = useState(
    recipe
      ? recipe.category_id != null
        ? String(recipe.category_id)
        : ""
      : initialValues?.category_id != null
        ? String(initialValues.category_id)
        : "",
  );
  const [salePrice, setSalePrice] = useState(
    recipe
      ? String(recipe.sale_price)
      : initialValues?.sale_price != null
        ? String(initialValues.sale_price)
        : "0",
  );
  const [notes, setNotes] = useState(recipe ? recipe.notes : "");
  const [rows, setRows] = useState<DraftRow[]>(() =>
    recipe
      ? recipe.ingredients.map((ing) => ({
          key: rowSeq++,
          item_id: String(ing.item_id),
          quantity: String(ing.quantity),
        }))
      : [],
  );
  const [validationError, setValidationError] = useState<string | null>(null);
  const [submitted, setSubmitted] = useState(false);

  const selectableItems = useMemo(() => {
    const existingIds = new Set(
      recipe ? recipe.ingredients.map((ing) => ing.item_id) : [],
    );
    return items.filter((i) => i.is_active || existingIds.has(i.id));
  }, [items, recipe]);
  const itemById = useMemo(
    () => new Map(items.map((i) => [i.id, i])),
    [items],
  );

  const liveTotals = useMemo(() => {
    let cost = 0;
    for (const row of rows) {
      const item = itemById.get(Number(row.item_id));
      const qty = Number(row.quantity);
      if (item && qty > 0) {
        cost += qty * item.purchase_price;
      }
    }
    const sale = safeFiniteNumber(salePrice, 0);
    const margin = sale - cost;
    const pct = sale > 0 ? (margin / sale) * 100 : null;
    return { cost, margin, pct };
  }, [rows, itemById, salePrice]);

  const disabledIds = useMemo(() => {
    const ids = new Set(rows.map((r) => Number(r.item_id)).filter((id) => id > 0));
    for (const it of selectableItems) {
      if (!it.is_active) ids.add(it.id);
    }
    return ids;
  }, [rows, selectableItems]);

  const isEdit = Boolean(recipe);
  const sym = settings?.currency_symbol || "$";

  const addRow = () => {
    setValidationError(null);
    setRows((prev) => [...prev, { key: rowSeq++, item_id: "", quantity: "" }]);
  };

  const updateRow = (key: number, field: "item_id" | "quantity", value: string) => {
    setValidationError(null);
    setRows((prev) =>
      prev.map((r) => (r.key === key ? { ...r, [field]: value } : r)),
    );
  };

  const [removeIngredientTarget, setRemoveIngredientTarget] = useState<{
    key: number;
    itemName: string;
    quantity: string;
    unit: string;
  } | null>(null);

  const removeRow = (key: number) => {
    setValidationError(null);
    setRows((prev) => prev.filter((r) => r.key !== key));
  };

  const isQtyInvalid = (raw: string): boolean => {
    const trimmed = raw.trim();
    if (trimmed === "") return true;
    const num = Number(trimmed);
    return !Number.isFinite(num) || num <= 0;
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setSubmitted(true);

    const cleanedName = name.trim();
    if (!cleanedName) {
      setValidationError(t("val.nonEmptyName"));
      return;
    }

    const parsedSale = salePrice.trim() === "" ? NaN : Number(salePrice);
    if (!Number.isFinite(parsedSale) || parsedSale < 0) {
      setValidationError(t("val.nonNegativeAmount"));
      return;
    }

    for (const row of rows) {
      if (!row.item_id || Number(row.item_id) <= 0) {
        setValidationError(t("recModal.errMissingItem"));
        return;
      }
      if (isQtyInvalid(row.quantity)) {
        setValidationError(t("recModal.errInvalidQty"));
        return;
      }
    }

    setValidationError(null);
    const ingredients = rows.map((r) => ({
      item_id: Number(r.item_id),
      quantity: Number(r.quantity),
    }));

    const parsedCatId = categoryId ? Number(categoryId) : null;
    const payload = {
      name: cleanedName,
      category_id: parsedCatId,
      sale_price: parsedSale,
      notes: notes.trim(),
      ingredients,
    };

    try {
      let saved: Recipe;
      if (isEdit && recipe) {
        saved = await updateRecipe.mutateAsync({
          id: recipe.id,
          body: { ...payload, clear_category: parsedCatId === null },
        });
      } else {
        saved = await createRecipe.mutateAsync(payload);
      }
      pushToast(t("toast.saved"), "success");
      onSaved?.(saved);
      onClose();
    } catch (err) {
      pushToast(
        localizeErrorMessage(err instanceof Error ? err.message : String(err), lang),
        "error",
      );
    }
  };

  const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false);

  const handleConfirmDelete = async () => {
    if (!recipe) return;
    try {
      await deleteRecipe.mutateAsync(recipe.id);
      setConfirmDeleteOpen(false);
      pushToast(t("toast.deleted"), "success");
      onClose();
    } catch (err) {
      setConfirmDeleteOpen(false);
      pushToast(
        localizeErrorMessage(err instanceof Error ? err.message : String(err), lang),
        "error",
      );
    }
  };

  const handleToggleArchive = async () => {
    if (!recipe) return;
    try {
      const saved = await updateRecipe.mutateAsync({
        id: recipe.id,
        body: { is_active: !recipe.is_active },
      });
      pushToast(t("toast.saved"), "success");
      onSaved?.(saved);
      onClose();
    } catch (err) {
      pushToast(
        localizeErrorMessage(err instanceof Error ? err.message : String(err), lang),
        "error",
      );
    }
  };

  const isPending = createRecipe.isPending || updateRecipe.isPending || deleteRecipe.isPending;

  return (
    <>
      <Modal
        open={open}
        title={isEdit ? t("recModal.editTitle") : t("recModal.createTitle")}
        onClose={onClose}
      >
      <form noValidate onSubmit={handleSubmit} className="space-y-4">
        <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs font-semibold text-stone-600">
              {t("recModal.name")}
            </label>
            <input
              required
              value={name}
              onChange={(e) => {
                setName(e.target.value);
                setValidationError(null);
              }}
              placeholder={t("recModal.namePlaceholder")}
              className="h-9 w-full rounded-lg border border-stone-300 bg-white px-3 text-sm focus:border-espresso-700 focus:ring-2 focus:ring-espresso-700/15 focus:outline-none"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold text-stone-600">
              {t("recModal.category")}
            </label>
            <CategorySelectWithCreate
              value={categoryId}
              onChange={setCategoryId}
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold text-stone-600">
              {t("recModal.salePrice")} ({sym})
            </label>
            <DecimalInput
              required
              value={salePrice}
              onValueChange={(val) => {
                setSalePrice(val);
                setValidationError(null);
              }}
              className="h-9 w-full rounded-lg border border-stone-300 bg-white px-3 text-sm focus:border-espresso-700 focus:ring-2 focus:ring-espresso-700/15 focus:outline-none"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold text-stone-600">
              {t("recModal.notes")}
            </label>
            <input
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              className="h-9 w-full rounded-lg border border-stone-300 bg-white px-3 text-sm focus:border-espresso-700 focus:ring-2 focus:ring-espresso-700/15 focus:outline-none"
            />
          </div>
        </div>

        <div className="space-y-2 pt-1">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-stone-600">
              {t("recModal.ingredients")}
            </span>
            <button
              type="button"
              onClick={addRow}
              className="inline-flex items-center gap-1 rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 text-xs font-semibold text-stone-700 hover:bg-stone-100"
            >
              <Plus className="h-3.5 w-3.5" />
              {t("recModal.addIngredient")}
            </button>
          </div>

          {rows.length === 0 ? (
            <div className="rounded-lg border border-dashed border-stone-300 bg-stone-50/70 px-3 py-3 text-center text-xs text-stone-500">
              {t("recModal.emptyIngredientsHint")}
            </div>
          ) : (
            <div className="space-y-2">
              {rows.map((row) => {
                const selected = itemById.get(Number(row.item_id));
                const qty = Number(row.quantity);
                const lineCost =
                  selected && qty > 0 ? qty * selected.purchase_price : null;
                const qtyEnteredInvalid =
                  row.quantity.trim() !== "" && isQtyInvalid(row.quantity);
                const showQtyError =
                  qtyEnteredInvalid || (submitted && isQtyInvalid(row.quantity));
                return (
                  <div
                    key={row.key}
                    className="grid grid-cols-[1fr_95px_34px] items-center gap-2 sm:grid-cols-[1fr_105px_85px_34px]"
                  >
                    <SearchableItemSelect
                      items={selectableItems}
                      value={row.item_id}
                      disabledIds={disabledIds}
                      settings={settings}
                      placeholder={t("recModal.selectItem")}
                      onChange={(val) => updateRow(row.key, "item_id", val)}
                    />
                    <DecimalInput
                      required
                      value={row.quantity}
                      onValueChange={(val) => updateRow(row.key, "quantity", val)}
                      placeholder={t("recModal.qty")}
                      className={`h-9 rounded-lg border bg-white px-2.5 text-sm focus:outline-none ${
                        showQtyError
                          ? "border-red-500 ring-2 ring-red-500/15 focus:border-red-600"
                          : "border-stone-300 focus:border-espresso-700"
                      }`}
                    />
                    <div className="hidden text-right text-xs font-medium text-stone-500 sm:block">
                      {lineCost != null ? formatMoney(lineCost, settings, lang) : "—"}
                    </div>
                    <button
                      type="button"
                      onClick={() => {
                        if (!selected) {
                          removeRow(row.key);
                          return;
                        }
                        setRemoveIngredientTarget({
                          key: row.key,
                          itemName: selected.name,
                          quantity: row.quantity,
                          unit: selected.unit,
                        });
                      }}
                      aria-label={t("wh.deleteBtn")}
                      className="grid h-9 w-9 place-items-center rounded-lg border border-stone-200 text-stone-500 hover:bg-red-50 hover:text-red-700"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                );
              })}
            </div>
          )}

          {validationError && (
            <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs font-medium text-red-700">
              {validationError}
            </div>
          )}

          <div className="mt-3 grid grid-cols-3 gap-3 rounded-lg border border-espresso-200 bg-espresso-100/70 p-3">
            <div>
              <div className="text-[11px] text-stone-600">{t("rec.costPrice")}</div>
              <div className="text-sm font-bold text-stone-900">
                {formatMoney(liveTotals.cost, settings, lang)}
              </div>
            </div>
            <div>
              <div className="text-[11px] text-stone-600">{t("rec.margin")}</div>
              <div
                className={`text-sm font-bold ${
                  liveTotals.margin >= 0 ? "text-emerald-700" : "text-red-700"
                }`}
              >
                {formatMoney(liveTotals.margin, settings, lang)}
              </div>
            </div>
            <div>
              <div className="text-[11px] text-stone-600">{t("rec.margin")} %</div>
              <div className="text-sm font-bold text-stone-900">
                {liveTotals.pct != null ? `${liveTotals.pct.toFixed(1)}%` : "—"}
              </div>
            </div>
          </div>
        </div>

        <div className="flex items-center justify-end gap-2 border-t border-stone-200 pt-4">
          {isEdit && recipe && (
            <div className="mr-auto flex items-center gap-2">
              <button
                type="button"
                onClick={() => setConfirmDeleteOpen(true)}
                disabled={isPending}
                className="rounded-lg border border-red-200 bg-red-50 px-3.5 py-2 text-xs font-semibold text-red-700 hover:bg-red-100 disabled:opacity-50"
              >
                {t("wh.deleteBtn")}
              </button>
              <button
                type="button"
                onClick={handleToggleArchive}
                disabled={isPending}
                className="rounded-lg border border-stone-300 bg-white px-3.5 py-2 text-xs font-semibold text-stone-700 hover:bg-stone-100 disabled:opacity-50"
              >
                {recipe.is_active ? t("wh.archiveBtn") : t("wh.restoreBtn")}
              </button>
            </div>
          )}
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-stone-300 bg-white px-4 py-2 text-xs font-semibold text-stone-700 hover:bg-stone-100"
          >
            {t("common.cancel")}
          </button>
          <button
            type="submit"
            disabled={isPending}
            className="rounded-lg bg-espresso-700 px-4 py-2 text-xs font-semibold text-white hover:bg-espresso-800 disabled:opacity-50"
          >
            {t("common.save")}
          </button>
        </div>
      </form>
      </Modal>
      <ConfirmModal
        open={confirmDeleteOpen && Boolean(recipe)}
        title={t("confirm.deleteRecipe.title")}
        subject={recipe?.name}
        details={[
          t("confirm.deleteRecipe.d1"),
          t("confirm.deleteRecipe.d2"),
          t("confirm.deleteRecipe.d3"),
        ]}
        warningNote={t("confirm.permanentNote")}
        confirmLabel={t("wh.deleteBtn")}
        variant="danger"
        isPending={deleteRecipe.isPending}
        onConfirm={handleConfirmDelete}
        onClose={() => setConfirmDeleteOpen(false)}
      />
      <ConfirmModal
        open={Boolean(removeIngredientTarget)}
        title={t("confirm.removeRecipeIngredient.title")}
        subject={
          removeIngredientTarget
            ? `${removeIngredientTarget.itemName}${
                removeIngredientTarget.quantity.trim() !== "" &&
                Number.isFinite(Number(removeIngredientTarget.quantity))
                  ? ` (${formatNumber(Number(removeIngredientTarget.quantity), lang)} ${unitLabel(removeIngredientTarget.unit)})`
                  : ` (${unitLabel(removeIngredientTarget.unit)})`
              }`
            : undefined
        }
        details={[
          t("confirm.removeRecipeIngredient.d1"),
          t("confirm.removeRecipeIngredient.d2"),
          t("confirm.removeRecipeIngredient.d3"),
        ]}
        warningNote={t("confirm.removeRecipeIngredient.note")}
        confirmLabel={t("wh.deleteBtn")}
        variant="warning"
        onConfirm={() => {
          if (removeIngredientTarget) {
            removeRow(removeIngredientTarget.key);
            setRemoveIngredientTarget(null);
          }
        }}
        onClose={() => setRemoveIngredientTarget(null)}
      />
    </>
  );
}
