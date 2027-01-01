import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { describe, expect, it } from "vitest";

import { http } from "../api/http";
import { mockApi } from "../test/api";
import { RequireAuth } from "./RequireAuth";

function renderGuarded(child: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter(
    [
      { path: "/", element: <RequireAuth>{child}</RequireAuth> },
      { path: "/anmelden", element: <p>Anmeldeseite</p> },
    ],
    { initialEntries: ["/"] },
  );
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
}

function Probe() {
  return <p>Inhalt</p>;
}

describe("RequireAuth", () => {
  it("führt bei abgelaufener Sitzung zur Anmeldung statt bei „Lädt …“ zu hängen", async () => {
    mockApi({
      "GET /api/auth/me": () => [401, { detail: "Nicht angemeldet" }],
      "GET /api/menu": () => [401, { detail: "Nicht angemeldet" }],
    });
    // eine andere Anfrage meldet 401, während „angemeldet?“ noch läuft
    void http.get("/api/menu").catch(() => undefined);
    renderGuarded(<Probe />);
    expect(await screen.findByText("Anmeldeseite")).toBeInTheDocument();
  });
});
