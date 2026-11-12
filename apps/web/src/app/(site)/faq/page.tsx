import type { Metadata } from "next";

import { FAQ } from "@/lib/faq";

export const metadata: Metadata = {
  title: "Questions & answers",
  description: "Answers about AI training opportunities, earnings, platforms, accounts and working together.",
  alternates: { canonical: "/faq" },
};

/** Every question and answer (lib/faq.ts); the home page shows only the first few. Public (src/middleware.ts). */
export default function FaqPage() {
  return (
    <>
      <section className="faq-section faq-page section shell" id="faq">
        <div className="section-top reveal">
          <div>
            <h1>Good questions.<br /><span className="gradient-text">Straight answers.</span></h1>
          </div>
          <p>Everything people usually ask before we work together. Something missing? Ask us directly.</p>
        </div>
        <div className="faq-list">
          {FAQ.map((f, i) => (
            // The first one open, so the page never looks empty.
            <details key={f.q} className="reveal" open={i === 0}>
              <summary>{f.q}<span aria-hidden="true">+</span></summary>
              <p>{f.a}</p>
            </details>
          ))}
        </div>
      </section>
    </>
  );
}
