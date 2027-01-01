import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";

import { PortalPage, type PortalState, type Withdrawal } from "./PortalPage";

const STATE: PortalState = { url: "https://kunden.example.com", documents: [], consumer_gaps: ["AGB", "Widerrufsbelehrung"] };
const OPEN: Withdrawal = {
  id: "w1",
  name: "Kim Brandt",
  contract: "Angebot A1",
  scope: null,
  email: "kim@example.com",
  received_at: "2026-12-28T10:00:00Z",
  path: "/angebote/q1",
  party_id: null,
  handled_at: null,
  handled_by: null,
  note: null,
};

afterEach(() => vi.unstubAllGlobals());

it("zeigt fehlende Texte und legt einen Widerruf als bearbeitet ab", async () => {
  const sent: unknown[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const path = String(input);
      let body: unknown = [];
      if (path === "/api/auth/me") body = { permissions: ["portal.*"], modules: ["portal"], mfa: { state: "ok" } };
      else if (path === "/api/portal/state") body = STATE;
      else if (path === "/api/portal/withdrawals") body = [OPEN];
      else if (path.endsWith("/handle")) sent.push(JSON.parse(String(init?.body)));
      return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    }),
  );
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <PortalPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  expect(await screen.findByText(/Es fehlt: AGB, Widerrufsbelehrung/)).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Vertrag öffnen" })).toHaveAttribute("href", "/angebote/q1");
  expect(screen.getByText("Umfang: gesamter Vertrag")).toBeInTheDocument();
  await userEvent.type(await screen.findByLabelText("Notiz"), "Ware zurück");
  await userEvent.click(screen.getByRole("button", { name: "Als bearbeitet ablegen" }));
  await waitFor(() => expect(sent).toEqual([{ done: true, note: "Ware zurück" }]));
});
