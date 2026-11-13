import { describe, expect, it } from "vitest";

import { itemsToList, listToItems, textOf } from "./rich-text";

describe("a plan written as a list in the editor", () => {
  it("gives one item per bullet, formatting kept, empty bullets dropped", () => {
    const html = "<ul><li><p>Ship <strong>export</strong></p></li><li><p></p></li><li><p>Review <a href=\"https://x.dev\">PR</a></p></li></ul>";
    expect(listToItems(html)).toEqual(["Ship <strong>export</strong>", 'Review <a href="https://x.dev">PR</a>']);
  });

  it("flattens nested lists, counts plain paragraphs, and joins line breaks", () => {
    const html = "<p>Intro task</p><ol><li><p>One<br>more</p><ul><li><p>Sub</p></li></ul></li></ol>";
    expect(listToItems(html)).toEqual(["Intro task", "One more", "Sub"]);
  });

  it("round-trips saved items through the editor, one per line", () => {
    const items = ["A &amp; B", "<em>C</em>"];
    expect(listToItems(itemsToList(items))).toEqual(items);
    expect(itemsToList([])).toBe("");
  });

  it("counts headings and code blocks as lines too", () => {
    expect(listToItems("<h3>Release</h3><pre><code>npm run build</code></pre>")).toEqual(["Release", "<code>npm run build</code>"]);
  });

  it("reads the words for labels", () => {
    expect(textOf("Fix <strong>A &amp; B</strong> &lt;now&gt;")).toBe("Fix A & B <now>");
  });
});
