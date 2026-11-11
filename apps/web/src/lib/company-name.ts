import "server-only";

import { COMPANY } from "@/lib/company";

const API_URL = process.env.API_URL ?? "http://127.0.0.1:8000";

/**
 * The display name from Settings → Company, for the public pages. Read fresh on every request, so a change there
 * shows on the next page load. When the API can't be reached the built-in name from lib/company.ts is used instead.
 */
export async function companyName(): Promise<string> {
  try {
    const res = await fetch(`${API_URL}/api/v1/public/company`, { cache: "no-store", signal: AbortSignal.timeout(3000) });
    if (!res.ok) return COMPANY.name;
    const data = (await res.json()) as { name?: string };
    return data.name?.trim() || COMPANY.name;
  } catch {
    return COMPANY.name;
  }
}

/** The site description, with the built-in name swapped for the configured one. */
export function companyDescription(name: string): string {
  return COMPANY.description.replaceAll(COMPANY.name, name);
}
