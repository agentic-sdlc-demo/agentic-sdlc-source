import type { NextConfig } from "next";

// The browser talks to this origin only (UI and BFF in one container): no third-party scripts, styles, fonts or
// network calls, and the pages cannot be framed.
const dev = process.env.NODE_ENV === "development";
const csp = [
  "default-src 'self'",
  "connect-src 'self'",
  `script-src 'self' 'unsafe-inline'${dev ? " 'unsafe-eval'" : ""}`, // Next.js inline bootstrap scripts; dev-only eval for React/Turbopack
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data:",
  "font-src 'self' data:",
  "frame-ancestors 'none'",
  "base-uri 'self'",
  "form-action 'self'",
].join("; ");

// `standalone` output: the container runs `node server.js` with only the files it needs.
const nextConfig: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  reactStrictMode: true,
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "Content-Security-Policy", value: csp },
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "no-referrer" },
        ],
      },
    ];
  },
};

export default nextConfig;
