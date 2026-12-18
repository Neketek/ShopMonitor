import { useRef, useState, type FormEvent } from "react";
import { Boxes, Calculator, Plus, Trash2 } from "lucide-react";
import { Modal } from "./Modal";
import { ConfirmModal } from "./ConfirmModal";
import { CategorySelectWithCreate } from "./CategorySelectWithCreate";
import { DecimalInput } from "./DecimalInput";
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
import { localizeErrorMessage } from "../lib/errors";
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
  const [savedItem, setSavedItem] = useState<Item | null>(null);
  const effectiveItem = savedItem ?? item;
  const submittingRef = useRef(false);

  const { data: fetchedPackages } = usePackages(
    effectiveItem ? { item_id: effectiveItem.id } : {},
    { enabled: Boolean(effectiveItem) },
  );
  const existingPackages = fetchedPackages ?? effectiveItem?.packages ?? [];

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
  const [pendingDeletePkgIds, setPendingDeletePkgIds] = useState<number[]>([]);

  const isEdit = Boolean(effectiveItem);
  const isUtility = itemType === "utility";
  const sym = settings?.currency_symbol || "$";
  const currentUnit = unitPreset === "__custom" ? customUnit.trim() : unitPreset;
  const itemPackages = effectiveItem
    ? existingPackages.filter((p) => p.item_id === effectiveItem.id)
    : [];
  const visibleExistingPackages = itemPackages.filter(
    (p) => !pendingDeletePkgIds.includes(p.id),
  );
  const isUnitLocked = Boolean(
    isEdit &&
      effectiveItem &&
      (effectiveItem.used_in_recipes > 0 ||
        itemPackages.length > 0 ||
        Math.abs(effectiveItem.current_stock) > 1e-9),
  );
  const initialStockNum = effectiveItem ? effectiveItem.current_stock : 0;
  const initialPurchaseNum = effectiveItem ? effectiveItem.purchase_price : 0;
  const initialSaleNum = effectiveItem ? effectiveItem.sale_price : null;

  const handleAddInlinePackage = () => {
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
    const lower = cleaned.toLowerCase();
    const isDuplicate =
      visibleExistingPackages.some((p) => p.name.toLowerCase() === lower) ||
      stagedPackages.some((p) => p.name.toLowerCase() === lower);
    if (isDuplicate) {
      pushToast(t("val.duplicatePackName"), "error");
      return;
    }
    setStagedPackages((prev) => [
      ...prev,
      { key: stagedPkgSeq++, name: cleaned, quantity_in_base: qtyVal },
    ]);
    setNewPkgName("");
    setNewPkgQty("");
  };

  const handleMarkRemoveExistingPackage = (pkgId: number) => {
    setPendingDeletePkgIds((prev) =>
      prev.includes(pkgId) ? prev : [...prev, pkgId],
    );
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
    if (submittingRef.current) return;
    const cleanedName = name.trim();
    const unit =
      isUnitLocked && effectiveItem
        ? effectiveItem.unit
        : unitPreset === "__custom"
          ? customUnit.trim()
          : unitPreset;
    if (!cleanedName) {
      pushToast(t("val.nonEmptyName"), "error");
      return;
    }
    if (!unit) {
      pushToast(t("val.nonEmptyUnit"), "error");
      return;
    }

    const stockRaw = currentStock.trim();
    if (!isUtility && isEdit && stockRaw === "") {
      pushToast(t("val.validStock"), "error");
      return;
    }
    const stockNum = isUtility ? 0 : stockRaw === "" ? 0 : Number(stockRaw);
    const minStockNum = isUtility ? 0 : Number(minStock || 0);
    const purchaseRaw = purchasePrice.trim();
    const purchaseNum = purchaseRaw === "" ? Number.NaN : Number(purchaseRaw);
    const saleRaw = salePrice.trim();
    const saleNum = saleRaw === "" ? null : Number(saleRaw);

    const stockChanged =
      !isEdit ||
      (!isUtility &&
        (!Number.isFinite(stockNum) || Math.abs(stockNum - initialStockNum) > 1e-9));
    const purchaseChanged =
      !isEdit ||
      !Number.isFinite(purchaseNum) ||
      Math.abs(purchaseNum - initialPurchaseNum) > 1e-9;
    const saleChanged =
      !isEdit ||
      (saleNum === null) !== (initialSaleNum === null) ||
      (saleNum !== null &&
        initialSaleNum !== null &&
        (!Number.isFinite(saleNum) || Math.abs(saleNum - initialSaleNum) > 1e-9));

    if (
      (stockChanged && (!Number.isFinite(stockNum) || stockNum < 0)) ||
      !Number.isFinite(minStockNum) ||
      minStockNum < 0 ||
      (purchaseChanged && (!Number.isFinite(purchaseNum) || purchaseNum < 0)) ||
      (saleChanged && saleNum !== null && (!Number.isFinite(saleNum) || saleNum < 0))
    ) {
      pushToast(t("val.nonNegativeAmount"), "error");
      return;
    }

    const parsedCatId = categoryId ? Number(categoryId) : null;
    submittingRef.current = true;
    try {
      let saved: Item;
      let pkgFailed = false;
      if (isEdit && effectiveItem) {
        saved = await updateItem.mutateAsync({
          id: effectiveItem.id,
          body: {
            name: cleanedName,
            item_type: itemType,
            category_id: parsedCatId,
            clear_category: parsedCatId === null,
            ...(unit !== effectiveItem.unit ? { unit } : {}),
            ...(stockChanged ? { current_stock: stockNum } : {}),
            min_stock: minStockNum,
            ...(purchaseChanged ? { purchase_price: purchaseNum } : {}),
            ...(saleChanged
              ? saleNum === null
                ? { clear_sale_price: true }
                : { sale_price: saleNum }
              : {}),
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
      }
      // Apply staged package deletions & additions after item save; preserve only failed operations if any fail
      if (!isUtility) {
        const remainingDeleteIds: number[] = [];
        for (const pkgId of pendingDeletePkgIds) {
          try {
            await deletePackage.mutateAsync(pkgId);
          } catch (pkgErr) {
            pkgFailed = true;
            remainingDeleteIds.push(pkgId);
            pushToast(
              localizeErrorMessage(
                pkgErr instanceof Error ? pkgErr.message : String(pkgErr),
                lang,
              ),
              "error",
            );
          }
        }
        const remainingStaged: StagedPackage[] = [];
        for (const sp of stagedPackages) {
          try {
            await createPackage.mutateAsync({
              item_id: saved.id,
              name: sp.name,
              quantity_in_base: sp.quantity_in_base,
            });
          } catch (pkgErr) {
            pkgFailed = true;
            remainingStaged.push(sp);
            pushToast(
              localizeErrorMessage(
                pkgErr instanceof Error ? pkgErr.message : String(pkgErr),
                lang,
              ),
              "error",
            );
          }
        }
        setPendingDeletePkgIds(remainingDeleteIds);
        setStagedPackages(remainingStaged);
      }
      if (pkgFailed) {
        setSavedItem(saved);
        pushToast(t("itemModal.pkgSavePartialFail"), "error");
        return;
      }
      pushToast(t("toast.saved"), "success");
      onSaved?.(saved);
      onClose();
    } catch (err) {
      pushToast(
        localizeErrorMessage(err instanceof Error ? err.message : String(err), lang),
        "error",
      );
    } finally {
      submittingRef.current = false;
    }
  };

  const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false);
  const [removePkgTarget, setRemovePkgTarget] = useState<{
    id: number;
    name: string;
    quantity_in_base: number;
  } | null>(null);

  const handleConfirmDelete = async () => {
    if (!effectiveItem) return;
    try {
      await deleteItem.mutateAsync(effectiveItem.id);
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

  const isPending =
    createItem.isPending ||
    updateItem.isPending ||
    deleteItem.isPending ||
    createPackage.isPending ||
    deletePackage.isPending;

  const safeClose = () => {
    if (!isPending && !submittingRef.current) onClose();
  };

  return (
    <>
      <Modal
        open={open}
        title={isEdit ? t("itemModal.editTitle") : t("itemModal.createTitle")}
        onClose={safeClose}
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
                if (next === "utility") {
                  if (unitPreset === "g") {
                    setUnitPreset("portion");
                  }
                  setStagedPackages([]);
                  setNewPkgName("");
                  setNewPkgQty("");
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
                disabled={isUnitLocked}
                onChange={(e) => setUnitPreset(e.target.value)}
                className="h-9 flex-1 rounded-lg border border-stone-300 bg-white px-2.5 text-sm focus:border-espresso-700 focus:ring-2 focus:ring-espresso-700/15 focus:outline-none disabled:cursor-not-allowed disabled:bg-stone-100 disabled:text-stone-500"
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
                  disabled={isUnitLocked}
                  value={customUnit}
                  onChange={(e) => setCustomUnit(e.target.value)}
                  placeholder={t("itemModal.unitPlaceholder")}
                  className="h-9 w-24 rounded-lg border border-stone-300 bg-white px-2.5 text-sm focus:border-espresso-700 focus:outline-none disabled:cursor-not-allowed disabled:bg-stone-100 disabled:text-stone-500"
                />
              )}
            </div>
            {isUnitLocked ? (
              <p className="mt-1.5 text-[11px] text-stone-500">
                {t("itemModal.unitLockedHint")}
              </p>
            ) : (
              isEdit &&
              effectiveItem &&
              visibleExistingPackages.length > 0 &&
              currentUnit &&
              currentUnit !== effectiveItem.unit && (
                <p className="mt-1.5 text-[11px] font-medium text-amber-700">
                  {t("itemModal.unitChangeWarn")}
                </p>
              )
            )}
          </div>

          {isUtility ? (
            <div className="space-y-1.5 rounded-lg border border-purple-200 bg-purple-50 px-3 py-2 text-xs text-purple-900 sm:col-span-2">
              <div>{t("itemModal.utilityHint")}</div>
              {isEdit && visibleExistingPackages.length > 0 && (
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
                <DecimalInput
                  allowNegative={Boolean(isEdit && effectiveItem && effectiveItem.current_stock < 0)}
                  value={currentStock}
                  onValueChange={setCurrentStock}
                  className="h-9 w-full rounded-lg border border-stone-300 bg-white px-3 text-sm focus:border-espresso-700 focus:ring-2 focus:ring-espresso-700/15 focus:outline-none"
                />
              </div>

              <div>
                <label className="mb-1 block text-xs font-semibold text-stone-600">
                  {t("itemModal.minStock")}
                </label>
                <DecimalInput
                  value={minStock}
                  onValueChange={setMinStock}
                  className="h-9 w-full rounded-lg border border-stone-300 bg-white px-3 text-sm focus:border-espresso-700 focus:ring-2 focus:ring-espresso-700/15 focus:outline-none"
                />
              </div>
            </>
          )}

          <div>
            <label className="mb-1 block text-xs font-semibold text-stone-600">
              {t("itemModal.purchasePrice")} ({sym})
            </label>
            <DecimalInput
              required
              value={purchasePrice}
              onValueChange={setPurchasePrice}
              className="h-9 w-full rounded-lg border border-stone-300 bg-white px-3 text-sm focus:border-espresso-700 focus:ring-2 focus:ring-espresso-700/15 focus:outline-none"
            />
          </div>

          <div>
            <label className="mb-1 block text-xs font-semibold text-stone-600">
              {t("itemModal.salePrice")} ({sym})
            </label>
            <DecimalInput
              value={salePrice}
              onValueChange={setSalePrice}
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

              {/* Existing and staged package chips */}
              {visibleExistingPackages.length + stagedPackages.length > 0 && (
                <div className="mb-2.5 flex flex-wrap gap-1.5">
                  {isEdit &&
                    effectiveItem &&
                    visibleExistingPackages.map((pkg) => (
                      <span
                        key={pkg.id}
                        className="inline-flex items-center gap-1.5 rounded-full border border-stone-200 bg-white px-2.5 py-1 text-xs font-medium text-stone-800"
                      >
                        <span>{pkg.name}</span>
                        <span className="text-stone-400">
                          = {formatNumber(pkg.quantity_in_base, lang)}{" "}
                          {unitLabel(effectiveItem.unit)}
                        </span>
                        <button
                          type="button"
                          onClick={() =>
                            setRemovePkgTarget({
                              id: pkg.id,
                              name: pkg.name,
                              quantity_in_base: pkg.quantity_in_base,
                            })
                          }
                          disabled={isPending}
                          className="text-stone-400 hover:text-red-600"
                          title={t("wh.deleteBtn")}
                        >
                          <Trash2 className="h-3 w-3" />
                        </button>
                      </span>
                    ))}
                  {stagedPackages.map((pkg) => (
                    <span
                      key={pkg.key}
                      className="inline-flex items-center gap-1.5 rounded-full border border-dashed border-espresso-400 bg-white px-2.5 py-1 text-xs font-medium text-stone-800"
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
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      e.preventDefault();
                      handleAddInlinePackage();
                    }
                  }}
                  placeholder={t("pkg.namePlaceholder")}
                  className="h-8 min-w-[160px] flex-1 rounded-lg border border-stone-300 bg-white px-2.5 text-xs focus:border-espresso-700 focus:outline-none"
                />
                <DecimalInput
                  value={newPkgQty}
                  onValueChange={setNewPkgQty}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      e.preventDefault();
                      handleAddInlinePackage();
                    }
                  }}
                  placeholder={`${t("pkg.size")} (${currentUnit ? unitLabel(currentUnit) : unitLabel("ml")})`}
                  className="h-8 w-36 rounded-lg border border-stone-300 bg-white px-2.5 text-xs focus:border-espresso-700 focus:outline-none"
                />
                <button
                  type="button"
                  onClick={handleAddInlinePackage}
                  disabled={isPending}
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
              <DecimalInput
                value={packQty}
                onValueChange={setPackQty}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    handleApplyPack();
                  }
                }}
                placeholder={`${t("itemModal.packQty")} (1000)`}
                className="h-8 w-40 rounded-lg border border-stone-300 bg-white px-2.5 text-xs focus:border-espresso-700 focus:outline-none"
              />
              <DecimalInput
                value={packTotal}
                onValueChange={setPackTotal}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    handleApplyPack();
                  }
                }}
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
              onClick={() => setConfirmDeleteOpen(true)}
              disabled={isPending}
              className="mr-auto rounded-lg border border-red-200 bg-red-50 px-3.5 py-2 text-xs font-semibold text-red-700 hover:bg-red-100 disabled:opacity-50"
            >
              {t("wh.deleteBtn")}
            </button>
          )}
          <button
            type="button"
            onClick={safeClose}
            disabled={isPending}
            className="rounded-lg border border-stone-300 bg-white px-4 py-2 text-xs font-semibold text-stone-700 hover:bg-stone-100 disabled:opacity-50"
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
        open={confirmDeleteOpen && Boolean(effectiveItem)}
        title={t("confirm.deleteItem.title")}
        subject={
          effectiveItem
            ? `${effectiveItem.name} (${unitLabel(effectiveItem.unit)})`
            : undefined
        }
        details={[
          t("confirm.deleteItem.d1"),
          t("confirm.deleteItem.d2"),
          t("confirm.deleteItem.d3"),
        ]}
        warningNote={t("confirm.permanentNote")}
        confirmLabel={t("wh.deleteBtn")}
        variant="danger"
        isPending={deleteItem.isPending}
        onConfirm={handleConfirmDelete}
        onClose={() => setConfirmDeleteOpen(false)}
      />
      <ConfirmModal
        open={Boolean(removePkgTarget) && Boolean(effectiveItem)}
        title={t("confirm.deletePackage.title")}
        subject={
          removePkgTarget && effectiveItem
            ? `${removePkgTarget.name} (${formatNumber(removePkgTarget.quantity_in_base, lang)} ${unitLabel(effectiveItem.unit)}) — ${effectiveItem.name}`
            : undefined
        }
        details={[
          t("confirm.deletePackage.d1"),
          t("confirm.deletePackage.d2"),
          t("confirm.deletePackage.d3"),
        ]}
        warningNote={t("confirm.applyDeleteOnSaveNote")}
        confirmLabel={t("wh.deleteBtn")}
        variant="danger"
        onConfirm={() => {
          if (removePkgTarget) {
            handleMarkRemoveExistingPackage(removePkgTarget.id);
            setRemovePkgTarget(null);
          }
        }}
        onClose={() => setRemovePkgTarget(null)}
      />
    </>
  );
}
