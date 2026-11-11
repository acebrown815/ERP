import { DM_Sans, Space_Grotesk } from "next/font/google";
import Link from "next/link";
import type { ReactNode } from "react";

import { AccountLink } from "@/components/site/account-link";
import { SiteEffects } from "@/components/site/site-effects";
import { SiteHeader } from "@/components/site/site-header";
import { COMPANY } from "@/lib/company";
import { LOGO, SITE_THEME_KEY } from "@/lib/site";

import "./site.css";

// The public pages: open to everyone, no sign-in (src/middleware.ts lists them). The look comes from the
// agency-saas-light-dark-v3 template, scoped to `.site` in site.css so it never touches the ERP.
const dmSans = DM_Sans({ subsets: ["latin"], variable: "--font-dm-sans", display: "swap" });
const spaceGrotesk = Space_Grotesk({ subsets: ["latin"], variable: "--font-space-grotesk", display: "swap" });

// Light by default; a visitor's choice is remembered. Runs before paint, so there is no flash of the other theme.
const themeScript = `try{var t=localStorage.getItem(${JSON.stringify(SITE_THEME_KEY)});if(t==="dark"||t==="light")document.currentScript.parentElement.dataset.theme=t}catch(e){}`;

export default function SiteLayout({ children }: { children: ReactNode }) {
  const year = new Date().getFullYear();
  const details = [COMPANY.legalName, COMPANY.registrationNumber && `Reg. no. ${COMPANY.registrationNumber}`].filter(Boolean);
  return (
    <div className={`site ${dmSans.variable} ${spaceGrotesk.variable}`} data-theme="light" suppressHydrationWarning>
      <script dangerouslySetInnerHTML={{ __html: themeScript }} />
      <a className="skip-link" href="#main">Skip to content</a>
      <div className="cursor-glow" aria-hidden="true" />
      <div className="noise" aria-hidden="true" />
      <SiteHeader />
      <main id="main">{children}</main>
      <footer className="footer">
        <div className="shell">
          <div className="footer-top">
            <div>
              <Link className="brand" href="/">
                {/* eslint-disable-next-line @next/next/no-img-element -- small static logo */}
                <img className="brand-logo" src={LOGO} alt="" width={40} height={40} />
                <span>{COMPANY.name}</span>
              </Link>
              <p>{COMPANY.tagline}: software, AI and data products, built to each customer&apos;s requirements.</p>
              {COMPANY.address && <p className="footer-address">{COMPANY.address}</p>}
            </div>
            <div className="footer-links">
              <div>
                <strong>EXPLORE</strong>
                <a href="#services">Services</a>
                <a href="#work">What we build</a>
                <a href="#process">Process</a>
              </div>
              <div>
                <strong>COMPANY</strong>
                <a href="#about">About</a>
                <a href="#faq">FAQ</a>
                <a href="#contact">Contact</a>
              </div>
              <div>
                <strong>CONNECT</strong>
                {COMPANY.email && <a href={`mailto:${COMPANY.email}`}>Email us ↗</a>}
                {COMPANY.phone && <a href={`tel:${COMPANY.phone.replace(/[^\d+]/g, "")}`}>{COMPANY.phone}</a>}
                <AccountLink />
              </div>
            </div>
          </div>
          <div className="footer-bottom">
            <span>© {year} {COMPANY.name.toUpperCase()}. ALL RIGHTS RESERVED.</span>
            {details.map((d) => <span key={d}>{d}</span>)}
            <a href="#top">BACK TO TOP ↑</a>
          </div>
        </div>
      </footer>
      <SiteEffects />
    </div>
  );
}
