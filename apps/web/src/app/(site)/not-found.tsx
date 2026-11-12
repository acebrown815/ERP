import Link from "next/link";

import { FAQ } from "@/lib/faq";

/** The public site's 404, inside its header and footer. Visitors reach it for any address that isn't a public page
 * or a section of the ERP (src/middleware.ts); public pages can also call notFound(). */
export default function NotFound() {
  return (
    <section className="nf shell">
      <div className="nf-art" aria-hidden="true">
        <div className="orbit orbit-1" />
        <div className="orbit orbit-2" />
        <span className="nf-code">404</span>
      </div>
      <div className="nf-copy">
        <p className="legal-eyebrow"><span className="pulse" /> PAGE NOT FOUND</p>
        <h1>This page took a<br /><span className="gradient-text">different route.</span></h1>
        <p className="nf-lede">The address may be mistyped, or the page has moved. These will get you back on track:</p>
        <div className="nf-actions">
          <Link className="button button-primary" href="/">Back to home <span aria-hidden="true">↗</span></Link>
          <Link className="button" href="/#contact">Contact us</Link>
        </div>
        <ul className="nf-links">
          <li><Link href="/#services">Our services <span aria-hidden="true">→</span></Link></li>
          <li><Link href="/faq">{FAQ.length} questions, answered <span aria-hidden="true">→</span></Link></li>
          <li><Link href="/privacy">Privacy policy <span aria-hidden="true">→</span></Link></li>
        </ul>
      </div>
    </section>
  );
}
