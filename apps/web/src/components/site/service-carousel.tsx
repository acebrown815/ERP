"use client";

import { useRef } from "react";

export type CarouselService = { title: string; text: string; image: string; href?: string };

/** A sliding row of service cards: three across on desktop, one on phones. Swipe or scroll on touch, or use the
 * arrow buttons; it snaps card by card. Uses the browser's own scrolling, no carousel library. */
export function ServiceCarousel({ services }: { services: CarouselService[] }) {
  const track = useRef<HTMLUListElement>(null);

  const go = (dir: 1 | -1) => {
    const el = track.current;
    if (!el) return;
    const card = el.querySelector("li");
    const step = card ? card.getBoundingClientRect().width + 24 : el.clientWidth;
    const atEnd = el.scrollLeft + el.clientWidth >= el.scrollWidth - 4;
    const atStart = el.scrollLeft <= 4;
    // Loop round at either end, like the original.
    if (dir === 1 && atEnd) el.scrollTo({ left: 0, behavior: "smooth" });
    else if (dir === -1 && atStart) el.scrollTo({ left: el.scrollWidth, behavior: "smooth" });
    else el.scrollBy({ left: dir * step, behavior: "smooth" });
  };

  return (
    <div className="svc-carousel">
      <ul ref={track} className="svc-track" tabIndex={0} aria-label="Services">
        {services.map((s) => (
          <li key={s.title} className="svc-slide">
            <article className="svc-card">
              {/* eslint-disable-next-line @next/next/no-img-element -- local preview images */}
              <img src={s.image} alt="" loading="lazy" />
              <div className="svc-body">
                <h3>{s.title}</h3>
                <p>{s.text}</p>
                {s.href && (
                  <a className="svc-more" href={s.href} target="_blank" rel="noreferrer">
                    Read more <span aria-hidden="true">→</span>
                  </a>
                )}
              </div>
            </article>
          </li>
        ))}
      </ul>
      <div className="svc-nav">
        <button type="button" onClick={() => go(-1)} aria-label="Previous services">←</button>
        <button type="button" onClick={() => go(1)} aria-label="Next services">→</button>
      </div>
    </div>
  );
}
