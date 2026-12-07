/** Sorting a table's rows by a column, in the browser: for report tables that come whole from the server. */

export type SortValue = number | string | boolean | null | undefined;
export type Sorter<T> = (row: T) => SortValue;
export type SortState<K extends string = string> = { key: K; desc: boolean };

const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: "base" });

/** Numbers from the API often come as decimal strings ("1234.50"): those sort as numbers. */
function value(v: SortValue): number | string | null {
  if (v === null || v === undefined || v === "") return null;
  if (typeof v === "boolean") return v ? 1 : 0;
  if (typeof v === "number") return Number.isNaN(v) ? null : v;
  return /^-?\d+(\.\d+)?$/.test(v.trim()) ? Number(v) : v;
}

function compare(a: number | string, b: number | string): number {
  if (typeof a === "number" && typeof b === "number") return a - b;
  return collator.compare(String(a), String(b));
}

/** A copy of the rows ordered by `get`; empty values always last; ties keep their order. */
export function sortRows<T>(rows: readonly T[], get: Sorter<T> | undefined, desc: boolean): T[] {
  if (!get) return [...rows];
  const keyed = rows.map((row, i) => ({ row, i, v: value(get(row)) }));
  keyed.sort((x, y) => {
    if (x.v === null || y.v === null) return x.v === y.v ? x.i - y.i : x.v === null ? 1 : -1;
    const c = compare(x.v, y.v);
    return c === 0 ? x.i - y.i : desc ? -c : c;
  });
  return keyed.map((k) => k.row);
}

/** The first click on a column: figures biggest first, words A→Z. */
export function firstDirection<T>(rows: readonly T[], get: Sorter<T>): boolean {
  const first = rows.map((r) => value(get(r))).find((v) => v !== null);
  return typeof first === "number";
}

/** Clicking a column: its first direction, then the other, then back to the table's own order. */
export function nextSort<K extends string>(current: SortState<K> | null, key: K, firstDesc: boolean): SortState<K> | null {
  if (current?.key !== key) return { key, desc: firstDesc };
  if (current.desc === firstDesc) return { key, desc: !firstDesc };
  return null;
}
