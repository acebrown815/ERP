import type { Metadata } from "next";
import Link from "next/link";

import { ServicesHeroArt } from "@/components/site/hero-art";
import { ServiceArt } from "@/components/site/service-art";
import { companyName } from "@/lib/company-name";
import { SERVICES } from "@/lib/services";

export const metadata: Metadata = {
  title: "Services",
  description: "AI automation and training, data and machine learning, enterprise platforms, cloud and security: what we build and how.",
  alternates: { canonical: "/services" },
};

/** Every service (lib/services.ts) with an original illustration (components/site/service-art.tsx). */
export default async function ServicesPage() {
  const name = await companyName();
  return (
    <div className="sv">
      <header className="sv-hero">
        <div className="shell">
          <div className="sv-hero-grid">
            <div>
          <p className="legal-eyebrow"><span className="pulse" /> SERVICES</p>
          <h1>Everything we build,<br /><span className="gradient-text">in one place.</span></h1>
          <p className="sv-lede">
            From AI agents and team training to data platforms, enterprise systems, cloud and security. {name} plans,
            builds and supports each one around how your business actually works.
          </p>
            </div>
            <div className="sv-hero-art">
              <ServicesHeroArt />
            </div>
          </div>
          <nav className="sv-jump" aria-label="Jump to a service">
            {SERVICES.map((s, i) => (
              <a key={s.slug} href={`#${s.slug}`}><span>{String(i + 1).padStart(2, "0")}</span>{s.title}</a>
            ))}
          </nav>
        </div>
      </header>

      <div className="shell">
        {SERVICES.map((s, i) => (
          <section key={s.slug} id={s.slug} className={`sv-item${i % 2 ? " sv-flip" : ""}`}>
            <div className="sv-art">
              <ServiceArt slug={s.slug} />
            </div>
            <div className="sv-copy">
              <p className="sv-num">{String(i + 1).padStart(2, "0")} / {String(SERVICES.length).padStart(2, "0")}</p>
              <h2>{s.title}</h2>
              <p className="sv-tagline">{s.tagline}</p>
              <p className="sv-summary">{s.summary}</p>
              <h3>What&apos;s included</h3>
              <ul className="sv-includes">{s.includes.map((x) => <li key={x}>{x}</li>)}</ul>
              <ul className="sv-tools" aria-label="Typical tools">{s.tools.map((t) => <li key={t}>{t}</li>)}</ul>
            </div>
          </section>
        ))}

        <section className="sv-cta">
          <div>
            <h2>Not sure which service you need?</h2>
            <p>Tell us what you&apos;re trying to achieve. We&apos;ll suggest an approach, and an estimate, in plain language.</p>
          </div>
          <div className="sv-cta-actions">
            <Link className="button button-primary" href="/#contact">Start a project <span aria-hidden="true">↗</span></Link>
            <Link href="/faq">Read the FAQ <span aria-hidden="true">→</span></Link>
          </div>
        </section>
        <p className="sv-note">Product names such as Databricks, SAP, Microsoft, ServiceNow and Model N are trademarks of their owners. We are not affiliated with or endorsed by them.</p>
      </div>
    </div>
  );
}
