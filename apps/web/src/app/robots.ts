import type { MetadataRoute } from "next";

import { COMPANY } from "@/lib/company";

// Search engines may index the public pages; everything else is the ERP behind sign-in.
export default function robots(): MetadataRoute.Robots {
  return {
    rules: [{ userAgent: "*", allow: "/$", disallow: "/" }],
    sitemap: `${COMPANY.url}/sitemap.xml`,
  };
}
