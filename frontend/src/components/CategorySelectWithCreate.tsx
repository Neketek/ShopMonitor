import { useEffect, useMemo, useState, type KeyboardEvent } from "react";
import { Plus, Check, X } from "lucide-react";
import { useCategories, useCreateCategory } from "../lib/queries";
import { localizeErrorMessage } from "../lib/errors";
import { useT } from "../lib/i18n";
import { useUiStore } from "../store/uiStore";

interface CategorySelectWithCreateProps {
  value: string; // "" or String(categoryId)
  onChange: (categoryId: string) => void;
}

export function CategorySelectWithCreate({
  value,
  onChange,
}: CategorySelectWithCreateProps) {
  const { t, lang } = useT();
  const { data: categories = [] } = useCategories();
  const createCategory = useCreateCategory();
  const pushToast = useUiStore((s) => s.pushToast);

  const [adding, setAdding] = useState(false);
  const [newName, setNewName] = useState("");

  const sortedCategories = useMemo(() => {
    const locale = lang === "uk" ? "uk" : "en";
    return [...categories].sort((a, b) =>
      a.name.localeCompare(b.name, locale, { sensitivity: "base" }),
    );
  }, [categories, lang]);

  useEffect(() => {
    if (!adding) return;
    const handleEscape = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        e.stopImmediatePropagation();
        setAdding(false);
        setNewName("");
      }
    };
    window.addEventListener("keydown", handleEscape, true);
    return () => window.removeEventListener("keydown", handleEscape, true);
  }, [adding]);

  const handleCreate = async () => {
    if (createCategory.isPending) return;
    const cleaned = newName.trim();
    if (!cleaned) return;
    try {
      const created = await createCategory.mutateAsync({ name: cleaned });
      onChange(String(created.id));
      setNewName("");
      setAdding(false);
      pushToast(t("toast.saved"), "success");
    } catch (err) {
      pushToast(
        localizeErrorMessage(err instanceof Error ? err.message : String(err), lang),
        "error",
      );
    }
  };

  const handleKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Enter") {
      e.preventDefault();
      e.stopPropagation();
      handleCreate();
    } else if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      e.nativeEvent.stopPropagation();
      e.nativeEvent.stopImmediatePropagation();
      setAdding(false);
      setNewName("");
    }
  };

  if (adding) {
    return (
      <div className="flex items-center gap-1.5">
        <input
          autoFocus
          value={newName}
          onChange={(e) => setNewName(e.target.value)}
          onKeyDown={handleKeyDown}
          placeholder={t("cat.quickPlaceholder")}
          className="h-9 flex-1 rounded-lg border border-espresso-600 bg-white px-2.5 text-sm focus:ring-2 focus:ring-espresso-700/15 focus:outline-none"
        />
        <button
          type="button"
          onClick={handleCreate}
          disabled={createCategory.isPending || !newName.trim()}
          aria-label={t("cat.quickAdd")}
          className="grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-espresso-700 text-white hover:bg-espresso-800 disabled:opacity-50"
        >
          <Check className="h-4 w-4" />
        </button>
        <button
          type="button"
          onClick={() => {
            setAdding(false);
            setNewName("");
          }}
          aria-label={t("common.cancel")}
          className="grid h-9 w-9 shrink-0 place-items-center rounded-lg border border-stone-300 bg-white text-stone-500 hover:bg-stone-100"
        >
          <X className="h-4 w-4" />
        </button>
      </div>
    );
  }

  return (
    <div className="flex items-center gap-1.5">
      <select
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="h-9 flex-1 rounded-lg border border-stone-300 bg-white px-2.5 text-sm focus:border-espresso-700 focus:ring-2 focus:ring-espresso-700/15 focus:outline-none"
      >
        <option value="">{t("cat.noneOption")}</option>
        {sortedCategories.map((c) => (
          <option key={c.id} value={c.id}>
            {c.name}
          </option>
        ))}
      </select>
      <button
        type="button"
        onClick={() => setAdding(true)}
        title={t("cat.quickAdd")}
        aria-label={t("cat.quickAdd")}
        className="grid h-9 w-9 shrink-0 place-items-center rounded-lg border border-stone-300 bg-white text-stone-700 hover:border-espresso-600 hover:bg-espresso-50 hover:text-espresso-800"
      >
        <Plus className="h-4 w-4" />
      </button>
    </div>
  );
}
