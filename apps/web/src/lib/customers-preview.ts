import "server-only";

import { readdirSync } from "node:fs";
import path from "node:path";

import type { Customer } from "@/lib/customers";

/**
 * Local-only preview of the "Trusted by" strip, with logos dropped into public/images/customers-preview/
 * (clients/ and partners/). That folder is git-ignored, so its logos are never committed or deployed, and this
 * returns nothing outside the development server: the live site only ever shows CUSTOMERS from customers.ts.
 */
export type PreviewRow = { title: string; customers: Customer[] };

const ROOT = path.join(process.cwd(), "public", "images", "customers-preview");

function row(folder: string, title: string): PreviewRow | null {
  let files: string[];
  try {
    files = readdirSync(path.join(ROOT, folder)).filter((f) => /\.(png|svg|webp|jpe?g)$/i.test(f)).sort();
  } catch {
    return null;
  }
  if (!files.length) return null;
  return {
    title,
    customers: files.map((f) => ({
      name: f.replace(/\.[^.]+$/, "").replace(/[_-]+/g, " "),
      logo: `/images/customers-preview/${folder}/${f}`,
    })),
  };
}

export function previewRows(): PreviewRow[] {
  if (process.env.NODE_ENV !== "development") return [];
  return [row("clients", "Clients"), row("partners", "Partners")].filter((r): r is PreviewRow => r !== null);
}
