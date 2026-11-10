import { describe, expect, it } from "vitest";

import { buildIntroductionTree, visibleRows } from "@/lib/introductions";

const p = (id: string, name: string, by: string | null = null, is_active = true) => ({ id, name, introduced_by_party_id: by, is_active });

const PARTIES = [
  p("k", "Kristin"),
  p("m", "Mitch", "k"),
  p("g", "Girish", "k"),
  p("a", "Anastas"),
  p("mi", "Mich", "a"),
  p("f", "Mich's Friend", "mi"),
  p("solo", "Solo Co"),
];
const RECEIVED = new Map([
  ["k", 100],
  ["m", 500],
  ["g", 50],
  ["a", 10],
  ["mi", 300],
  ["f", 1000],
  ["solo", 200],
]);

describe("buildIntroductionTree", () => {
  it("puts introducers on top, at any depth, with their network's total", () => {
    const tree = buildIntroductionTree(PARTIES, RECEIVED);
    expect(tree.map((n) => [n.party.name, n.network, n.introducedCount])).toEqual([
      ["Anastas", 1310, 2],
      ["Kristin", 650, 2],
      ["Solo Co", 200, 0],
    ]);
    const anastas = tree[0]!;
    expect(anastas.children[0]!.party.name).toBe("Mich");
    expect(anastas.children[0]!.children[0]).toMatchObject({ depth: 2, own: 1000, network: 1000 });
  });

  it("starts a new tree when the introducer isn't in the list", () => {
    const tree = buildIntroductionTree([p("x", "Via agent", "not-a-customer")]);
    expect(tree.map((n) => n.party.name)).toEqual(["Via agent"]);
  });

  it("keeps an inactive broker while someone active is beneath them", () => {
    const parties = [p("old", "Old Broker", null, false), p("c", "Current", "old"), p("gone", "Gone", null, false)];
    const active = buildIntroductionTree(parties);
    expect(active.map((n) => n.party.name)).toEqual(["Old Broker"]); // "Gone" has nobody beneath them
    expect(active[0]!.children.map((n) => n.party.name)).toEqual(["Current"]);
    expect(buildIntroductionTree(parties, new Map(), true).map((n) => n.party.name)).toEqual(["Gone", "Old Broker"]);
  });

  it("survives a loop instead of hanging", () => {
    const loop = [p("x", "X", "y"), p("y", "Y", "x")];
    expect(() => buildIntroductionTree(loop)).not.toThrow();
  });
});

describe("visibleRows", () => {
  it("hides what is under a collapsed introducer", () => {
    const tree = buildIntroductionTree(PARTIES, RECEIVED);
    expect(visibleRows(tree, new Set()).map((n) => n.party.name)).toEqual([
      "Anastas", "Mich", "Mich's Friend", "Kristin", "Mitch", "Girish", "Solo Co",
    ]);
    expect(visibleRows(tree, new Set(["a"])).map((n) => n.party.name)).toEqual(["Anastas", "Kristin", "Mitch", "Girish", "Solo Co"]);
  });
});
