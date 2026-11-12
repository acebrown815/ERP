import type { MetadataRoute } from "next";

import { COMPANY } from "@/lib/company";

/** The public pages (src/middleware.ts PUBLIC_PATHS). */
export default function sitemap(): MetadataRoute.Sitemap {
  return [
    { url: `${COMPANY.url}/`, changeFrequency: "monthly", priority: 1 },
    { url: `${COMPANY.url}/faq`, changeFrequency: "monthly", priority: 0.6 },
  ];
}
