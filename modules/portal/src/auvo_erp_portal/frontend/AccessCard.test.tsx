import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";

import { type Access, AccessCard } from "./AccessCard";

const PERSON: Access = {
  party_id: "p1",
  contact_id: "c1",
  name: "Kim Brandt",
  email: "kim@example.com",
  enabled: false,
  invited_at: null,
  last_login_at: null,
};

afterEach(() => vi.unstubAllGlobals());

it("schaltet frei und lädt danach ein", async () => {
  const sent: [string, unknown][] = [];
  let enabled = false;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const path = String(input);
      if (init?.method === "PUT") enabled = true;
      if (init?.body) sent.push([path, JSON.parse(String(init.body))]);
      const people = [
        { ...PERSON, contact_id: null, name: "Allgemeine Adresse", email: null },
        { ...PERSON, enabled },
      ];
      const me = { permissions: ["portal.*"], modules: ["portal"], mfa: { state: "ok" } };
      const body = path === "/api/auth/me" ? me : { ready: true, people };
      return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    }),
  );
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <AccessCard partyId="p1" />
    </QueryClientProvider>,
  );
  const box = await screen.findByLabelText("Kim Brandt");
  await waitFor(() => expect(box).toBeEnabled());
  expect(screen.getByLabelText("Allgemeine Adresse")).toBeDisabled(); // ohne E-Mail
  expect(screen.queryByRole("button")).not.toBeInTheDocument();
  await userEvent.click(box);
  await userEvent.click(await screen.findByRole("button", { name: "Einladung senden" }));
  await waitFor(() =>
    expect(sent).toEqual([
      ["/api/portal/parties/p1/access", { contact_id: "c1", enabled: true }],
      ["/api/portal/parties/p1/access/invite", { contact_id: "c1" }],
    ]),
  );
});
