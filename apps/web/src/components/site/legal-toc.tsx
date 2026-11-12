"use client";

import { useEffect, useRef, useState } from "react";

/** How far below the top of the window a section's heading must have passed to count as the one being read. A
 * clicked section lands about 115px down (the site's scroll padding plus .legal-section's scroll margin). */
const LINE = 170;

/** The contents list beside a legal page: highlights the section being read, and jumps to one on click. */
export function LegalToc({ sections }: { sections: { id: string; title: string }[] }) {
  const [active, setActive] = useState(sections[0]?.id);
  // While a click scrolls the page smoothly, keep the clicked item: the sections passed on the way don't count.
  const lockedUntil = useRef(0);

  useEffect(() => {
    let frame = 0;
    const update = () => {
      frame = 0;
      if (Date.now() < lockedUntil.current) return;
      const atBottom = window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 2;
      let current = sections[0]?.id;
      for (const s of sections) {
        const el = document.getElementById(s.id);
        if (el && el.getBoundingClientRect().top <= LINE) current = s.id;
      }
      // The last sections may never reach the line: at the very bottom, the last one is being read.
      if (atBottom) current = sections.at(-1)?.id;
      setActive(current);
    };
    const onScroll = () => {
      if (!frame) frame = requestAnimationFrame(update);
    };
    const onScrollEnd = () => {
      lockedUntil.current = 0;
    };
    update();
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("scrollend", onScrollEnd);
    return () => {
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("scrollend", onScrollEnd);
      if (frame) cancelAnimationFrame(frame);
    };
  }, [sections]);

  const choose = (id: string) => {
    setActive(id);
    // Released by the scrollend event; the timeout covers browsers without it, and clicks that don't scroll.
    lockedUntil.current = Date.now() + 1200;
  };

  return (
    <nav className="legal-toc" aria-label="On this page">
      <p className="legal-toc-title">On this page</p>
      <ol>
        {sections.map((s, i) => (
          <li key={s.id}>
            <a href={`#${s.id}`} aria-current={active === s.id ? "true" : undefined} onClick={() => choose(s.id)}>
              <span className="legal-toc-num">{String(i + 1).padStart(2, "0")}</span>
              {s.title}
            </a>
          </li>
        ))}
      </ol>
    </nav>
  );
}
