import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
} from "react";
import { createPortal } from "react-dom";
import { Check, ChevronDown, Plus, Search, X } from "lucide-react";
import { useCreateSupplier, useSuppliers } from "../lib/queries";
import { localizeErrorMessage } from "../lib/errors";
import { useT } from "../lib/i18n";
import { useUiStore } from "../store/uiStore";

interface SupplierSelectWithCreateProps {
  value: string; // "" or String(supplierId)
  onChange: (supplierId: string) => void;
}

interface PickerOption {
  id: string;
  name: string;
  contact: string;
}

export function SupplierSelectWithCreate({
  value,
  onChange,
}: SupplierSelectWithCreateProps) {
  const { t, lang } = useT();
  const { data: suppliers = [] } = useSuppliers();
  const createSupplier = useCreateSupplier();
  const pushToast = useUiStore((s) => s.pushToast);

  const [adding, setAdding] = useState(false);
  const [newName, setNewName] = useState("");
  const [newContact, setNewContact] = useState("");

  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [highlightIdx, setHighlightIdx] = useState(0);
  const [coords, setCoords] = useState({
    top: 0,
    left: 0,
    width: 280,
    openUp: false,
  });

  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const popoverRef = useRef<HTMLDivElement | null>(null);
  const searchInputRef = useRef<HTMLInputElement | null>(null);

  const sortedOptions = useMemo<PickerOption[]>(() => {
    const locale = lang === "uk" ? "uk" : "en";
    const sorted = [...suppliers]
      .sort((a, b) => a.name.localeCompare(b.name, locale, { sensitivity: "base" }))
      .map<PickerOption>((s) => ({
        id: String(s.id),
        name: s.name,
        contact: s.contact,
      }));
    return [
      { id: "", name: t("sup.noneOption"), contact: "" },
      ...sorted,
    ];
  }, [suppliers, lang, t]);

  const filteredOptions = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return sortedOptions;
    return sortedOptions.filter(
      (opt) =>
        opt.id !== "" &&
        (opt.name.toLowerCase().includes(q) || opt.contact.toLowerCase().includes(q)),
    );
  }, [sortedOptions, query]);

  const selectedOption = useMemo(
    () => sortedOptions.find((o) => o.id === value) ?? sortedOptions[0],
    [sortedOptions, value],
  );

  const effectiveHighlight =
    highlightIdx >= 0 && highlightIdx < filteredOptions.length ? highlightIdx : 0;

  const updatePosition = () => {
    const rect = triggerRef.current?.getBoundingClientRect();
    if (!rect) return;
    const dropdownHeight = 280;
    const spaceBelow = window.innerHeight - rect.bottom;
    const openUp = spaceBelow < dropdownHeight && rect.top > dropdownHeight;
    const width = Math.min(Math.max(rect.width, 260), window.innerWidth - 16);
    const left = Math.max(8, Math.min(rect.left, window.innerWidth - width - 8));
    setCoords({
      top: openUp ? rect.top - 6 : rect.bottom + 4,
      left,
      width,
      openUp,
    });
  };

  useEffect(() => {
    if (!open) return;
    const handleOutside = (e: MouseEvent) => {
      const target = e.target as Node;
      if (
        triggerRef.current?.contains(target) ||
        popoverRef.current?.contains(target)
      ) {
        return;
      }
      setOpen(false);
    };
    const handleWindowChange = () => updatePosition();
    const handleEscape = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        e.stopImmediatePropagation();
        setOpen(false);
        triggerRef.current?.focus();
      }
    };
    document.addEventListener("mousedown", handleOutside);
    window.addEventListener("keydown", handleEscape, true);
    window.addEventListener("resize", handleWindowChange);
    window.addEventListener("scroll", handleWindowChange, true);
    requestAnimationFrame(() => searchInputRef.current?.focus());
    return () => {
      document.removeEventListener("mousedown", handleOutside);
      window.removeEventListener("keydown", handleEscape, true);
      window.removeEventListener("resize", handleWindowChange);
      window.removeEventListener("scroll", handleWindowChange, true);
    };
  }, [open]);

  useEffect(() => {
    if (!adding) return;
    const handleEscape = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        e.stopImmediatePropagation();
        setAdding(false);
        setNewName("");
        setNewContact("");
      }
    };
    window.addEventListener("keydown", handleEscape, true);
    return () => window.removeEventListener("keydown", handleEscape, true);
  }, [adding]);

  const openPicker = () => {
    updatePosition();
    setQuery("");
    setHighlightIdx(0);
    setOpen(true);
  };

  const selectOption = (id: string) => {
    onChange(id);
    setOpen(false);
    setQuery("");
  };

  const handleSearchKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      if (filteredOptions.length > 0) {
        setHighlightIdx((i) => (i + 1) % filteredOptions.length);
      }
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      if (filteredOptions.length > 0) {
        setHighlightIdx((i) => (i - 1 + filteredOptions.length) % filteredOptions.length);
      }
    } else if (e.key === "Enter") {
      e.preventDefault();
      const target = filteredOptions[effectiveHighlight];
      if (target) selectOption(target.id);
    } else if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      setOpen(false);
    }
  };

  const handleCreate = async () => {
    if (createSupplier.isPending) return;
    const cleanedName = newName.trim();
    if (!cleanedName) return;
    try {
      const created = await createSupplier.mutateAsync({
        name: cleanedName,
        contact: newContact.trim(),
      });
      onChange(String(created.id));
      setNewName("");
      setNewContact("");
      setAdding(false);
      pushToast(t("toast.saved"), "success");
    } catch (err) {
      pushToast(
        localizeErrorMessage(err instanceof Error ? err.message : String(err), lang),
        "error",
      );
    }
  };

  const handleCreateKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Enter") {
      e.preventDefault();
      e.stopPropagation();
      handleCreate();
    } else if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      setAdding(false);
      setNewName("");
      setNewContact("");
    }
  };

  if (adding) {
    return (
      <div className="flex flex-wrap items-center gap-1.5">
        <input
          autoFocus
          maxLength={120}
          value={newName}
          onChange={(e) => setNewName(e.target.value)}
          onKeyDown={handleCreateKeyDown}
          placeholder={t("sup.quickNamePlaceholder")}
          className="h-9 min-w-[130px] flex-1 rounded-lg border border-espresso-600 bg-white px-2.5 text-sm focus:ring-2 focus:ring-espresso-700/15 focus:outline-none"
        />
        <input
          maxLength={120}
          value={newContact}
          onChange={(e) => setNewContact(e.target.value)}
          onKeyDown={handleCreateKeyDown}
          placeholder={t("sup.quickContactPlaceholder")}
          className="h-9 min-w-[110px] flex-1 rounded-lg border border-stone-300 bg-white px-2.5 text-sm focus:border-espresso-600 focus:outline-none"
        />
        <div className="inline-flex shrink-0 items-center gap-1.5">
          <button
            type="button"
            onClick={handleCreate}
            disabled={createSupplier.isPending || !newName.trim()}
            aria-label={t("sup.quickAdd")}
            className="grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-espresso-700 text-white hover:bg-espresso-800 disabled:opacity-50"
          >
            <Check className="h-4 w-4" />
          </button>
          <button
            type="button"
            onClick={() => {
              setAdding(false);
              setNewName("");
              setNewContact("");
            }}
            aria-label={t("common.cancel")}
            className="grid h-9 w-9 shrink-0 place-items-center rounded-lg border border-stone-300 bg-white text-stone-500 hover:bg-stone-100"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="flex items-center gap-1.5">
      <button
        ref={triggerRef}
        type="button"
        onClick={() => (open ? setOpen(false) : openPicker())}
        className="flex h-9 min-w-0 flex-1 items-center justify-between gap-2 rounded-lg border border-stone-300 bg-white px-2.5 text-left text-sm text-stone-900 hover:border-stone-400 focus:border-espresso-700 focus:ring-2 focus:ring-espresso-700/15 focus:outline-none"
      >
        <span
          className={`truncate ${
            selectedOption.id ? "text-stone-900" : "text-stone-500"
          }`}
        >
          {selectedOption.name}
          {selectedOption.contact ? (
            <span className="ml-1.5 text-xs text-stone-400">
              · {selectedOption.contact}
            </span>
          ) : null}
        </span>
        <ChevronDown className="h-4 w-4 shrink-0 text-stone-400" />
      </button>

      <button
        type="button"
        onClick={() => {
          setOpen(false);
          setAdding(true);
        }}
        title={t("sup.quickAdd")}
        aria-label={t("sup.quickAdd")}
        className="grid h-9 w-9 shrink-0 place-items-center rounded-lg border border-stone-300 bg-white text-stone-700 hover:border-espresso-600 hover:bg-espresso-50 hover:text-espresso-800"
      >
        <Plus className="h-4 w-4" />
      </button>

      {open &&
        createPortal(
          <div
            ref={popoverRef}
            style={{
              position: "fixed",
              top: coords.openUp ? undefined : coords.top,
              bottom: coords.openUp ? window.innerHeight - coords.top : undefined,
              left: coords.left,
              width: coords.width,
              zIndex: 100,
            }}
            className="overflow-hidden rounded-xl border border-stone-200 bg-white shadow-lg"
          >
            <div className="border-b border-stone-100 p-2">
              <div className="relative">
                <Search className="pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-stone-400" />
                <input
                  ref={searchInputRef}
                  type="text"
                  value={query}
                  onChange={(e) => {
                    setQuery(e.target.value);
                    setHighlightIdx(0);
                  }}
                  onKeyDown={handleSearchKeyDown}
                  placeholder={t("sup.searchPicker")}
                  className="h-8 w-full rounded-lg border border-stone-300 bg-stone-50/70 pr-2.5 pl-8 text-xs focus:border-espresso-700 focus:bg-white focus:outline-none"
                />
              </div>
            </div>

            <div className="max-h-56 overflow-y-auto py-1">
              {filteredOptions.length === 0 ? (
                <div className="px-3 py-4 text-center text-xs text-stone-400">
                  {t("sup.noMatches")}
                </div>
              ) : (
                filteredOptions.map((opt, idx) => {
                  const isSelected = opt.id === value;
                  const isHighlighted = idx === effectiveHighlight;
                  return (
                    <button
                      key={opt.id || "__none__"}
                      type="button"
                      onMouseEnter={() => setHighlightIdx(idx)}
                      onClick={() => selectOption(opt.id)}
                      className={`flex w-full items-center justify-between gap-2 px-3 py-2 text-left text-xs transition ${
                        isHighlighted
                          ? "bg-espresso-50 text-espresso-900"
                          : "text-stone-700 hover:bg-stone-50"
                      }`}
                    >
                      <div className="min-w-0">
                        <div
                          className={`truncate ${
                            opt.id ? "font-medium" : "italic text-stone-500"
                          }`}
                        >
                          {opt.name}
                        </div>
                        {opt.contact && (
                          <div className="truncate text-[11px] text-stone-400">
                            {opt.contact}
                          </div>
                        )}
                      </div>
                      {isSelected && (
                        <Check className="h-3.5 w-3.5 shrink-0 text-espresso-700" />
                      )}
                    </button>
                  );
                })
              )}
            </div>
          </div>,
          document.body,
        )}
    </div>
  );
}
