import type { NextConfig } from "next";
import createNextIntlPlugin from "next-intl/plugin";

const withNextIntl = createNextIntlPlugin("./i18n/request.ts");

const apiProxy = (process.env.API_PROXY_URL || "").replace(/\/$/, "");

const nextConfig: NextConfig = {
  reactStrictMode: true,
  // Hostinger Node.js hosting injects standalone output; Docker/VPS uses this too.
  output: "standalone",
  webpack: (config) => {
    config.cache = false;
    return config;
  },
  async rewrites() {
    const dashboard = [
      { source: "/dashboard", destination: "/app" },
      { source: "/dashboard/:path*", destination: "/app/:path*" },
    ];
    if (!apiProxy) return dashboard;
    return [
      ...dashboard,
      { source: "/api/v1/:path*", destination: `${apiProxy}/api/v1/:path*` },
      { source: "/health", destination: `${apiProxy}/health` },
      { source: "/health/ready", destination: `${apiProxy}/health/ready` },
    ];
  },
};

export default withNextIntl(nextConfig);
