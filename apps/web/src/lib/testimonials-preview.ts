import "server-only";

import { readFileSync } from "node:fs";
import path from "node:path";

import type { Testimonial } from "@/lib/testimonials";

/**
 * Sample testimonials for trying out the layout, read from the git-ignored
 * public/images/testimonials-preview/testimonials.json. They are made up, so this returns nothing outside the
 * development server: the live site only ever shows TESTIMONIALS from testimonials.ts.
 */
export function testimonialsPreview(): Testimonial[] {
  if (process.env.NODE_ENV !== "development") return [];
  try {
    const file = path.join(process.cwd(), "public", "images", "testimonials-preview", "testimonials.json");
    return JSON.parse(readFileSync(file, "utf8")) as Testimonial[];
  } catch {
    return [];
  }
}
