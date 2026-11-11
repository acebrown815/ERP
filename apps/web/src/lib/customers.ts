/**
 * Customers shown on the home page's "Trusted by" strip.
 *
 * Only real customers who have agreed to be shown. Keep their written OK (an email is enough). Logos must come
 * from the customer or their official press page, never from another company's website.
 *
 * - `logo`: a file in public/images/customers/ (SVG best; else a PNG with a transparent background, ~400px wide).
 *   Without one, the name is shown as text.
 * - Nothing is shown while this list is empty.
 */
export type Customer = { name: string; logo?: string; url?: string };

export const CUSTOMERS: Customer[] = [
  // { name: "Example Logistics", logo: "/images/customers/example-logistics.svg" },
  // { name: "Example Health" },
];

/** The strip's heading. Word it to match what is true, e.g. "Companies our engineers have delivered for". */
export const CUSTOMERS_TITLE = "Trusted by teams at";
