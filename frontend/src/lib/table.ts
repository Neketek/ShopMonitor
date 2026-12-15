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
