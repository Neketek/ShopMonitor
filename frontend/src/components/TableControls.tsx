import { ArrowDown, ArrowUp, ArrowUpDown, ChevronLeft, ChevronRight } from "lucide-react";
import { useT } from "../lib/i18n";
import type { SortDir } from "../types/api";

export function toggleSort(
  currentField: string,
  currentDir: SortDir,
  clickedField: string,
  defaultDir: SortDir = "asc",
): { sortBy: string; sortDir: SortDir } {
  if (currentField === clickedField) {
    return {
      sortBy: clickedField,
      sortDir: currentDir === "asc" ? "desc" : "asc",
    };
  }
  return { sortBy: clickedField, sortDir: defaultDir };
}

interface SortableThProps {
  label: string;
  field: string;
  sortBy: string;
  sortDir: SortDir;
  onSort: (field: string) => void;
  align?: "left" | "right";
  className?: string;
}

export function SortableTh({
  label,
  field,
  sortBy,
  sortDir,
  onSort,
  align = "left",
  className = "",
}: SortableThProps) {
  const isActive = sortBy === field;
  return (
    <th
      className={`px-4 py-3 select-none ${
        align === "right" ? "text-right" : "text-left"
      } ${className}`}
    >
      <button
        type="button"
        onClick={() => onSort(field)}
        className={`inline-flex items-center gap-1 font-semibold transition hover:text-stone-900 ${
          align === "right" ? "flex-row-reverse" : ""
        } ${isActive ? "text-espresso-800" : "text-stone-500"}`}
      >
        <span>{label}</span>
        {isActive ? (
          sortDir === "asc" ? (
            <ArrowUp className="h-3.5 w-3.5 shrink-0 text-espresso-700" />
          ) : (
            <ArrowDown className="h-3.5 w-3.5 shrink-0 text-espresso-700" />
          )
        ) : (
          <ArrowUpDown className="h-3 w-3 shrink-0 opacity-45" />
        )}
      </button>
    </th>
  );
}

interface PaginationBarProps {
  page: number;
  pageSize: number;
  total: number;
  totalPages: number;
  isFetching?: boolean;
  pageSizes?: number[];
  onPageChange: (page: number) => void;
  onPageSizeChange: (pageSize: number) => void;
}

export function PaginationBar({
  page,
  pageSize,
  total,
  totalPages,
  isFetching = false,
  pageSizes = [10, 20, 50, 100],
  onPageChange,
  onPageSizeChange,
}: PaginationBarProps) {
  const { t } = useT();
  if (total === 0) return null;

  const from = (page - 1) * pageSize + 1;
  const to = Math.min(page * pageSize, total);

  return (
    <div
      className={`flex flex-wrap items-center justify-between gap-3 border-t border-stone-200 bg-stone-50/70 px-4 py-2.5 text-xs text-stone-600 transition-opacity ${
        isFetching ? "opacity-70" : ""
      }`}
    >
      <div>
        {t("table.showing")
          .replace("{from}", String(from))
          .replace("{to}", String(to))
          .replace("{total}", String(total))}
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <label className="inline-flex items-center gap-1.5">
          <span className="text-stone-500">{t("table.perPage")}:</span>
          <select
            value={pageSize}
            onChange={(e) => onPageSizeChange(Number(e.target.value))}
            className="h-7 rounded-md border border-stone-300 bg-white px-2 text-xs text-stone-800 focus:border-espresso-700 focus:outline-none"
          >
            {pageSizes.map((sz) => (
              <option key={sz} value={sz}>
                {sz}
              </option>
            ))}
          </select>
        </label>

        <div className="flex items-center gap-1.5">
          <button
            type="button"
            disabled={page <= 1}
            onClick={() => onPageChange(page - 1)}
            className="inline-flex h-7 items-center gap-1 rounded-md border border-stone-300 bg-white px-2 font-medium text-stone-700 hover:bg-stone-100 disabled:opacity-40"
          >
            <ChevronLeft className="h-3.5 w-3.5" />
            <span className="hidden sm:inline">{t("table.prev")}</span>
          </button>

          <span className="px-2 font-medium text-stone-700">
            {t("table.pageOf")
              .replace("{page}", String(page))
              .replace("{pages}", String(totalPages))}
          </span>

          <button
            type="button"
            disabled={page >= totalPages}
            onClick={() => onPageChange(page + 1)}
            className="inline-flex h-7 items-center gap-1 rounded-md border border-stone-300 bg-white px-2 font-medium text-stone-700 hover:bg-stone-100 disabled:opacity-40"
          >
            <span className="hidden sm:inline">{t("table.next")}</span>
            <ChevronRight className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
    </div>
  );
}
