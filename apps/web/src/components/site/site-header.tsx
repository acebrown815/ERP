"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { AccountLink } from "@/components/site/account-link";
import { COMPANY } from "@/lib/company";
import { LOGO, SITE_THEME_KEY } from "@/lib/site";

const NAV = [
  { href: "#services", label: "Services" },
  { href: "#work", label: "What we build" },
  { href: "#process", label: "Process" },
  { href: "#about", label: "About" },
  { href: "#faq", label: "FAQ" },
];

type Theme = "light" | "dark";

function siteRoot(): HTMLElement | null {
  return document.querySelector<HTMLElement>(".site");
}

/** The public site's header: navigation (a menu on phones), "Let's talk", staff sign-in, and the light/dark switch. */
export function SiteHeader() {
  const [open, setOpen] = useState(false);
  const [theme, setTheme] = useState<Theme>("light");

  useEffect(() => {
    setTheme(siteRoot()?.dataset.theme === "dark" ? "dark" : "light");
    const close = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("keydown", close);
    return () => document.removeEventListener("keydown", close);
  }, []);

  const toggle = () => {
    const next: Theme = theme === "dark" ? "light" : "dark";
    const root = siteRoot();
    if (root) root.dataset.theme = next;
    setTheme(next);
    try {
      localStorage.setItem(SITE_THEME_KEY, next);
    } catch {
      /* storage blocked: the choice lasts for this visit */
    }
  };

  const dark = theme === "dark";
  return (
    <header className="site-header" id="top">
      <div className="shell nav">
        <Link className="brand" href="/" aria-label={`${COMPANY.name} home`}>
          {/* eslint-disable-next-line @next/next/no-img-element -- small static logo */}
          <img className="brand-logo" src={LOGO} alt="" width={40} height={40} />
          <span>
            {COMPANY.name}
            <small>{COMPANY.tagline.toUpperCase()}</small>
          </span>
        </Link>
        <nav className={`nav-links${open ? " open" : ""}`} id="site-nav" aria-label="Main navigation">
          {NAV.map((n) => (
            <a key={n.href} href={n.href} onClick={() => setOpen(false)}>{n.label}</a>
          ))}
        </nav>
        <div className="nav-actions">
          <a className="button button-small nav-cta" href="#contact">Let&apos;s talk <span aria-hidden="true">↗</span></a>
          <AccountLink className="button button-small account-link" />
          <button
            className="theme-toggle"
            type="button"
            aria-pressed={dark}
            aria-label={`Switch to ${dark ? "light" : "dark"} theme`}
            title="Toggle light and dark theme"
            onClick={toggle}
          >
            <span className="theme-icon" aria-hidden="true">{dark ? "☀" : "☾"}</span>
            <span className="theme-label">{dark ? "Light" : "Dark"}</span>
          </button>
          <button className="menu-toggle" type="button" aria-expanded={open} aria-controls="site-nav" aria-label="Toggle navigation" onClick={() => setOpen((o) => !o)}>
            <span></span><span></span><span></span>
          </button>
        </div>
      </div>
    </header>
  );
}
