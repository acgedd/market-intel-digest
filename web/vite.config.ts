import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { assetsInlineLimit, fontWoff2Only } from "./fontWoff2Only";

// The browser only ever talks to this one address; /api is forwarded to the backend,
// so the backend needs no CORS (stage 2 backend plan, addition A).
const apiTarget = process.env.MIR_API_TARGET ?? "http://127.0.0.1:8000";
const proxy = { "/api": { target: apiTarget, changeOrigin: false } };

export default defineConfig({
  plugins: [fontWoff2Only(), react(), tailwindcss()],
  server: { host: "127.0.0.1", port: 5173, strictPort: true, proxy },
  preview: { host: "127.0.0.1", port: Number(process.env.MIR_PREVIEW_PORT ?? 4173), strictPort: true, proxy },
  build: { sourcemap: false, assetsInlineLimit },
});
