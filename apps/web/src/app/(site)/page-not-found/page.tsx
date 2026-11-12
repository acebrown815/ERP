import type { Metadata } from "next";
import { notFound } from "next/navigation";

export const metadata: Metadata = { title: "Page not found", robots: { index: false } };

// Visitors' unknown addresses are rewritten here (src/middleware.ts), so they get the public site's 404 page with a
// real 404 status, instead of the staff sign-in page.
export default function PageNotFound() {
  notFound();
}
