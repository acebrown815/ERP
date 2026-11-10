import type { NextConfig } from "next";

// In development the browser talks to Next.js only; /api is proxied to FastAPI so cookies stay
// same-origin. In production Caddy routes /api to the API directly (infra/Caddyfile).
const apiUrl = process.env.API_URL ?? "http://127.0.0.1:8000";

function securityHeaders(imgSrc: string) {
  return [
    { key: "X-Frame-Options", value: "DENY" },
    { key: "X-Content-Type-Options", value: "nosniff" },
    { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
    { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=(), payment=()" },
    // Same-origin only; Next.js needs inline styles/scripts for hydration.
    {
      key: "Content-Security-Policy",
      value: [
        "default-src 'self'",
        "script-src 'self' 'unsafe-inline'" + (process.env.NODE_ENV === "development" ? " 'unsafe-eval'" : ""),
        "style-src 'self' 'unsafe-inline'",
        `img-src ${imgSrc}`,
        "font-src 'self' data:",
        "connect-src 'self'",
        "frame-ancestors 'none'",
        "base-uri 'self'",
        "form-action 'self'",
      ].join("; "),
    },
  ];
}

const config: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${apiUrl}/api/:path*` }];
  },
  async headers() {
    return [
      // Everywhere but Mail: images from this site only.
      { source: "/:path((?!mail(?:/|$)).*)", headers: securityHeaders("'self' data: blob:") },
      // Mail: an email's own images come from anywhere, but only once the reader chooses "Show images" (the
      // email's frame has its own, stricter policy until then: components/mail/message-body.tsx).
      { source: "/mail", headers: securityHeaders("'self' data: blob: https:") },
      { source: "/mail/:path*", headers: securityHeaders("'self' data: blob: https:") },
    ];
  },
};

export default config;
