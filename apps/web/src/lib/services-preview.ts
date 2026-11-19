import "server-only";

import { readFileSync } from "node:fs";
import path from "node:path";

import { SERVICES } from "@/lib/services";

/**
 * Local-only preview of a "services carousel" home-page section, filled from
 * public/images/services-preview/services.json and the images beside it. That folder is git-ignored, so its
 * content is never committed or deployed, and this returns nothing outside the development server: the live
 * site keeps the SERVICES grid in app/(site)/page.tsx.
 */
export type PreviewService = { title: string; text: string; image: string; href?: string };
export type ServicesPreview = { title: string; intro: string; services: PreviewService[] };

const DIR = path.join(process.cwd(), "public", "images", "services-preview");

const key = (title: string) => title.toLowerCase().replace(/[^a-z0-9]/g, "");
const SLUGS = new Map(SERVICES.map((s) => [key(s.title), s.slug]));

/** The card's section on /services, matched by title ("Service Now" finds "ServiceNow"); else the page itself. */
function servicesHref(title: string): string {
  const slug = SLUGS.get(key(title));
  return slug ? `/services#${slug}` : "/services";
}

export function servicesPreview(): ServicesPreview | null {
  try {
    const data = JSON.parse(readFileSync(path.join(DIR, "services.json"), "utf8")) as ServicesPreview;
    if (!data.services?.length) return null;
    return {
      ...data,
      services: data.services.map((s) => ({
        ...s,
        image: `/images/services-preview/${s.image}`,
        href: servicesHref(s.title),
      })),
    };
  } catch {
    return null;
  }
}
