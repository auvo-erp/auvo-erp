import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

// Im Entwicklungsbetrieb leitet Vite /api an das FastAPI-Backend weiter.
// So gibt es keine CORS-Probleme und das Frontend nutzt nur relative Pfade.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  // Schnittstelle für Frontend-Teile der Module (src/modules/<id>)
  resolve: { alias: { "@auvo/core": fileURLToPath(new URL("./src/module-api.ts", import.meta.url)) } },
  build: {
    rolldownOptions: {
      output: {
        // Bibliotheken in eine eigene Datei: ändert sich selten, bleibt im Browser-Cache
        codeSplitting: {
          groups: [{ name: "vendor", test: /node_modules[\\/](react|react-dom|react-router|scheduler|@tanstack)[\\/]/ }],
        },
      },
    },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["src/test/setup.ts"],
    // Kein Zugriff auf das Netz: fetch wird in jedem Test ersetzt
    unstubGlobals: true,
  },
  server: {
    host: "127.0.0.1",
    port: 5173,
    proxy: {
      "/api": "http://127.0.0.1:8000",
    },
  },
  // Der Dienst auvo-erp-web liefert den Build (dist/) mit `vite preview` aus: gleicher Port wie
  // der Entwicklungsserver, /api übernimmt preview aus server.proxy
  preview: {
    host: "127.0.0.1",
    port: 5173,
    strictPort: true,
  },
});
