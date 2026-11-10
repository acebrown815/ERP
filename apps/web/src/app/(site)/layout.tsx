import Link from "next/link";
import type { ReactNode } from "react";

import { AccountLink } from "@/components/site/account-link";
import { COMPANY } from "@/lib/company";
import { LOGO } from "@/lib/site";

// The public pages: open to everyone, no sign-in (src/middleware.ts lists them).
const NAV = [
  { href: "/#services", label: "Services" },
  { href: "/#approach", label: "How we work" },
  { href: "/#technology", label: "Technology" },
  { href: "/#contact", label: "Contact" },
];

export default function SiteLayout({ children }: { children: ReactNode }) {
  const year = new Date().getFullYear();
  const details = [COMPANY.legalName, COMPANY.address, COMPANY.registrationNumber && `Reg. no. ${COMPANY.registrationNumber}`].filter(Boolean);
  return (
    <div className="flex min-h-dvh flex-col bg-background text-foreground">
      <header className="sticky top-0 z-30 border-b bg-background/85 backdrop-blur">
        <div className="mx-auto flex h-16 max-w-6xl items-center gap-6 px-4 sm:px-6">
          <Link href="/" className="flex items-center gap-2 font-semibold tracking-tight">
            {/* eslint-disable-next-line @next/next/no-img-element -- small static logo */}
            <img src={LOGO} alt="" width={32} height={32} className="size-8 rounded-full bg-white" />
            {COMPANY.name}
          </Link>
          <nav aria-label="Main" className="hidden flex-1 items-center gap-6 text-sm text-muted-foreground md:flex">
            {NAV.map((n) => (
              <a key={n.href} href={n.href} className="hover:text-foreground">{n.label}</a>
            ))}
          </nav>
          <div className="ml-auto md:ml-0">
            <AccountLink />
          </div>
        </div>
      </header>
      <main className="flex-1">{children}</main>
      <footer className="border-t bg-muted/30">
        <div className="mx-auto grid max-w-6xl gap-8 px-4 py-10 text-sm sm:px-6 md:grid-cols-3">
          <div>
            <p className="font-semibold">{COMPANY.name}</p>
            <p className="mt-1 text-muted-foreground">{COMPANY.tagline}</p>
            {COMPANY.location && <p className="mt-1 text-muted-foreground">{COMPANY.location}</p>}
          </div>
          <nav aria-label="Footer" className="flex flex-col gap-1.5 text-muted-foreground">
            {NAV.map((n) => (
              <a key={n.href} href={n.href} className="w-fit hover:text-foreground">{n.label}</a>
            ))}
          </nav>
          <div className="flex flex-col gap-1.5 text-muted-foreground">
            {COMPANY.email && <a href={`mailto:${COMPANY.email}`} className="w-fit hover:text-foreground">{COMPANY.email}</a>}
            {COMPANY.phone && <a href={`tel:${COMPANY.phone.replace(/[^\d+]/g, "")}`} className="w-fit hover:text-foreground">{COMPANY.phone}</a>}
            <Link href="/login" className="w-fit hover:text-foreground">Staff sign in</Link>
          </div>
        </div>
        <div className="border-t">
          <div className="mx-auto flex max-w-6xl flex-wrap gap-x-4 gap-y-1 px-4 py-4 text-xs text-muted-foreground sm:px-6">
            <span>© {year} {COMPANY.name}</span>
            {details.map((d) => <span key={d}>{d}</span>)}
          </div>
        </div>
      </footer>
    </div>
  );
}
