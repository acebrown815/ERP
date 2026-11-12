import { readdirSync } from "node:fs";
import path from "node:path";

import { NextRequest } from "next/server";
import { describe, expect, it } from "vitest";

import { ERP_SECTIONS, middleware } from "./middleware";

const visit = (pathname: string, signedIn = false) => {
  const req = new NextRequest(new URL(pathname, "http://localhost:3000"));
  if (signedIn) req.cookies.set("erp_session", "x");
  return middleware(req);
};

describe("who sees what without signing in", () => {
  it("knows every ERP section", () => {
    const folders = readdirSync(path.join(__dirname, "app", "(app)"), { withFileTypes: true })
      .filter((d) => d.isDirectory() && !d.name.startsWith("[") && !d.name.startsWith("("))
      .map((d) => d.name)
      .sort();
    expect([...ERP_SECTIONS].sort()).toEqual(folders);
  });

  it("sends visitors to sign in for the ERP", () => {
    const res = visit("/projects/abc?tab=x");
    expect(res.status).toBe(307);
    expect(res.headers.get("location")).toBe("http://localhost:3000/login?next=%2Fprojects%2Fabc%3Ftab%3Dx");
  });

  it("shows visitors the public 404 for any other unknown address", () => {
    const res = visit("/no-such-page");
    expect(res.headers.get("x-middleware-rewrite")).toBe("http://localhost:3000/page-not-found");
  });

  it("leaves public pages and signed-in staff alone", () => {
    for (const p of ["/", "/services", "/partners", "/faq", "/privacy", "/terms", "/login"]) expect(visit(p).headers.get("x-middleware-next")).toBe("1");
    expect(visit("/projects", true).headers.get("x-middleware-next")).toBe("1");
  });
});
