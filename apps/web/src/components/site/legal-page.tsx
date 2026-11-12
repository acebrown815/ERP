import Link from "next/link";
import type { ReactNode } from "react";

import { LegalToc } from "@/components/site/legal-toc";
import { COMPANY } from "@/lib/company";

export type LegalSection = { id: string; title: string; body: ReactNode };

/** The layout shared by /privacy and /terms: a header, the key points at a glance, numbered sections with a
 * contents list beside them, and a way to ask questions. */
export function LegalPage({
  eyebrow,
  title,
  intro,
  updated,
  glance,
  sections,
  related,
}: {
  eyebrow: string;
  title: string;
  intro: ReactNode;
  updated: string;
  glance: { title: string; text: string }[];
  sections: LegalSection[];
  related: { href: string; label: string };
}) {
  return (
    <article className="legal">
      <header className="legal-hero">
        <div className="shell">
          <p className="legal-eyebrow"><span className="pulse" /> {eyebrow}</p>
          <h1>{title}</h1>
          <p className="legal-intro">{intro}</p>
          <p className="legal-meta">
            <span>Last updated <strong>{updated}</strong></span>
            <Link href={related.href}>{related.label} <span aria-hidden="true">→</span></Link>
          </p>
        </div>
      </header>

      <div className="shell">
        <section className="legal-glance" aria-label="At a glance">
          {glance.map((g, i) => (
            <div key={g.title} className="legal-glance-card">
              <span className="legal-glance-num" aria-hidden="true">{String(i + 1).padStart(2, "0")}</span>
              <h2>{g.title}</h2>
              <p>{g.text}</p>
            </div>
          ))}
        </section>

        <div className="legal-layout">
          <aside className="legal-aside">
            <LegalToc sections={sections.map(({ id, title: t }) => ({ id, title: t }))} />
          </aside>
          <div className="legal-body">
            {sections.map((s, i) => (
              <section key={s.id} id={s.id} className="legal-section">
                <h2>
                  <span className="legal-num">{String(i + 1).padStart(2, "0")}</span>
                  {s.title}
                </h2>
                <div className="legal-text">{s.body}</div>
              </section>
            ))}

            <div className="legal-contact">
              <div>
                <h2>Questions about this page?</h2>
                <p>Write to us and a real person will answer, usually within two business days.</p>
              </div>
              <div className="legal-contact-actions">
                {COMPANY.email && <a className="button button-primary" href={`mailto:${COMPANY.email}`}>{COMPANY.email} <span aria-hidden="true">↗</span></a>}
                {COMPANY.address && <span className="legal-address">{COMPANY.address}</span>}
              </div>
            </div>
          </div>
        </div>
      </div>
    </article>
  );
}
