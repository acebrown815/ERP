import { NextResponse, type NextRequest } from "next/server";

/** Open to everyone: the company's public pages (src/app/(site)) and the sign-in page. */
export const PUBLIC_PATHS = new Set(["/", "/services", "/partners", "/faq", "/privacy", "/terms", "/login"]);

/** The ERP's top-level sections (the folders in src/app/(app); a unit test keeps this list in step). Visitors who
 * aren't signed in are sent to sign in for these; any other unknown address gets the public 404 page. */
export const ERP_SECTIONS = new Set([
  "accounting",
  "bidding",
  "calendar",
  "dashboard",
  "employees",
  "github",
  "mail",
  "me",
  "parties",
  "projects",
  "reports",
  "settings",
  "weekly-report",
]);

// Cheap pre-check only: real session validation happens in the API on every request.
export function middleware(request: NextRequest) {
  const { pathname, search } = request.nextUrl;
  const hasSession = request.cookies.has("erp_session");

  if (!hasSession && !PUBLIC_PATHS.has(pathname)) {
    if (!ERP_SECTIONS.has(pathname.split("/")[1] ?? "")) {
      return NextResponse.rewrite(new URL("/page-not-found", request.url));
    }
    const url = new URL("/login", request.url);
    url.searchParams.set("next", pathname + search);
    return NextResponse.redirect(url);
  }
  return NextResponse.next();
}

export const config = {
  matcher: ["/((?!api|_next|favicon.ico|robots.txt|sitemap.xml|.*\.(?:png|svg|ico|webp|jpe?g|mp4|webm)$).*)"],
};
