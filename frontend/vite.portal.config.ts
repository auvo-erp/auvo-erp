import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";

// Kundenportal (seit 0.85): eigene kleine Oberfläche unter eigener Adresse, ohne Code des ERP.
// `npm run build` legt sie nach dist-portal/. Zum Arbeiten mit Neuladen: `npm run dev:portal`.
export default defineConfig({
  root: fileURLToPath(new URL("./portal", import.meta.url)),
  plugins: [react()],
  build: { outDir: "../dist-portal", emptyOutDir: true },
  server: { host: "127.0.0.1", port: 5174, strictPort: true, proxy: { "/api": "http://127.0.0.1:8001" } },
});
