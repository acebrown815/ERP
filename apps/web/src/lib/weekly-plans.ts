/** The weekly report's "Plan for next week": typed one item per line, saved as separate items that are marked done,
 * partly done or not done the week after. */

export const MAX_PLANS = 15; // the API's limit (apps/api/app/modules/work_reports/service.py)

export type PlanLine = { id: string | null; text: string };

/** The typed lines as plan items, keeping each saved item's id (and so any outcome it already has): the same text
 * first, then the item in the same position, for a line that was only reworded. */
export function matchPlans(lines: string[], saved: { id: string; text: string }[]): PlanLine[] {
  const used = new Set<string>();
  const byText = lines.map((text) => {
    const hit = saved.find((s) => s.text === text && !used.has(s.id));
    if (hit) used.add(hit.id);
    return hit?.id ?? null;
  });
  return lines.map((text, i) => {
    let id = byText[i] ?? null;
    const same = saved[i];
    if (!id && same && !used.has(same.id) && !lines.includes(same.text)) {
      id = same.id;
      used.add(id);
    }
    return { id, text };
  });
}
