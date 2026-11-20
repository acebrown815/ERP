/** The weekly report's "Plan for next week": typed one item per line, saved as separate items that are marked done,
 * partly done or not done the week after. */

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

const STOP = new Set(["the", "and", "for", "with", "to", "of", "a", "an", "in", "on", "at", "by", "or", "is", "be", "it", "my"]);

function words(text: string): Set<string> {
  return new Set((text.toLowerCase().match(/[\p{L}\p{N}]+/gu) ?? []).filter((w) => !STOP.has(w)));
}

/** For each plan item, the line of the plan as written (by index) it was read from, or null when no line is a
 * clear match. The AI keeps the writer's wording but adds a heading as a prefix ("Calisen, EMH-142: ...") and may
 * split one line into several tasks. So words found in no line are left out (that prefix, the AI's own glue), and an
 * item goes to the line holding the most of the rest, when that is at least 60% of them. Lines may share items.
 *
 * Headings come second: they are usually context the AI put in front of the tasks under them, but a heading can be a
 * task itself ("3. Upwork Bid - 500 connects"). An item no line matches is tried against them; its index then counts
 * on from the lines (lines.length + the heading's index). */
export function placeItems(lines: string[], items: string[], headings: string[] = []): (number | null)[] {
  const first = match(lines, items);
  const left = items.filter((_, i) => first[i] === null);
  if (!left.length || !headings.length) return first;
  const second = match(headings, left);
  let k = 0;
  return first.map((at) => {
    if (at !== null) return at;
    const h = second[k++];
    return h == null ? null : lines.length + h;
  });
}

function match(lines: string[], items: string[]): (number | null)[] {
  const lineWords = lines.map(words);
  const known = new Set(lineWords.flatMap((l) => [...l]));
  return items.map((item) => {
    const w = [...words(item)].filter((x) => known.has(x));
    let best: number | null = null;
    let bestCommon = 0;
    lineWords.forEach((l, i) => {
      const common = w.filter((x) => l.has(x)).length;
      if (common > bestCommon) {
        best = i;
        bestCommon = common;
      }
    });
    return w.length && bestCommon / w.length >= 0.6 ? best : null;
  });
}
