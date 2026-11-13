/** Rich text is HTML, cleaned by the API before it is stored (apps/api/app/core/rich_text.py). */

const ENTITIES: Record<string, string> = { amp: "&", lt: "<", gt: ">", quot: '"', "#39": "'", "#x27": "'", nbsp: " " };

/** The words without the formatting, e.g. for a screen-reader label. */
export function textOf(html: string): string {
  return html
    .replace(/<[^>]*>/g, "")
    .replace(/&(amp|lt|gt|quot|#39|#x27|nbsp);/g, (_, e: string) => ENTITIES[e] ?? "")
    .trim();
}

/** A plan's saved items in the editor, as a bulleted list (empty: an empty editor). */
export function itemsToList(items: string[]): string {
  return items.length ? `<ul>${items.map((i) => `<li><p>${i}</p></li>`).join("")}</ul>` : "";
}

/** The editor's content as separate items: every line (a paragraph, a bullet, a heading, a quote or a code block)
 * is one item; nested lists are flattened. Line breaks inside an item become spaces. Empty ones are dropped. */
export function listToItems(html: string): string[] {
  if (!html.trim()) return [];
  const doc = new DOMParser().parseFromString(`<body>${html}</body>`, "text/html");
  return Array.from(doc.body.querySelectorAll("p, h3, h4, pre"))
    .map((p) => {
      p.querySelectorAll("br").forEach((br) => br.replaceWith(" "));
      return p.innerHTML.replace(/\s+/g, " ").trim();
    })
    .filter((item) => textOf(item));
}
