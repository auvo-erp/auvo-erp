import "@fontsource-variable/inter"; // Schrift lokal ausliefern, keine Anfrage an Google Fonts (DSGVO)
import "./index.css";

import { MutationCache, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { initTheme } from "./api/theme";
import { App } from "./App";
import { DialogProvider } from "./components/dialog";

initTheme(); // vor dem ersten Zeichnen, sonst blitzt die andere Ansicht auf

const queryClient: QueryClient = new QueryClient({
  // Der Belegfluss hängt an vielen Belegen: nach jeder gespeicherten Änderung neu laden
  mutationCache: new MutationCache({ onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["flow"] }) }),
  defaultOptions: {
    queries: { retry: 1, refetchOnWindowFocus: false },
  },
});

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <DialogProvider>
        <App />
      </DialogProvider>
    </QueryClientProvider>
  </StrictMode>,
);
