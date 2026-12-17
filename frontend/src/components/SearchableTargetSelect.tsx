import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
} from "react";
import { createPortal } from "react-dom";
import { Check, ChevronDown, Search } from "lucide-react";
import { formatMoney } from "../lib/format";
import { useT } from "../lib/i18n";
import type { AppSettings, Item, Recipe } from "../types/api";

type TargetKindFilter = "" | "recipe" | "item";

interface TargetOption {
  encoded: string;
  kind: "unmapped" | "recipe" | "item";
  name: string;
  costLabel: string;
}

interface SearchableTargetSelectProps {
  recipes: Recipe[];
  items: Item[];
  value: string; // "" | "recipe:<id>" | "item:<id>"
  settings?: AppSettings;
  isMapped: boolean;
  onChange: (encodedTarget: string) => void;
}

export function SearchableTargetSelect({
  recipes,
  items,
  value,
  settings,
  isMapped,
  onChange,
}: SearchableTargetSelectProps) {
  const { t, lang } = useT();
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const popoverRef = useRef<HTMLDivElement | null>(null);
  const searchInputRef = useRef<HTMLInputElement | null>(null);

  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [kindFilter, setKindFilter] = useState<TargetKindFilter>("");
  const [highlightIdx, setHighlightIdx] = useState(0);
  const [coords, setCoords] = useState({
    top: 0,
    left: 0,
    width: 300,
    openUp: false,
  });

  const allOptions = useMemo<TargetOption[]>(() => {
    const locale = lang === "uk" ? "uk" : "en";
    const sortedRecipes = [...recipes]
      .sort((a, b) => a.name.localeCompare(b.name, locale, { sensitivity: "base" }))
      .map<TargetOption>((r) => ({
        encoded: `recipe:${r.id}`,
        kind: "recipe",
        name: r.name,
        costLabel: formatMoney(r.cost_price, settings, lang),
      }));
    const sortedItems = [...items]
      .sort((a, b) => a.name.localeCompare(b.name, locale, { sensitivity: "base" }))
      .map<TargetOption>((i) => ({
        encoded: `item:${i.id}`,
        kind: "item",
        name: i.name,
        costLabel: formatMoney(i.purchase_price, settings, lang, { unitCost: true }),
      }));
    return [
      {
        encoded: "",
        kind: "unmapped",
        name: t("sales.unmappedOption"),
        costLabel: "",
      },
      ...sortedRecipes,
      ...sortedItems,
    ];
  }, [recipes, items, settings, lang, t]);

  const selectedOption = useMemo(
    () => allOptions.find((o) => o.encoded === value) ?? allOptions[0],
    [allOptions, value],
  );

  const filteredOptions = useMemo(() => {
    const q = query.trim().toLowerCase();
    return allOptions.filter((opt) => {
      if (opt.kind === "unmapped") {
        return !q && !kindFilter;
      }
      if (kindFilter && opt.kind !== kindFilter) return false;
      if (q && !opt.name.toLowerCase().includes(q)) return false;
      return true;
    });
  }, [allOptions, kindFilter, query]);

  const effectiveHighlightIdx =
    highlightIdx >= 0 && highlightIdx < filteredOptions.length ? highlightIdx : 0;

  const updatePosition = () => {
    const rect = triggerRef.current?.getBoundingClientRect();
    if (!rect) return;
    const dropdownHeight = 310;
    const spaceBelow = window.innerHeight - rect.bottom;
    const openUp = spaceBelow < dropdownHeight && rect.top > dropdownHeight;
    setCoords({
      top: openUp ? rect.top - 6 : rect.bottom + 4,
      left: rect.left,
      width: Math.max(rect.width, 300),
      openUp,
    });
  };

  useEffect(() => {
    if (!open) return;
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

  const handleSelect = (opt: TargetOption) => {
    onChange(opt.encoded);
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
    } else if (e.key === "ArrowDown") {
      e.preventDefault();
      setHighlightIdx((i) =>
        Math.min(i + 1, Math.max(0, filteredOptions.length - 1)),
      );
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setHighlightIdx((i) => Math.max(0, i - 1));
    } else if (e.key === "Enter") {
      e.preventDefault();
      const chosen = filteredOptions[effectiveHighlightIdx];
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
        className={`flex h-8 min-w-[190px] flex-1 items-center justify-between gap-1.5 rounded-md border px-2 text-left text-xs focus:border-espresso-700 focus:outline-none ${
          isMapped
            ? "border-stone-300 bg-white text-stone-900"
            : "border-amber-300 bg-white text-amber-900"
        }`}
      >
        <span className="truncate">
          {selectedOption.kind === "unmapped"
            ? selectedOption.name
            : `${selectedOption.name} (${selectedOption.costLabel})`}
        </span>
        <ChevronDown className="h-3.5 w-3.5 shrink-0 text-stone-400" />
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

              <div className="mt-2 flex flex-wrap gap-1">
                {(["", "recipe", "item"] as TargetKindFilter[]).map((k) => (
                  <button
                    key={k || "all"}
                    type="button"
                    onClick={() => {
                      setKindFilter(k);
                      setHighlightIdx(0);
                      searchInputRef.current?.focus();
                    }}
                    className={`rounded-md px-2 py-0.5 text-[11px] font-medium transition ${
                      kindFilter === k
                        ? "bg-espresso-700 text-white"
                        : "bg-stone-100 text-stone-600 hover:bg-stone-200"
                    }`}
                  >
                    {k === ""
                      ? t("type.all")
                      : k === "recipe"
                        ? t("sales.groupRecipes")
                        : t("sales.groupItems")}
                  </button>
                ))}
              </div>
            </div>

            <div className="max-h-56 overflow-y-auto py-1">
              {filteredOptions.length === 0 ? (
                <div className="px-3 py-4 text-center text-xs text-stone-400">
                  {t("wh.emptyTitle")}
                </div>
              ) : (
                filteredOptions.map((opt, idx) => {
                  const isSelected = opt.encoded === value;
                  const isHighlighted = idx === effectiveHighlightIdx;
                  return (
                    <button
                      key={opt.encoded || "unmapped"}
                      type="button"
                      onMouseEnter={() => setHighlightIdx(idx)}
                      onClick={() => handleSelect(opt)}
                      className={`flex w-full items-center justify-between gap-2 px-3 py-1.5 text-left text-xs transition ${
                        isHighlighted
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
                        <span
                          className={`truncate ${
                            opt.kind === "unmapped"
                              ? "text-amber-800 italic"
                              : "font-medium"
                          }`}
                        >
                          {opt.name}
                        </span>
                        {opt.kind !== "unmapped" && (
                          <span
                            className={`shrink-0 rounded-full px-1.5 py-0.2 text-[10px] font-semibold ${
                              opt.kind === "recipe"
                                ? "bg-espresso-100 text-espresso-800"
                                : "bg-emerald-50 text-emerald-800"
                            }`}
                          >
                            {opt.kind === "recipe"
                              ? t("nav.recipes")
                              : t("nav.warehouse")}
                          </span>
                        )}
                      </div>
                      {opt.costLabel && (
                        <span className="shrink-0 text-[11px] text-stone-500">
                          {opt.costLabel}
                        </span>
                      )}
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
