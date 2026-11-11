import "server-only";

import { readFileSync } from "node:fs";
import path from "node:path";

/**
 * Local-only preview of a "services carousel" home-page section, filled from
 * public/images/services-preview/services.json and the images beside it. That folder is git-ignored, so its
 * content is never committed or deployed, and this returns nothing outside the development server: the live
 * site keeps the SERVICES grid in app/(site)/page.tsx.
 */
export type PreviewService = { title: string; text: string; image: string; href?: string };
export type ServicesPreview = { title: string; intro: string; services: PreviewService[] };

const DIR = path.join(process.cwd(), "public", "images", "services-preview");

export function servicesPreview(): ServicesPreview | null {
  if (process.env.NODE_ENV !== "development") return null;
  try {
    const data = JSON.parse(readFileSync(path.join(DIR, "services.json"), "utf8")) as ServicesPreview;
    if (!data.services?.length) return null;
    return {
      ...data,
      services: data.services.map((s) => ({ ...s, image: `/images/services-preview/${s.image}` })),
    };
  } catch {
    return null;
  }
}
