"use client";

import { useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

import { textOf } from "@/lib/rich-text";
import { placeItems } from "@/lib/weekly-plans";

type Item = { id: string; text: string };

/** Last week's plan as written, with each item's outcome (a badge, or the buttons to mark it) at the line the item
 * was read from (placeItems). `shared`: that line holds more than one item, so the item should say which it is.
 * Items no line or heading clearly matches are listed under the text. */
export function InlinePlan<T extends Item>({
  html,
  plans,
  render,
  rest,
}: {
  html: string;
  plans: T[];
  render: (item: T, shared: boolean) => ReactNode;
  rest: (items: T[]) => ReactNode;
}) {
  const layout = useMemo(() => slot(html, plans), [html, plans]);
  const ref = useRef<HTMLDivElement>(null);
  const [slots, setSlots] = useState<[string, Element][]>([]);
  // The text goes in here, not through dangerouslySetInnerHTML: React may set that again (a remount, a dev double
  // render), leaving the outcomes drawn into slots no longer on the page. Written once per text, the slots stay put.
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.innerHTML = layout.html;
    const found: [string, Element][] = [];
    el.querySelectorAll("[data-plan-slot]").forEach((s) => found.push([s.getAttribute("data-plan-slot")!, s]));
    setSlots(found);
  }, [layout.html]);
  const byId = new Map(plans.map((p) => [p.id, p]));

  return (
    <div className="flex flex-col gap-4">
      <div ref={ref} className="rich-text" />
      {slots.map(([id, el]) => {
        const item = byId.get(id);
        return item ? createPortal(render(item, layout.shared.has(id)), el, id) : null;
      })}
      {layout.rest.length > 0 && rest(plans.filter((p) => layout.rest.includes(p.id)))}
    </div>
  );
}

function slot(html: string, plans: Item[]): { html: string; rest: string[]; shared: Set<string> } {
  if (typeof DOMParser === "undefined") return { html, rest: plans.map((p) => p.id), shared: new Set() };
  const root = new DOMParser().parseFromString(`<div>${html}</div>`, "text/html").body.firstElementChild!;
  // Lines: list items, and paragraphs outside lists. Headings only for items no line matches (placeItems).
  const blocks = [...root.querySelectorAll("li, p")].filter((el) => el.tagName === "LI" || !el.closest("li"));
  const headings = [...root.querySelectorAll("h1, h2, h3, h4, h5, h6")];
  const lines = [...blocks, ...headings];
  const lineText = (el: Element) => {
    const own = el.cloneNode(true) as Element;
    own.querySelectorAll("ul, ol").forEach((n) => n.remove()); // a list item's own words, not its sub-items'
    return own.textContent ?? "";
  };
  const at = placeItems(blocks.map(lineText), plans.map((p) => textOf(p.text)), headings.map(lineText));
  const rest: string[] = [];
  const count = new Map<number, number>();
  at.forEach((i) => i != null && count.set(i, (count.get(i) ?? 0) + 1));
  const shared = new Set<string>();
  plans.forEach((p, i) => {
    const n = at[i];
    const line = n == null ? null : lines[n];
    if (n == null || !line) return void rest.push(p.id);
    if ((count.get(n) ?? 0) > 1) shared.add(p.id);
    const target = line.tagName === "LI" ? (line.querySelector(":scope > p") ?? line) : line;
    const span = root.ownerDocument.createElement("span");
    span.setAttribute("data-plan-slot", p.id);
    target.append(span);
  });
  return { html: root.innerHTML, rest, shared };
}

/** An item without the heading the AI put in front ("Notion Expert, Startup Workspace Setup: check agents (Mon)" ->
 * "check agents (Mon)"): shown under its line, the heading is already right above. */
export function taskOnly(item: string): string {
  const cut = item.indexOf(": ");
  const task = cut > 0 ? item.slice(cut + 2).trim() : item;
  return task ? task.charAt(0).toUpperCase() + task.slice(1) : item;
}
