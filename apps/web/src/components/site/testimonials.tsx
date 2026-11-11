import type { Testimonial } from "@/lib/testimonials";

/** Quotes from customers and partners. Renders nothing without any. */
export function Testimonials({ items }: { items: Testimonial[] }) {
  if (items.length === 0) return null;
  return (
    <div className="quotes">
      <p className="models-title">WHAT CUSTOMERS AND PARTNERS SAY</p>
      <div className="quotes-grid">
        {items.map((t) => (
          <figure key={t.name + t.quote.slice(0, 20)} className="quote-card reveal">
            <span className="quote-kind">{t.kind}</span>
            <blockquote>“{t.quote}”</blockquote>
            <figcaption>
              {t.photo ? (
                // eslint-disable-next-line @next/next/no-img-element -- small square photo
                <img className="quote-avatar" src={t.photo} alt="" width={40} height={40} loading="lazy" />
              ) : (
                <span className="quote-avatar" aria-hidden="true">{t.name.split(" ").map((w) => w[0]).slice(0, 2).join("")}</span>
              )}
              <span><strong>{t.name}</strong><small>{t.role}{t.company ? `, ${t.company}` : ""}</small></span>
            </figcaption>
          </figure>
        ))}
      </div>
    </div>
  );
}
