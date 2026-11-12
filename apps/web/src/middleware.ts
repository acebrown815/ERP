import { NextResponse, type NextRequest } from "next/server";

/** Open to everyone: the company's public pages (src/app/(site)) and the sign-in page. */
export const PUBLIC_PATHS = new Set(["/", "/faq", "/login"]);

// Cheap pre-check only: real session validation happens in the API on every request.
export function middleware(request: NextRequest) {
  const { pathname, search } = request.nextUrl;
  const hasSession = request.cookies.has("erp_session");

  if (!hasSession && !PUBLIC_PATHS.has(pathname)) {
    const url = new URL("/login", request.url);
    url.searchParams.set("next", pathname + search);
    return NextResponse.redirect(url);
  }
  return NextResponse.next();
}

export const config = {
  matcher: ["/((?!api|_next|favicon.ico|robots.txt|sitemap.xml|.*\.(?:png|svg|ico|webp|jpe?g|mp4|webm)$).*)"],
};
