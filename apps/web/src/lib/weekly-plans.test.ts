import { describe, expect, it } from "vitest";

import { matchPlans, placeItems } from "./weekly-plans";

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

describe("placing marked items in the plan as written", () => {
  const lines = [
    "Weekly Priorities | Nov 16–21, 2026",
    "Fri: Launch, deliver user guide, update Georgia & submit Milestone 7.",
    "Sat: Stars upgrade/customer email; theater deck due Nov 25.",
    "Mon: Final Leadership reminder + launch 4 closed-lost campaigns.",
  ];

  it("finds each item's line, past a heading put in front and with one line split into several tasks", () => {
    expect(
      placeItems(lines, [
        "Notion Expert, Startup Workspace Setup: launch (Fri)",
        "Notion Expert, Startup Workspace Setup: deliver user guide (Fri)",
        "AI GTM Engineer, Make.com & Agentic Cold Outreach: theater deck due Nov 25",
        "AI GTM Engineer, Make.com & Agentic Cold Outreach: final Leadership reminder + launch 4 closed-lost campaigns",
      ]),
    ).toEqual([1, 1, 2, 3]);
  });

  it("tries headings only for items no line matches", () => {
    const headings = ["Notion Expert, Startup Workspace Setup", "3.Upwork Bid - 500 connect, Resident finding 1000"];
    expect(
      placeItems(
        lines,
        ["Notion Expert, Startup Workspace Setup: launch (Fri)", "Upwork Bid: 500 connect, Resident finding 1000"],
        headings,
      ),
    ).toEqual([1, lines.length + 1]);
  });

  it("leaves an item out when no line clearly matches", () => {
    expect(placeItems(lines, ["Upwork Bid: 500 connect, Resident finding 1000", "Leadership deck for Georgia"])).toEqual([null, null]);
    expect(placeItems([], ["Anything"])).toEqual([null]);
  });
});
