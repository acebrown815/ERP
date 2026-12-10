/** "department": own and project, plus everyone in the departments the user manages (docs/department-managers-plan.md). */
export type Scope = "own" | "project" | "department" | "all";

const SCOPE_RANK: Record<string, number> = { own: 1, project: 2, department: 3, all: 4 };

/** Whether these grants include `permission` with at least `scope` (any scope by default). */
export function hasGrant(permissions: Record<string, string>, permission: string, scope: Scope = "own"): boolean {
  const granted = permissions[permission];
  return granted !== undefined && (SCOPE_RANK[granted] ?? 0) >= SCOPE_RANK[scope]!;
}
