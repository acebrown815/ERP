"use client";

import { useEffect } from "react";

/** The template's motion: sections fade in as they scroll into view, and a soft glow follows the pointer.
 * Both are skipped for visitors who ask for reduced motion. */
export function SiteEffects() {
  useEffect(() => {
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const reveals = document.querySelectorAll<HTMLElement>(".site .reveal");
    let observer: IntersectionObserver | undefined;
    if ("IntersectionObserver" in window && !reduced) {
      observer = new IntersectionObserver(
        (entries) => {
          for (const entry of entries) {
            if (entry.isIntersecting) {
              entry.target.classList.add("visible");
              observer?.unobserve(entry.target);
            }
          }
        },
        { threshold: 0.08, rootMargin: "0px 0px 35px 0px" },
      );
      reveals.forEach((el) => observer?.observe(el));
    } else {
      reveals.forEach((el) => el.classList.add("visible"));
    }

    const glow = document.querySelector<HTMLElement>(".site .cursor-glow");
    const move = (e: PointerEvent) => {
      if (glow) {
        glow.style.left = `${e.clientX}px`;
        glow.style.top = `${e.clientY}px`;
      }
    };
    const follow = !reduced && window.matchMedia("(pointer:fine)").matches;
    if (follow) window.addEventListener("pointermove", move, { passive: true });
    return () => {
      observer?.disconnect();
      if (follow) window.removeEventListener("pointermove", move);
    };
  }, []);
  return null;
}
