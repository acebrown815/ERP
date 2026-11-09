export type Scope = "own" | "project" | "all";

const SCOPE_RANK: Record<string, number> = { own: 1, project: 2, all: 3 };

/** Whether these grants include `permission` with at least `scope` (any scope by default). */
export function hasGrant(permissions: Record<string, string>, permission: string, scope: Scope = "own"): boolean {
  const granted = permissions[permission];
  return granted !== undefined && (SCOPE_RANK[granted] ?? 0) >= SCOPE_RANK[scope]!;
}
