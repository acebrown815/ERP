import { describe, expect, it } from "vitest";

import { tokensNotice, tokenState } from "./github-tokens";
import type { GithubToken } from "./types";

const NOW = new Date("2026-11-24T12:00:00Z");
const token = (over: Partial<GithubToken> = {}): GithubToken => ({
  id: "t",
  label: "personal",
  hint: "abcd",
  github_login: "me",
  status: "ok",
  limited_until: null,
  expires_at: null,
  last_used_at: null,
  last_error: null,
  created_at: "2026-11-01T00:00:00Z",
  ...over,
});

describe("a GitHub token's state", () => {
  it("is working, expiring, at its limit, or not working", () => {
    expect(tokenState(token(), NOW).kind).toBe("ok");
    expect(tokenState(token({ expires_at: "2026-11-27T12:00:00Z" }), NOW)).toMatchObject({ kind: "expiring", days: 3 });
    expect(tokenState(token({ expires_at: "2026-11-20T00:00:00Z" }), NOW)).toMatchObject({ kind: "broken", text: "Expired" });
    expect(tokenState(token({ limited_until: "2026-11-24T13:00:00Z" }), NOW).kind).toBe("limited");
    expect(tokenState(token({ limited_until: "2026-11-24T11:00:00Z" }), NOW).kind).toBe("ok"); // the limit has lifted
    expect(tokenState(token({ status: "invalid", last_error: "GitHub refused the token" }), NOW)).toMatchObject({
      kind: "broken",
      text: "GitHub refused the token",
    });
  });
});

describe("the notice about the shared tokens", () => {
  it("says nothing when all is well, and what's wrong otherwise", () => {
    expect(tokensNotice([token()], NOW)).toBeNull();
    expect(tokensNotice([], NOW)?.tone).toBe("bad");
    expect(tokensNotice([token({ status: "invalid" })], NOW)?.tone).toBe("bad");
    expect(tokensNotice([token(), token({ status: "invalid" })], NOW)).toEqual({ tone: "warn", text: "1 of the 2 tokens doesn't work." });
    expect(tokensNotice([token({ expires_at: "2026-11-26T00:00:00Z" })], NOW)?.text).toContain("expires within 7 days");
    expect(tokensNotice([token({ limited_until: "2026-11-24T13:00:00Z" })], NOW)?.text).toContain("rate limit");
  });
});
