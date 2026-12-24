import type { NextConfig } from "next";

// The browser only ever talks to this Next.js origin: /api/* is proxied to FastAPI, so the
// backend's httpOnly cookie is first-party and no API URL or key is shipped to the client.
const BACKEND_URL = process.env.BACKEND_URL ?? "http://127.0.0.1:8000";

const nextConfig: NextConfig = {
  cacheComponents: true,
  partialPrefetching: true,
  // Compression would buffer the Genie SSE stream; the backend response is streamed as is.
  compress: false,
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${BACKEND_URL}/api/:path*` }];
  },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
