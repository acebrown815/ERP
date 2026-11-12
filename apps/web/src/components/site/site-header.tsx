"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { AccountLink } from "@/components/site/account-link";
import { COMPANY } from "@/lib/company";
import { LOGO } from "@/lib/site";

const NAV = [
  { href: "/#services", label: "Services" },
  { href: "/#work", label: "Work with us" },
  { href: "/partners", label: "Opportunities" },
  { href: "/faq", label: "FAQ" },
];

/** The public site's header: navigation (a menu on phones) and staff sign-in. */
export function SiteHeader({ name }: { name: string }) {
  const [open, setOpen] = useState(false);

  useEffect(() => {
    const close = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("keydown", close);
    return () => document.removeEventListener("keydown", close);
  }, []);

  return (
    <header className="site-header" id="top">
      <div className="shell nav">
        <Link className="brand" href="/" aria-label={`${name} home`}>
          {/* eslint-disable-next-line @next/next/no-img-element -- small static logo */}
          <img className="brand-logo" src={LOGO} alt="" width={40} height={40} />
          <span>
            {name}
            <small>{COMPANY.tagline.toUpperCase()}</small>
          </span>
        </Link>
        <nav className={`nav-links${open ? " open" : ""}`} id="site-nav" aria-label="Main navigation">
          {NAV.map((n) => (
            <a key={n.href} href={n.href} onClick={() => setOpen(false)}>{n.label}</a>
          ))}
        </nav>
        <div className="nav-actions">
          <AccountLink className="button button-small account-link" />
          <button className="menu-toggle" type="button" aria-expanded={open} aria-controls="site-nav" aria-label="Toggle navigation" onClick={() => setOpen((o) => !o)}>
            <span></span><span></span><span></span>
          </button>
        </div>
      </div>
    </header>
  );
}
