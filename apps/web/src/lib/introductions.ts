/**
 * Customers arranged by who introduced them: brokers at the top, the customers they brought beneath them, at any
 * depth. Pure, tested in introductions.test.ts.
 */

export type IntroParty = { id: string; name: string; introduced_by_party_id?: string | null; is_active: boolean };
export type IntroNode<T extends IntroParty> = {
  party: T;
  depth: number;
  children: IntroNode<T>[];
  own: number; // received from them
  network: number; // received from them and everyone they introduced, at any depth
  introducedCount: number; // everyone beneath them
};

/**
 * A forest from a flat list. Someone whose introducer isn't in the list (another kind of party, or not visible)
 * starts their own tree. `showInactive` false drops inactive people unless someone active sits beneath them.
 */
export function buildIntroductionTree<T extends IntroParty>(
  parties: T[],
  received: Map<string, number> = new Map(),
  showInactive = false,
): IntroNode<T>[] {
  const byId = new Map(parties.map((p) => [p.id, p]));
  const childrenOf = new Map<string, T[]>();
  const roots: T[] = [];
  for (const p of parties) {
    const parent = p.introduced_by_party_id;
    if (parent && byId.has(parent)) childrenOf.set(parent, [...(childrenOf.get(parent) ?? []), p]);
    else roots.push(p);
  }
  const seen = new Set<string>(); // the API refuses loops; this guards the page anyway
  const grow = (p: T, depth: number): IntroNode<T> | null => {
    if (seen.has(p.id)) return null;
    seen.add(p.id);
    const children = (childrenOf.get(p.id) ?? []).map((c) => grow(c, depth + 1)).filter((n): n is IntroNode<T> => n !== null);
    const own = received.get(p.id) ?? 0;
    const node: IntroNode<T> = {
      party: p,
      depth,
      children,
      own,
      network: own + children.reduce((n, c) => n + c.network, 0),
      introducedCount: children.reduce((n, c) => n + 1 + c.introducedCount, 0),
    };
    return !showInactive && !p.is_active && children.length === 0 ? null : node;
  };
  const order = (a: IntroNode<T>, b: IntroNode<T>) => b.network - a.network || a.party.name.localeCompare(b.party.name);
  const sortDeep = (nodes: IntroNode<T>[]): IntroNode<T>[] => nodes.sort(order).map((n) => ({ ...n, children: sortDeep(n.children) }));
  return sortDeep(roots.map((r) => grow(r, 0)).filter((n): n is IntroNode<T> => n !== null));
}

/** The tree in display order, skipping the children of collapsed nodes. */
export function visibleRows<T extends IntroParty>(nodes: IntroNode<T>[], collapsed: Set<string>): IntroNode<T>[] {
  return nodes.flatMap((n) => [n, ...(collapsed.has(n.party.id) ? [] : visibleRows(n.children, collapsed))]);
}
