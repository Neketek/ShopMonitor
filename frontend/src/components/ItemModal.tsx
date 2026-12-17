import { useState, type FormEvent } from "react";
import { Boxes, Calculator, Plus, Trash2 } from "lucide-react";
import { Modal } from "./Modal";
import { CategorySelectWithCreate } from "./CategorySelectWithCreate";
import {
  useAppSettings,
  useCreateItem,
  useCreatePackage,
  useDeleteItem,
  useDeletePackage,
  usePackages,
  useUpdateItem,
} from "../lib/queries";
import { formatNumber } from "../lib/format";
import { useT } from "../lib/i18n";
import { useUiStore } from "../store/uiStore";
import type { Item, ItemType } from "../types/api";

interface StagedPackage {
  key: number;
  name: string;
  quantity_in_base: number;
}

let stagedPkgSeq = 1;

const PRESET_UNITS = ["g", "ml", "pcs", "portion"] as const;

interface ItemModalProps {
  open: boolean;
  item: Item | null;
  initialValues?: {
    name?: string;
    item_type?: ItemType;
    unit?: string;
    sale_price?: number | null;
  };
  onSaved?: (saved: Item) => void;
  onClose: () => void;
}

export function ItemModal(props: ItemModalProps) {
  if (!props.open) return null;
  const formKey = props.item
    ? `edit-${props.item.id}`
    : `new-${props.initialValues?.name ?? ""}-${props.initialValues?.item_type ?? ""}`;
  return <ItemModalForm key={formKey} {...props} />;
}

function ItemModalForm({
  open,
  item,
  initialValues,
  onSaved,
  onClose,
}: ItemModalProps) {
  const { t, lang, unitLabel } = useT();
  const { data: settings } = useAppSettings();
  const pushToast = useUiStore((s) => s.pushToast);

  const createItem = useCreateItem();
  const updateItem = useUpdateItem();
  const deleteItem = useDeleteItem();
  const createPackage = useCreatePackage();
  const deletePackage = useDeletePackage();
  const { data: existingPackages = [] } = usePackages(
    item ? { item_id: item.id } : {},
    { enabled: Boolean(item) },
  );

  const initType = item ? item.item_type : (initialValues?.item_type ?? "ingredient");
  const initUnit = item
    ? item.unit
    : (initialValues?.unit ?? (initType === "resale" ? "pcs" : "g"));
  const initUnitIsPreset = PRESET_UNITS.includes(initUnit as (typeof PRESET_UNITS)[number]);

  const [name, setName] = useState(item ? item.name : (initialValues?.name ?? ""));
  const [itemType, setItemType] = useState<ItemType>(initType);
  const [categoryId, setCategoryId] = useState(
    item?.category_id != null ? String(item.category_id) : "",
  );
  const [unitPreset, setUnitPreset] = useState<string>(
    initUnitIsPreset ? initUnit : "__custom",
  );
  const [customUnit, setCustomUnit] = useState(initUnitIsPreset ? "" : initUnit);
  const [currentStock, setCurrentStock] = useState(item ? String(item.current_stock) : "0");
  const [minStock, setMinStock] = useState(item ? String(item.min_stock) : "0");
  const [purchasePrice, setPurchasePrice] = useState(item ? String(item.purchase_price) : "0");
  const [salePrice, setSalePrice] = useState(
    item
      ? item.sale_price != null
        ? String(item.sale_price)
        : ""
      : initialValues?.sale_price != null
        ? String(initialValues.sale_price)
        : "",
  );
  const [notes, setNotes] = useState(item ? item.notes : "");
  const [packQty, setPackQty] = useState("");
  const [packTotal, setPackTotal] = useState("");
  const [newPkgName, setNewPkgName] = useState("");
  const [newPkgQty, setNewPkgQty] = useState("");
  const [stagedPackages, setStagedPackages] = useState<StagedPackage[]>([]);

  const isEdit = Boolean(item);
  const isUtility = itemType === "utility";
  const sym = settings?.currency_symbol || "$";
  const currentUnit = unitPreset === "__custom" ? customUnit.trim() : unitPreset;
  const itemPackages = item ? existingPackages.filter((p) => p.item_id === item.id) : [];
  const initialStockStr = item ? String(item.current_stock) : "0";
  const initialPurchaseStr = item ? String(item.purchase_price) : "0";

  const handleAddInlinePackage = async () => {
    const cleaned = newPkgName.trim();
    const qtyVal = Number(newPkgQty);
    if (!cleaned) {
      pushToast(t("val.nonEmptyName"), "error");
      return;
    }
    if (!Number.isFinite(qtyVal) || qtyVal <= 0) {
      pushToast(t("val.positiveQty"), "error");
      return;
    }
    if (isEdit && item) {
      try {
        await createPackage.mutateAsync({
          item_id: item.id,
          name: cleaned,
          quantity_in_base: qtyVal,
        });
        setNewPkgName("");
        setNewPkgQty("");
        pushToast(t("toast.saved"), "success");
      } catch (err) {
        pushToast(err instanceof Error ? err.message : String(err), "error");
      }
    } else {
      if (stagedPackages.some((p) => p.name.toLowerCase() === cleaned.toLowerCase())) {
        pushToast(t("val.duplicatePackName"), "error");
        return;
      }
      setStagedPackages((prev) => [
        ...prev,
        { key: stagedPkgSeq++, name: cleaned, quantity_in_base: qtyVal },
      ]);
      setNewPkgName("");
      setNewPkgQty("");
    }
  };

  const handleRemoveExistingPackage = async (pkgId: number) => {
    if (!window.confirm(t("pkg.confirmDelete"))) return;
    try {
      await deletePackage.mutateAsync(pkgId);
      pushToast(t("toast.deleted"), "success");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
    }
  };

  const handleApplyPack = () => {
    if (packQty.trim() === "" || packTotal.trim() === "") return;
    const pq = Number(packQty);
    const pt = Number(packTotal);
    if (Number.isFinite(pq) && pq > 0 && Number.isFinite(pt) && pt >= 0) {
      setPurchasePrice(String(Number((pt / pq).toFixed(6))));
    }
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    const cleanedName = name.trim();
    const unit = unitPreset === "__custom" ? customUnit.trim() : unitPreset;
    if (!cleanedName || !unit) {
      pushToast(t("val.nonEmptyName"), "error");
      return;
    }

    const stockChanged = !isEdit || (!isUtility && currentStock.trim() !== initialStockStr);
    const purchaseChanged = !isEdit || purchasePrice.trim() !== initialPurchaseStr;
    const stockNum = isUtility ? 0 : Number(currentStock || 0);
    const minStockNum = isUtility ? 0 : Number(minStock || 0);
    const purchaseRaw = purchasePrice.trim();
    const purchaseNum = purchaseRaw === "" ? NaN : Number(purchaseRaw);
    const saleRaw = salePrice.trim();
    const saleNum = saleRaw === "" ? null : Number(saleRaw);

    if (
      (stockChanged && (!Number.isFinite(stockNum) || stockNum < 0)) ||
      !Number.isFinite(minStockNum) ||
      minStockNum < 0 ||
      (purchaseChanged && (!Number.isFinite(purchaseNum) || purchaseNum < 0)) ||
      (saleNum !== null && (!Number.isFinite(saleNum) || saleNum < 0))
    ) {
      pushToast(t("val.nonNegativeAmount"), "error");
      return;
    }

    const parsedCatId = categoryId ? Number(categoryId) : null;
    try {
      let saved: Item;
      let pkgFailed = false;
      if (isEdit && item) {
        saved = await updateItem.mutateAsync({
          id: item.id,
          body: {
            name: cleanedName,
            item_type: itemType,
            category_id: parsedCatId,
            clear_category: parsedCatId === null,
            unit,
            ...(stockChanged ? { current_stock: stockNum } : {}),
            min_stock: minStockNum,
            ...(purchaseChanged ? { purchase_price: purchaseNum } : {}),
            sale_price: saleNum,
            clear_sale_price: saleNum === null,
            notes: notes.trim(),
          },
        });
      } else {
        saved = await createItem.mutateAsync({
          name: cleanedName,
          item_type: itemType,
          category_id: parsedCatId,
          unit,
          current_stock: stockNum,
          min_stock: minStockNum,
          purchase_price: purchaseNum,
          sale_price: saleNum,
          notes: notes.trim(),
        });
        if (!isUtility && stagedPackages.length > 0) {
          for (const sp of stagedPackages) {
            try {
              await createPackage.mutateAsync({
                item_id: saved.id,
                name: sp.name,
                quantity_in_base: sp.quantity_in_base,
              });
            } catch (pkgErr) {
              pkgFailed = true;
              pushToast(
                pkgErr instanceof Error ? pkgErr.message : String(pkgErr),
                "error",
              );
            }
          }
        }
      }
      if (!pkgFailed) {
        pushToast(t("toast.saved"), "success");
      }
      onSaved?.(saved);
      onClose();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
    }
  };

  const handleDelete = async () => {
    if (!item || !window.confirm(t("common.confirmDelete"))) return;
    try {
      await deleteItem.mutateAsync(item.id);
      pushToast(t("toast.deleted"), "success");
      onClose();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), "error");
    }
  };

  const isPending =
    createItem.isPending ||
    updateItem.isPending ||
    deleteItem.isPending ||
    createPackage.isPending ||
    deletePackage.isPending;

  return (
    <Modal
      open={open}
      title={isEdit ? t("itemModal.editTitle") : t("itemModal.createTitle")}
      onClose={onClose}
    >
      <form noValidate onSubmit={handleSubmit} className="space-y-4">
        <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2">
          <div className="sm:col-span-2">
            <label className="mb-1 block text-xs font-semibold text-stone-600">
              {t("itemModal.name")}
            </label>
            <input
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="h-9 w-full rounded-lg border border-stone-300 bg-white px-3 text-sm focus:border-espresso-700 focus:ring-2 focus:ring-espresso-700/15 focus:outline-none"
            />
          </div>

          <div>
            <label className="mb-1 block text-xs font-semibold text-stone-600">
              {t("itemModal.type")}
            </label>
            <select
              value={itemType}
              onChange={(e) => {
                const next = e.target.value as ItemType;
                setItemType(next);
                if (next === "utility" && unitPreset === "g") {
                  setUnitPreset("portion");
                }
              }}
              className="h-9 w-full rounded-lg border border-stone-300 bg-white px-2.5 text-sm focus:border-espresso-700 focus:ring-2 focus:ring-espresso-700/15 focus:outline-none"
            >
              <option value="ingredient">{t("type.ingredient")}</option>
              <option value="consumable">{t("type.consumable")}</option>
              <option value="resale">{t("type.resale")}</option>
              <option value="utility">{t("type.utility")}</option>
            </select>
          </div>

          <div>
            <label className="mb-1 block text-xs font-semibold text-stone-600">
              {t("itemModal.subcategory")}
            </label>
            <CategorySelectWithCreate
              value={categoryId}
              onChange={setCategoryId}
            />
          </div>

          <div className="sm:col-span-2">
            <label className="mb-1 block text-xs font-semibold text-stone-600">
              {t("itemModal.unit")}
            </label>
            <div className="flex gap-2">
              <select
                value={unitPreset}
                onChange={(e) => setUnitPreset(e.target.value)}
                className="h-9 flex-1 rounded-lg border border-stone-300 bg-white px-2.5 text-sm focus:border-espresso-700 focus:ring-2 focus:ring-espresso-700/15 focus:outline-none"
              >
                {PRESET_UNITS.map((u) => (
                  <option key={u} value={u}>
                    {unitLabel(u)} ({u})
                  </option>
                ))}
                <option value="__custom">{t("itemModal.unitCustom")}</option>
              </select>
              {unitPreset === "__custom" && (
                <input
                  required
                  value={customUnit}
                  onChange={(e) => setCustomUnit(e.target.value)}
                  placeholder="kg..."
                  className="h-9 w-24 rounded-lg border border-stone-300 bg-white px-2.5 text-sm focus:border-espresso-700 focus:outline-none"
                />
              )}
            </div>
            {isEdit && item && itemPackages.length > 0 && currentUnit && currentUnit !== item.unit && (
              <p className="mt-1.5 text-[11px] font-medium text-amber-700">
                {t("itemModal.unitChangeWarn")}
              </p>
            )}
          </div>

          {isUtility ? (
            <div className="space-y-1.5 rounded-lg border border-purple-200 bg-purple-50 px-3 py-2 text-xs text-purple-900 sm:col-span-2">
              <div>{t("itemModal.utilityHint")}</div>
              {isEdit && itemPackages.length > 0 && (
                <div className="font-medium text-amber-800">
                  {t("itemModal.utilityDropPkgs")}
                </div>
              )}
            </div>
          ) : (
            <>
              <div>
                <label className="mb-1 block text-xs font-semibold text-stone-600">
                  {t("itemModal.stock")}
                </label>
                <input
                  type="number"
                  step="any"
                  min={isEdit && item && item.current_stock < 0 && currentStock.trim() === initialStockStr ? undefined : "0"}
                  value={currentStock}
                  onChange={(e) => setCurrentStock(e.target.value)}
                  className="h-9 w-full rounded-lg border border-stone-300 bg-white px-3 text-sm focus:border-espresso-700 focus:ring-2 focus:ring-espresso-700/15 focus:outline-none"
                />
              </div>

              <div>
                <label className="mb-1 block text-xs font-semibold text-stone-600">
                  {t("itemModal.minStock")}
                </label>
                <input
                  type="number"
                  step="any"
                  min="0"
                  value={minStock}
                  onChange={(e) => setMinStock(e.target.value)}
                  className="h-9 w-full rounded-lg border border-stone-300 bg-white px-3 text-sm focus:border-espresso-700 focus:ring-2 focus:ring-espresso-700/15 focus:outline-none"
                />
              </div>
            </>
          )}

          <div>
            <label className="mb-1 block text-xs font-semibold text-stone-600">
              {t("itemModal.purchasePrice")} ({sym})
            </label>
            <input
              type="number"
              step="any"
              min="0"
              required
              value={purchasePrice}
              onChange={(e) => setPurchasePrice(e.target.value)}
              className="h-9 w-full rounded-lg border border-stone-300 bg-white px-3 text-sm focus:border-espresso-700 focus:ring-2 focus:ring-espresso-700/15 focus:outline-none"
            />
          </div>

          <div>
            <label className="mb-1 block text-xs font-semibold text-stone-600">
              {t("itemModal.salePrice")} ({sym})
            </label>
            <input
              type="number"
              step="any"
              min="0"
              value={salePrice}
              onChange={(e) => setSalePrice(e.target.value)}
              className="h-9 w-full rounded-lg border border-stone-300 bg-white px-3 text-sm focus:border-espresso-700 focus:ring-2 focus:ring-espresso-700/15 focus:outline-none"
            />
          </div>

          {/* Packages / Containers manager (for stock-tracked items) */}
          {!isUtility && (
            <div className="rounded-lg border border-stone-200 bg-stone-50/70 p-3 sm:col-span-2">
              <div className="mb-1 flex items-center gap-1.5 text-xs font-semibold text-stone-800">
                <Boxes className="h-3.5 w-3.5 text-espresso-700" />
                <span>{t("pkg.sectionTitle")}</span>
              </div>
              <p className="mb-2.5 text-[11px] text-stone-500">
                {t("pkg.sectionHint")}
              </p>

              {/* Existing or staged package chips */}
              {(isEdit ? itemPackages : stagedPackages).length > 0 && (
                <div className="mb-2.5 flex flex-wrap gap-1.5">
                  {isEdit && item
                    ? itemPackages.map((pkg) => (
                        <span
                          key={pkg.id}
                          className="inline-flex items-center gap-1.5 rounded-full border border-stone-200 bg-white px-2.5 py-1 text-xs font-medium text-stone-800"
                        >
                          <span>{pkg.name}</span>
                          <span className="text-stone-400">
                            = {formatNumber(pkg.quantity_in_base, lang)}{" "}
                            {unitLabel(item.unit)}
                          </span>
                          <button
                            type="button"
                            onClick={() => handleRemoveExistingPackage(pkg.id)}
                            disabled={deletePackage.isPending}
                            className="text-stone-400 hover:text-red-600"
                            title={t("wh.deleteBtn")}
                          >
                            <Trash2 className="h-3 w-3" />
                          </button>
                        </span>
                      ))
                    : stagedPackages.map((pkg) => (
                        <span
                          key={pkg.key}
                          className="inline-flex items-center gap-1.5 rounded-full border border-stone-200 bg-white px-2.5 py-1 text-xs font-medium text-stone-800"
                        >
                          <span>{pkg.name}</span>
                          <span className="text-stone-400">
                            = {formatNumber(pkg.quantity_in_base, lang)}{" "}
                            {currentUnit ? unitLabel(currentUnit) : ""}
                          </span>
                          <button
                            type="button"
                            onClick={() =>
                              setStagedPackages((prev) =>
                                prev.filter((p) => p.key !== pkg.key),
                              )
                            }
                            className="text-stone-400 hover:text-red-600"
                            title={t("wh.deleteBtn")}
                          >
                            <Trash2 className="h-3 w-3" />
                          </button>
                        </span>
                      ))}
                </div>
              )}

              <div className="flex flex-wrap items-center gap-2">
                <input
                  value={newPkgName}
                  onChange={(e) => setNewPkgName(e.target.value)}
                  placeholder={t("pkg.namePlaceholder")}
                  className="h-8 min-w-[160px] flex-1 rounded-lg border border-stone-300 bg-white px-2.5 text-xs focus:border-espresso-700 focus:outline-none"
                />
                <input
                  type="number"
                  step="any"
                  min="0.0001"
                  value={newPkgQty}
                  onChange={(e) => setNewPkgQty(e.target.value)}
                  placeholder={`${t("pkg.size")} (${currentUnit ? unitLabel(currentUnit) : "ml"})`}
                  className="h-8 w-36 rounded-lg border border-stone-300 bg-white px-2.5 text-xs focus:border-espresso-700 focus:outline-none"
                />
                <button
                  type="button"
                  onClick={handleAddInlinePackage}
                  disabled={createPackage.isPending}
                  className="inline-flex h-8 items-center gap-1 rounded-lg border border-stone-300 bg-white px-3 text-xs font-semibold text-stone-700 hover:bg-stone-100 disabled:opacity-50"
                >
                  <Plus className="h-3.5 w-3.5" />
                  {t("pkg.addBtn")}
                </button>
              </div>
            </div>
          )}

          {/* Pack-to-unit helper */}
          <div className="rounded-lg border border-stone-200 bg-espresso-50 p-3 sm:col-span-2">
            <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-espresso-700">
              <Calculator className="h-3.5 w-3.5" />
              <span>{t("itemModal.packHelperTitle")}</span>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <input
                type="number"
                step="any"
                min="0.0001"
                value={packQty}
                onChange={(e) => setPackQty(e.target.value)}
                placeholder={`${t("itemModal.packQty")} (1000)`}
                className="h-8 w-40 rounded-lg border border-stone-300 bg-white px-2.5 text-xs focus:border-espresso-700 focus:outline-none"
              />
              <input
                type="number"
                step="any"
                min="0"
                value={packTotal}
                onChange={(e) => setPackTotal(e.target.value)}
                placeholder={`${t("itemModal.packTotal")} (${sym})`}
                className="h-8 w-36 rounded-lg border border-stone-300 bg-white px-2.5 text-xs focus:border-espresso-700 focus:outline-none"
              />
              <button
                type="button"
                onClick={handleApplyPack}
                className="h-8 rounded-lg border border-stone-300 bg-white px-3 text-xs font-semibold text-stone-700 hover:bg-stone-100"
              >
                {t("itemModal.applyPack")}
              </button>
            </div>
          </div>

          <div className="sm:col-span-2">
            <label className="mb-1 block text-xs font-semibold text-stone-600">
              {t("itemModal.notes")}
            </label>
            <textarea
              rows={2}
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              className="w-full rounded-lg border border-stone-300 bg-white px-3 py-2 text-sm focus:border-espresso-700 focus:ring-2 focus:ring-espresso-700/15 focus:outline-none"
            />
          </div>
        </div>

        <div className="flex items-center justify-end gap-2 border-t border-stone-200 pt-4">
          {isEdit && (
            <button
              type="button"
              onClick={handleDelete}
              disabled={isPending}
              className="mr-auto rounded-lg border border-red-200 bg-red-50 px-3.5 py-2 text-xs font-semibold text-red-700 hover:bg-red-100 disabled:opacity-50"
            >
              {t("wh.deleteBtn")}
            </button>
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
  );
}
