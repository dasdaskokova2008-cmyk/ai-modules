import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In development the API runs on :8010 (`make dev-backend`, override with API_URL); in production FastAPI serves the built files.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { "/api": { target: process.env.API_URL ?? "http://127.0.0.1:8010", changeOrigin: true } },
  },
  build: { outDir: "dist", sourcemap: false, chunkSizeWarningLimit: 1500 },
});
