/**
 * Testimonials shown under "Work with us" on the home page.
 *
 * Only real quotes from real customers or partners, with their permission to publish them (keep it in writing).
 * Leave `company` out if they would rather not be named. Nothing is shown on the live site while this list is empty.
 */
/** `photo`: a square image in public/images/testimonials/ (they send it, ~160px); without one, their initials are shown. */
export type Testimonial = { quote: string; name: string; role: string; company?: string; kind: "Customer" | "Partner"; photo?: string };

export const TESTIMONIALS: Testimonial[] = [];
