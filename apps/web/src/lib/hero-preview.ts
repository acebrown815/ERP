import "server-only";

import { readFileSync } from "node:fs";
import path from "node:path";

/**
 * Local-only preview of a video hero (full-screen background video with a typing headline), filled from
 * public/images/hero-preview/hero.json and the video beside it. That folder is git-ignored, so nothing in it is
 * committed or deployed, and this returns nothing outside the development server: the live site keeps its hero.
 */
export type HeroPreview = { video: string; line1: string; line2: string; words: string[]; sub?: string };

export function heroPreview(): HeroPreview | null {
  if (process.env.NODE_ENV !== "development") return null;
  try {
    const dir = path.join(process.cwd(), "public", "images", "hero-preview");
    const data = JSON.parse(readFileSync(path.join(dir, "hero.json"), "utf8")) as HeroPreview;
    if (!data.words?.length) return null;
    return { ...data, video: `/images/hero-preview/${data.video}` };
  } catch {
    return null;
  }
}
