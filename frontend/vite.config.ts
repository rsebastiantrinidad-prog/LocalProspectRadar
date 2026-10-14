import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// En desarrollo el front corre en :5173 y le pasa /api a la API de FastAPI (:8000).
// `npm run build` deja el sitio en dist/, que la API sirve directamente en http://127.0.0.1:8000.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    strictPort: true,
    proxy: { "/api": "http://127.0.0.1:8000" },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test-setup.ts"],
    css: false,
  },
});
