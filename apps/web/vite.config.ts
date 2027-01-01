import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

const api = process.env.RELAYOPS_API_URL ?? "http://127.0.0.1:8000";

// The API has no /api prefix of its own, and /tickets is also a screen. `changeOrigin` stays
// off: the API compares the Origin of a request with the host the browser sent it to.
const proxy = {
  "/api": { target: api, rewrite: (path: string) => path.replace(/^\/api/, "") },
};

export default defineConfig({
  plugins: [react()],
  server: { proxy, strictPort: true },
  preview: { proxy, strictPort: true },
  test: {
    environment: "jsdom",
    environmentOptions: { jsdom: { url: "http://localhost:3000" } },
    include: ["src/**/*.test.{ts,tsx}"],
    setupFiles: ["src/test/setup.ts"],
    restoreMocks: true,
  },
});
