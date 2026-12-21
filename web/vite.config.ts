/// <reference types="vitest/config" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The UI calls /api/...; the dev server forwards it to uvicorn without the prefix.
// TIEOUT_API overrides the target, e.g. TIEOUT_API=http://127.0.0.1:8011 npm run dev
const env = (globalThis as { process?: { env: Record<string, string | undefined> } }).process?.env;
const target = env?.TIEOUT_API ?? "http://127.0.0.1:8000";
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/api": {
        target,
        rewrite: (p) => p.replace(/^\/api/, ""),
      },
    },
  },
  test: { environment: "node" },
});
