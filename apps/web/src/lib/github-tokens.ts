import type { GithubToken } from "@/lib/types";

/** A token expiring this soon is flagged (the API's dev_search service.EXPIRY_WARNING). */
export const EXPIRY_WARNING_DAYS = 7;

export type TokenState =
  | { kind: "broken"; text: string } // refused by GitHub, expired, or unreadable: not used
  | { kind: "limited"; text: string; until: string } // at its rate limit: used again after `until`
  | { kind: "expiring"; text: string; days: number } // works, but expires soon
  | { kind: "ok"; text: string };

const DAY = 24 * 60 * 60 * 1000;

export function tokenState(t: GithubToken, now: Date = new Date()): TokenState {
  if (t.status === "invalid") return { kind: "broken", text: t.last_error || "GitHub refused it" };
  if (t.expires_at && new Date(t.expires_at) <= now) return { kind: "broken", text: "Expired" };
  if (t.limited_until && new Date(t.limited_until) > now) {
    return { kind: "limited", text: "At GitHub's rate limit", until: t.limited_until };
  }
  if (t.expires_at) {
    const days = Math.ceil((new Date(t.expires_at).getTime() - now.getTime()) / DAY);
    if (days <= EXPIRY_WARNING_DAYS) return { kind: "expiring", text: days <= 1 ? "Expires within a day" : `Expires in ${days} days`, days };
  }
  return { kind: "ok", text: "Working" };
}

/** What to tell people about the shared tokens as a whole (every search uses any of them), or null when all is well. */
export function tokensNotice(tokens: GithubToken[] | undefined, now: Date = new Date()): { tone: "bad" | "warn"; text: string } | null {
  if (!tokens) return null;
  if (tokens.length === 0) return { tone: "bad", text: "There's no GitHub token yet: searches wait until someone adds one." };
  const states = tokens.map((t) => tokenState(t, now));
  const usable = states.filter((s) => s.kind !== "broken");
  const broken = states.length - usable.length;
  if (usable.length === 0) {
    return { tone: "bad", text: `None of the GitHub tokens work (${broken === 1 ? "it is" : "all are"} expired or refused): searches wait until someone fixes or adds one.` };
  }
  const parts: string[] = [];
  if (broken) parts.push(`${broken} of the ${states.length} tokens ${broken === 1 ? "doesn't" : "don't"} work`);
  const expiring = states.filter((s) => s.kind === "expiring").length;
  if (expiring) parts.push(`${expiring} ${expiring === 1 ? "expires" : "expire"} within ${EXPIRY_WARNING_DAYS} days`);
  if (usable.every((s) => s.kind === "limited")) parts.push("all working tokens are at GitHub's rate limit for now");
  return parts.length ? { tone: "warn", text: `${parts.join("; ")}.` } : null;
}
