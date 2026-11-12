import type { MetadataRoute } from "next";

import { COMPANY } from "@/lib/company";

/** The public pages (src/middleware.ts PUBLIC_PATHS). */
export default function sitemap(): MetadataRoute.Sitemap {
  return [
    { url: `${COMPANY.url}/`, changeFrequency: "monthly", priority: 1 },
    { url: `${COMPANY.url}/services`, changeFrequency: "monthly", priority: 0.9 },
    { url: `${COMPANY.url}/partners`, changeFrequency: "monthly", priority: 0.8 },
    { url: `${COMPANY.url}/faq`, changeFrequency: "monthly", priority: 0.6 },
    { url: `${COMPANY.url}/privacy`, changeFrequency: "yearly", priority: 0.3 },
    { url: `${COMPANY.url}/terms`, changeFrequency: "yearly", priority: 0.3 },
  ];
}
