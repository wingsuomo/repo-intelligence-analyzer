import path from "node:path";
import { fileURLToPath } from "node:url";
export default {
  devIndicators: false,
  // Local generation and native folder selection can exceed the 30s proxy default.
  experimental: { proxyTimeout: 3_600_000 },
  turbopack: {
    root: path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../.."),
  },
  async rewrites() {
    return [
      {
        source: "/api/v1/:path*",
        destination: "http://127.0.0.1:8007/api/v1/:path*",
      },
    ];
  },
};
