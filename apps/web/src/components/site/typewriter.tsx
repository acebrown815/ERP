"use client";

import { useEffect, useState } from "react";

/** Types each word out letter by letter, pauses, deletes it, then moves to the next, with a blinking cursor.
 * Visitors who ask for reduced motion see the first word, still. Screen readers get the whole list once. */
export function Typewriter({ words, className }: { words: string[]; className?: string }) {
  const [text, setText] = useState(words[0] ?? "");

  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches || words.length === 0) return;
    let word = 0;
    let chars = 0;
    let deleting = false;
    let timer: ReturnType<typeof setTimeout>;
    const tick = () => {
      const full = words[word] ?? "";
      chars += deleting ? -1 : 1;
      setText(full.slice(0, chars));
      let delay = deleting ? 45 : 95;
      if (!deleting && chars === full.length) { deleting = true; delay = 1600; }
      else if (deleting && chars === 0) { deleting = false; word = (word + 1) % words.length; delay = 350; }
      timer = setTimeout(tick, delay);
    };
    setText("");
    timer = setTimeout(tick, 400);
    return () => clearTimeout(timer);
  }, [words]);

  return (
    <>
      <span className={className} aria-hidden="true">{text}</span>
      <span className="sr-only">{words.join(", ")}</span>
    </>
  );
}
