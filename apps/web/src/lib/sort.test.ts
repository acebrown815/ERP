import { describe, expect, it } from "vitest";

import { firstDirection, nextSort, sortRows } from "./sort";

describe("sortRows", () => {
  const rows = [
    { name: "beta", n: 2 },
    { name: "Alpha", n: null },
    { name: "gamma 10", n: 10 },
    { name: "gamma 9", n: 2 },
  ];
  it("sorts numbers, keeps ties in order and puts empty values last either way", () => {
    expect(sortRows(rows, (r) => r.n, false).map((r) => r.name)).toEqual(["beta", "gamma 9", "gamma 10", "Alpha"]);
    expect(sortRows(rows, (r) => r.n, true).map((r) => r.name)).toEqual(["gamma 10", "beta", "gamma 9", "Alpha"]);
  });
  it("sorts words case-blind with numbers in them in order", () => {
    expect(sortRows(rows, (r) => r.name, false).map((r) => r.name)).toEqual(["Alpha", "beta", "gamma 9", "gamma 10"]);
  });
  it("sorts decimal strings from the API as numbers", () => {
    const money = [{ v: "999.00" }, { v: "-5.50" }, { v: "1234.50" }];
    expect(sortRows(money, (r) => r.v, false).map((r) => r.v)).toEqual(["-5.50", "999.00", "1234.50"]);
    expect(firstDirection(money, (r) => r.v)).toBe(true);
  });
  it("leaves the order alone without a column", () => {
    expect(sortRows(rows, undefined, false)).toEqual(rows);
  });
});

describe("clicking a column", () => {
  it("goes first direction, the other, then back to the table's order", () => {
    const a = nextSort(null, "n", true);
    expect(a).toEqual({ key: "n", desc: true });
    const b = nextSort(a, "n", true);
    expect(b).toEqual({ key: "n", desc: false });
    expect(nextSort(b, "n", true)).toBeNull();
    expect(nextSort(b, "name", false)).toEqual({ key: "name", desc: false });
  });
  it("starts figures biggest first and words A to Z", () => {
    expect(firstDirection([{ v: null }, { v: 3 }], (r) => r.v)).toBe(true);
    expect(firstDirection([{ v: "x" }], (r) => r.v)).toBe(false);
  });
});
