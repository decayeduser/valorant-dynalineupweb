import path from "path";
import { fileURLToPath } from "url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const isStandalone = process.env.NEXT_OUTPUT === "standalone";
const basePath = (process.env.NEXT_PUBLIC_BASE_PATH || "").replace(/\/$/, "");

/** @type {import('next').NextConfig} */
const nextConfig = {
  output: isStandalone ? "standalone" : "export",
  trailingSlash: true,
  ...(basePath ? { basePath } : {}),
  ...(isStandalone
    ? {
        experimental: {
          outputFileTracingRoot: path.join(__dirname, "../../"),
        },
      }
    : {}),
  transpilePackages: ["@dvalolineup/api-types", "three"],
  images: {
    unoptimized: true,
  },
};

export default nextConfig;
