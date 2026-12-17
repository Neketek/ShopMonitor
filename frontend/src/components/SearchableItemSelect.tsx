import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
} from "react";
import { createPortal } from "react-dom";
import { ChevronDown, Search, Check } from "lucide-react";
import { formatMoney } from "../lib/format";
import { useT } from "../lib/i18n";
import type { AppSettings, Item, ItemType } from "../types/api";

const FILTER_TYPES: (ItemType | "")[] = [
  "",
  "ingredient",
  "consumable",
  "utility",
  "resale",
];

const TYPE_BADGE: Record<ItemType, string> = {
  ingredient: "bg-emerald-50 text-emerald-800",
  consumable: "bg-sky-50 text-sky-800",
  resale: "bg-amber-50 text-amber-800",
  utility: "bg-purple-50 text-purple-800",
};

interface SearchableItemSelectProps {
  items: Item[];
  value: string; // "" or String(item.id)
  disabledIds?: Set<number>;
  settings?: AppSettings;
  placeholder: string;
  onChange: (itemId: string) => void;
}

export function SearchableItemSelect({
  items,
  value,
  disabledIds,
  settings,
  placeholder,
  onChange,
}: SearchableItemSelectProps) {
  const { t, unitLabel, lang } = useT();
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const popoverRef = useRef<HTMLDivElement | null>(null);
  const searchInputRef = useRef<HTMLInputElement | null>(null);

  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [typeFilter, setTypeFilter] = useState<ItemType | "">("");
  const [highlightIdx, setHighlightIdx] = useState(0);
  const [coords, setCoords] = useState<{
    top: number;
    left: number;
    width: number;
    openUp: boolean;
  }>({ top: 0, left: 0, width: 320, openUp: false });

  const selectedItem = useMemo(
    () => items.find((i) => String(i.id) === value) ?? null,
    [items, value],
  );

  // Alphabetically sorted (locale-aware) and filtered by type + search query
  const filteredItems = useMemo(() => {
    const q = query.trim().toLowerCase();
    const locale = lang === "uk" ? "uk" : "en";
    return items
      .filter((i) => {
        if (typeFilter && i.item_type !== typeFilter) return false;
        if (q && !i.name.toLowerCase().includes(q)) return false;
        return true;
      })
      .sort((a, b) => a.name.localeCompare(b.name, locale, { sensitivity: "base" }));
  }, [items, typeFilter, query, lang]);

  const updatePosition = () => {
    const rect = triggerRef.current?.getBoundingClientRect();
    if (!rect) return;
    const dropdownHeight = 310;
    const spaceBelow = window.innerHeight - rect.bottom;
    const openUp = spaceBelow < dropdownHeight && rect.top > dropdownHeight;
    setCoords({
      top: openUp ? rect.top - 6 : rect.bottom + 4,
      left: rect.left,
      width: Math.max(rect.width, 320),
      openUp,
    });
  };

  useEffect(() => {
    if (!open) return;
    // Focus search box and position popover on open
    requestAnimationFrame(() => {
      updatePosition();
      searchInputRef.current?.focus();
    });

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
    const handleScrollOrResize = () => updatePosition();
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
    window.addEventListener("resize", handleScrollOrResize);
    window.addEventListener("scroll", handleScrollOrResize, true);
    return () => {
      document.removeEventListener("mousedown", handleOutside);
      window.removeEventListener("keydown", handleEscape, true);
      window.removeEventListener("resize", handleScrollOrResize);
      window.removeEventListener("scroll", handleScrollOrResize, true);
    };
  }, [open]);

  const isItemDisabled = (item: Item) =>
    Boolean(disabledIds?.has(item.id) && String(item.id) !== value);

  const firstEnabledIdx = useMemo(
    () =>
      filteredItems.findIndex(
        (i) => !(disabledIds?.has(i.id) && String(i.id) !== value),
      ),
    [filteredItems, disabledIds, value],
  );

  const effectiveHighlightIdx =
    highlightIdx >= 0 &&
    highlightIdx < filteredItems.length &&
    !isItemDisabled(filteredItems[highlightIdx])
      ? highlightIdx
      : firstEnabledIdx;

  const handleSelect = (item: Item) => {
    if (isItemDisabled(item)) return;
    onChange(String(item.id));
    setOpen(false);
    setQuery("");
  };

  const handleKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      e.nativeEvent.stopPropagation();
      e.nativeEvent.stopImmediatePropagation();
      setOpen(false);
    } else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (filteredItems.length === 0) return;
      const dir = e.key === "ArrowDown" ? 1 : -1;
      const start = effectiveHighlightIdx >= 0 ? effectiveHighlightIdx : dir > 0 ? -1 : filteredItems.length;
      for (let idx = start + dir; idx >= 0 && idx < filteredItems.length; idx += dir) {
        if (!isItemDisabled(filteredItems[idx])) {
          setHighlightIdx(idx);
          break;
        }
      }
    } else if (e.key === "Enter") {
      e.preventDefault();
      const chosen = effectiveHighlightIdx >= 0 ? filteredItems[effectiveHighlightIdx] : undefined;
      if (chosen) handleSelect(chosen);
    }
  };

  const clampedWidth = Math.min(coords.width, window.innerWidth - 24);
  const clampedLeft = Math.max(
    12,
    Math.min(coords.left, window.innerWidth - clampedWidth - 12),
  );

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        onClick={() => {
          setOpen((o) => {
            if (!o) {
              updatePosition();
              setHighlightIdx(0);
            }
            return !o;
          });
        }}
        className="flex h-9 w-full items-center justify-between gap-2 rounded-lg border border-stone-300 bg-white px-2.5 text-left text-sm text-stone-900 hover:border-stone-400 focus:border-espresso-700 focus:ring-2 focus:ring-espresso-700/15 focus:outline-none"
      >
        <span className={`truncate ${selectedItem ? "text-stone-900" : "text-stone-400"}`}>
          {selectedItem
            ? `${selectedItem.name} (${unitLabel(selectedItem.unit)})`
            : placeholder}
        </span>
        <ChevronDown className="h-4 w-4 shrink-0 text-stone-400" />
      </button>

      {open &&
        createPortal(
          <div
            ref={popoverRef}
            style={{
              position: "fixed",
              left: `${clampedLeft}px`,
              top: `${coords.top}px`,
              width: `${clampedWidth}px`,
              transform: coords.openUp ? "translateY(-100%)" : undefined,
            }}
            className="z-[70] flex flex-col overflow-hidden rounded-xl border border-stone-200 bg-white shadow-xl"
          >
            {/* Search input */}
            <div className="border-b border-stone-200 p-2">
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
                  onKeyDown={handleKeyDown}
                  placeholder={t("recModal.searchComponent")}
                  className="h-8 w-full rounded-lg border border-stone-300 bg-stone-50 pr-2.5 pl-8 text-xs focus:border-espresso-700 focus:bg-white focus:outline-none"
                />
              </div>

              {/* Quick type filter pills */}
              <div className="mt-2 flex flex-wrap gap-1">
                {FILTER_TYPES.map((tp) => (
                  <button
                    key={tp || "all"}
                    type="button"
                    onClick={() => {
                      setTypeFilter(tp);
                      setHighlightIdx(0);
                      searchInputRef.current?.focus();
                    }}
                    className={`rounded-md px-2 py-0.5 text-[11px] font-medium transition ${
                      typeFilter === tp
                        ? "bg-espresso-700 text-white"
                        : "bg-stone-100 text-stone-600 hover:bg-stone-200"
                    }`}
                  >
                    {t(tp ? `type.${tp}` : "type.all")}
                  </button>
                ))}
              </div>
            </div>

            {/* Alphabetical list */}
            <div className="max-h-56 overflow-y-auto py-1">
              {filteredItems.length === 0 ? (
                <div className="px-3 py-4 text-center text-xs text-stone-400">
                  {t("wh.emptyTitle")}
                </div>
              ) : (
                filteredItems.map((item, idx) => {
                  const isSelected = String(item.id) === value;
                  const isDisabled = isItemDisabled(item);
                  const isHighlighted = idx === effectiveHighlightIdx;

                  return (
                    <button
                      key={item.id}
                      type="button"
                      disabled={isDisabled}
                      onMouseEnter={() => setHighlightIdx(idx)}
                      onClick={() => handleSelect(item)}
                      className={`flex w-full items-center justify-between gap-2 px-3 py-1.5 text-left text-xs transition ${
                        isDisabled
                          ? "cursor-not-allowed opacity-40"
                          : isHighlighted
                            ? "bg-espresso-50 text-stone-900"
                            : "text-stone-800 hover:bg-stone-50"
                      }`}
                    >
                      <div className="flex min-w-0 items-center gap-1.5">
                        {isSelected ? (
                          <Check className="h-3.5 w-3.5 shrink-0 text-espresso-700" />
                        ) : (
                          <span className="w-3.5 shrink-0" />
                        )}
                        <span className="truncate font-medium">{item.name}</span>
                        <span
                          className={`shrink-0 rounded-full px-1.5 py-0.2 text-[10px] font-semibold ${
                            TYPE_BADGE[item.item_type]
                          }`}
                        >
                          {t(`type.${item.item_type}`)}
                        </span>
                      </div>
                      <span className="shrink-0 text-[11px] text-stone-500">
                        {formatMoney(item.purchase_price, settings, lang, {
                          unitCost: true,
                        })}{" "}
                        / {unitLabel(item.unit)}
                      </span>
                    </button>
                  );
                })
              )}
            </div>
          </div>,
          document.body,
        )}
    </>
  );
}
