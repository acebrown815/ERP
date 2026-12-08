import type { SortingState } from "@tanstack/react-table";
import { useState } from "react";

import type { SortHead } from "@/components/ui/sort";
import { nextSort, type SortState } from "@/lib/sort";

/**
 * A paginated list sorted by the server: what DataTable's `sort` prop needs, and the `sort` / `desc` query parameters
 * to send. A column's id is the key the API sorts by (core/sorting.py). A new sort goes back to the first page.
 */
export function useServerSort(onChange?: () => void) {
  const [sorting, setSorting] = useState<SortingState>([]);
  return {
    params: { sort: sorting[0]?.id, desc: sorting[0]?.desc || undefined },
    prop: {
      value: sorting,
      onChange: (next: SortingState) => {
        setSorting(next);
        onChange?.();
      },
    },
  };
}

/**
 * The same for a plain table (SortTH headers) that is paged by the server. `head(key, firstDesc)`: a column's header;
 * its first click sorts descending when `firstDesc` (dates and figures), else ascending; the third goes back to the
 * list's own order.
 */
export function useServerSortHead<K extends string>(onChange?: () => void) {
  const [sort, setSort] = useState<SortState<K> | null>(null);
  const head = (key: K, firstDesc = false): SortHead => ({
    active: sort?.key === key,
    desc: sort?.key === key ? sort.desc : false,
    onSort: () => {
      setSort((s) => nextSort(s, key, firstDesc));
      onChange?.();
    },
  });
  return { params: { sort: sort?.key, desc: sort?.desc || undefined }, head };
}
