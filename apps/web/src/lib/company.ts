/**
 * The company, as the public pages (chonryong.com/) show it. Fill in the details below before launch: anything left
 * empty is simply not shown, so the pages never display placeholders.
 */
type Company = {
  name: string;
  tagline: string;
  description: string;
  email: string;
  phone: string;
  location: string;
  legalName: string;
  address: string;
  registrationNumber: string;
  url: string;
};

export const COMPANY: Company = {
  name: "Chonryong",
  tagline: "AI-first software company",
  description:
    "Chonryong designs and builds custom software, AI and data products to each customer's requirements: AI assistants and automation, data platforms and analytics, and the web and mobile apps around them.",
  email: "contact@chonryong.com",
  phone: "(720) 310-5861",
  location: "Summerfield, Florida, USA",
  legalName: "",
  address: "8267 SE 161st Pl, Summerfield, FL 34491, USA",
  registrationNumber: "",
  /** Where the site lives: used for links shared on social media and for search engines. */
  url: process.env.NEXT_PUBLIC_SITE_URL ?? "https://chonryong.com",
};
