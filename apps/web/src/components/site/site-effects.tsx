"use client";

import { useEffect } from "react";

const PENDING = ".site .reveal:not(.visible)";

/** The template's motion: sections fade in as they scroll into view, and a soft glow follows the pointer.
 * Both are skipped for visitors who ask for reduced motion.
 *
 * This sits in the site layout, which stays mounted when moving between public pages (/ and /faq), so it can't
 * only look for `.reveal` elements once: a page opened by a link would stay invisible until a refresh. It watches
 * the page for new ones instead. */
export function SiteEffects() {
  useEffect(() => {
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const animate = "IntersectionObserver" in window && !reduced;
    const observer = animate
      ? new IntersectionObserver(
          (entries) => {
            for (const entry of entries) {
              if (entry.isIntersecting) {
                entry.target.classList.add("visible");
                observer?.unobserve(entry.target);
              }
            }
          },
          { threshold: 0.08, rootMargin: "0px 0px 35px 0px" },
        )
      : undefined;
    // Observing an element twice is harmless, so every pass can simply take all that aren't shown yet.
    const track = () =>
      document.querySelectorAll<HTMLElement>(PENDING).forEach((el) => (observer ? observer.observe(el) : el.classList.add("visible")));
    track();

    // New page content (a link to another public page, or anything rendered later): track it too, once per frame.
    let queued = 0;
    const changes = new MutationObserver(() => {
      if (!queued) queued = requestAnimationFrame(() => ((queued = 0), track()));
    });
    const site = document.querySelector(".site");
    if (site) changes.observe(site, { childList: true, subtree: true });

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
      changes.disconnect();
      if (queued) cancelAnimationFrame(queued);
      if (follow) window.removeEventListener("pointermove", move);
    };
  }, []);
  return null;
}
