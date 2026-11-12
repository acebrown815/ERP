import { DM_Sans, Space_Grotesk } from "next/font/google";
import Link from "next/link";
import type { ReactNode } from "react";

import { AccountLink } from "@/components/site/account-link";
import { SiteEffects } from "@/components/site/site-effects";
import { SiteHeader } from "@/components/site/site-header";
import { COMPANY } from "@/lib/company";
import { companyName } from "@/lib/company-name";
import { servicesPreview } from "@/lib/services-preview";
import { LOGO } from "@/lib/site";

import "./site.css";

// The public pages: open to everyone, no sign-in (src/middleware.ts lists them). The look comes from the
// agency-saas-light-dark-v3 template, scoped to `.site` in site.css so it never touches the ERP.
const dmSans = DM_Sans({ subsets: ["latin"], variable: "--font-dm-sans", display: "swap" });
const spaceGrotesk = Space_Grotesk({ subsets: ["latin"], variable: "--font-space-grotesk", display: "swap" });

export default async function SiteLayout({ children }: { children: ReactNode }) {
  const name = await companyName();
  const year = new Date().getFullYear();
  const details = [COMPANY.legalName, COMPANY.registrationNumber && `Reg. no. ${COMPANY.registrationNumber}`].filter(Boolean);
  // The footer lists the same services the home page shows, so the two never disagree.
  const services = (servicesPreview()?.services ?? []).map((s) => s.title);
  return (
    <div className={`site ${dmSans.variable} ${spaceGrotesk.variable}`} data-theme="light">
      <a className="skip-link" href="#main">Skip to content</a>
      <div className="cursor-glow" aria-hidden="true" />
      <div className="noise" aria-hidden="true" />
      <SiteHeader name={name} />
      <main id="main">{children}</main>
      <footer className="footer">
        <div className="shell">
          <div className="footer-top">
            <div className="footer-about">
              <Link className="brand" href="/">
                {/* eslint-disable-next-line @next/next/no-img-element -- small static logo */}
                <img className="brand-logo" src={LOGO} alt="" width={40} height={40} />
                <span>{name}</span>
              </Link>
              <p>
                {COMPANY.tagline}. We build software, AI and data products for companies, and work as the engineering
                team behind agencies and consultants.
              </p>
              <div className="footer-cta">
                <Link className="button button-primary button-small" href="/#contact">Start a project <span aria-hidden="true">↗</span></Link>
                <Link className="button button-small footer-partner" href="/#partner">Become a partner <span aria-hidden="true">→</span></Link>
              </div>
            </div>
            <div className="footer-links">
              {services.length > 0 && (
                <div>
                  <strong>SERVICES</strong>
                  {services.map((s) => <Link key={s} href="/#services">{s}</Link>)}
                </div>
              )}
              <div>
                <strong>WORK WITH US</strong>
                <Link href="/#hire">Hire a complete team</Link>
                <Link href="/#partner">Partner with us</Link>
                <Link href="/partners">AI & tech opportunities</Link>
                <Link href="/faq">FAQ</Link>
              </div>
              <div>
                <strong>CONTACT</strong>
                {COMPANY.email && <a href={`mailto:${COMPANY.email}`}>{COMPANY.email}</a>}
                {COMPANY.phone && <a href={`tel:${COMPANY.phone.replace(/[^\d+]/g, "")}`}>{COMPANY.phone}</a>}
                {COMPANY.address && <span className="footer-address">{COMPANY.address}</span>}
                <AccountLink />
              </div>
            </div>
          </div>
        </div>
        {/* Outside the shell, so its top border runs the full width; the shell inside keeps the text aligned. */}
        <div className="footer-bottom">
          <div className="shell footer-bottom-inner">
            <span>© {year} {name.toUpperCase()}. ALL RIGHTS RESERVED.</span>
            {details.map((d) => <span key={d}>{d}</span>)}
            <span className="footer-legal">
              <Link href="/privacy">PRIVACY</Link>
              <Link href="/terms">TERMS</Link>
            </span>
            <a href="#top">BACK TO TOP ↑</a>
          </div>
        </div>
      </footer>
      <SiteEffects />
    </div>
  );
}
