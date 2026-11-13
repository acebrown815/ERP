import { describe, expect, it } from "vitest";

import { matchPlans } from "./weekly-plans";

const saved = [
  { id: "a", text: "Invoice export" },
  { id: "b", text: "Review PR" },
];

describe("plan lines typed in a textarea", () => {
  it("keeps the saved items, matched by text even when reordered", () => {
    expect(matchPlans(["Review PR", "Invoice export"], saved)).toEqual([
      { id: "b", text: "Review PR" },
      { id: "a", text: "Invoice export" },
    ]);
  });

  it("keeps the id of a reworded line, and adds new lines as new items", () => {
    expect(matchPlans(["Invoice export to CSV", "Review PR", "Write tests"], saved)).toEqual([
      { id: "a", text: "Invoice export to CSV" },
      { id: "b", text: "Review PR" },
      { id: null, text: "Write tests" },
    ]);
  });

  it("drops removed lines, and never gives one id to two lines", () => {
    expect(matchPlans(["Review PR"], saved)).toEqual([{ id: "b", text: "Review PR" }]);
    expect(matchPlans(["Review PR", "Review PR"], saved)).toEqual([
      { id: "b", text: "Review PR" },
      { id: null, text: "Review PR" },
    ]);
  });
});
