"use client";

import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";
import { useState, type ReactNode, type ThHTMLAttributes } from "react";

import { TH } from "@/components/ui/table";
import { firstDirection, nextSort, sortRows, type Sorter, type SortState } from "@/lib/sort";
import { cn } from "@/lib/utils";

export type SortHead = { active: boolean; desc: boolean; onSort: () => void };

/**
 * Click-to-sort for a table whose rows are all on the page. `sorters` says how to read each sortable column; the
 * first click sorts figures biggest first and words A→Z, the second the other way, the third back to the table's own
 * order. Totals rows are rendered apart from `rows`, so they stay at the bottom.
 */
export function useSort<T, K extends string>(rows: readonly T[] | undefined, sorters: Record<K, Sorter<T>>, initial: SortState<K> | null = null) {
  const [sort, setSort] = useState<SortState<K> | null>(initial);
  const list = rows ?? [];
  const sorted = sort ? sortRows(list, sorters[sort.key], sort.desc) : [...list];
  const head = (key: K): SortHead => ({
    active: sort?.key === key,
    desc: sort?.key === key ? sort.desc : false,
    onSort: () => setSort((s) => nextSort(s, key, firstDirection(list, sorters[key]))),
  });
  return { rows: sorted, head, sort };
}

/** A column header that sorts the table when clicked. */
export function SortTH({ sort, children, className, ...props }: ThHTMLAttributes<HTMLTableCellElement> & { sort: SortHead; children: ReactNode }) {
  const Icon = !sort.active ? ArrowUpDown : sort.desc ? ArrowDown : ArrowUp;
  return (
    <TH className={className} aria-sort={sort.active ? (sort.desc ? "descending" : "ascending") : undefined} {...props}>
      <button type="button" onClick={sort.onSort} className={cn("group inline-flex items-center gap-1 uppercase tracking-wide hover:text-foreground", sort.active && "text-foreground")}>
        {children}
        <Icon className={cn("size-3 shrink-0", !sort.active && "opacity-30 group-hover:opacity-70")} aria-hidden />
      </button>
    </TH>
  );
}
