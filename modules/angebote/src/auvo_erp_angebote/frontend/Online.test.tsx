import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";

import type { Online, Quote } from "./api";
import { OnlineCard } from "./OnlineCard";
import { SendCard, withLink } from "./SendCard";

const QUOTE = { id: "q1", number: "A1", status: "open", party_id: "p1", party_name: "Kim Brandt", sent_at: null } as Quote;
const ONLINE: Online = { ready: true, consumer: true, gaps: [], sent_to: null, sent_at: null, opened_at: null, answers: [] };

function show(node: React.ReactNode, online: Online) {
  const sent: unknown[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const path = String(input);
      if (path.endsWith("/send")) sent.push(JSON.parse(String(init?.body)));
      const body = path.endsWith("/online") ? online : path.endsWith("/send") ? QUOTE : [];
      return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    }),
  );
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{node}</QueryClientProvider>);
  return sent;
}
const card = (
  <SendCard quote={QUOTE} party={{ id: "p1", display_name: "Kim Brandt", email: "kim@example.com", contacts: [] }} contactId={null} onClose={() => undefined} />
);

afterEach(() => vi.unstubAllGlobals());

it("setzt den Link vor die Grußformel", () => {
  expect(withLink("Hallo\n\nMit freundlichen Grüßen\nMuster")).toMatch(/^Hallo\n\nHier .*\n\{link\}\n\nMit freundlichen Grüßen\nMuster$/);
  expect(withLink("Hallo")).toMatch(/\{link\}$/);
  expect(withLink("Hier: {link}")).toBe("Hier: {link}");
});

it("schickt den Link mit, wenn das Portal bereit ist", async () => {
  const sent = show(card, ONLINE);
  expect(await screen.findByLabelText(/Link zum Annehmen/)).toBeChecked();
  await userEvent.click(screen.getByRole("button", { name: /Senden/ }));
  await waitFor(() => expect(sent).toHaveLength(1));
  expect(sent[0]).toMatchObject({ online: true, body: expect.stringContaining("{link}") });
});

it("nennt bei Privatkunden, was noch fehlt", async () => {
  const sent = show(card, { ...ONLINE, gaps: ["AGB"] });
  expect(await screen.findByText(/Es fehlt: AGB/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: /Senden/ }));
  await waitFor(() => expect(sent).toHaveLength(1));
  expect(sent[0]).toMatchObject({ online: false, body: expect.not.stringContaining("{link}") });
});

it("zeigt die Antwort des Kunden", async () => {
  const answer = { status: "accepted", name: "Kim Brandt", comment: "Bitte bald", consumer: true, answered_at: "2026-12-28T10:00:00Z" } as const;
  show(<OnlineCard quote={QUOTE} canWrite={false} />, { ...ONLINE, sent_to: "kim@example.com", sent_at: "2026-12-27T10:00:00Z", answers: [answer] });
  expect(await screen.findByText("Verbindlich bestellt")).toBeInTheDocument();
  expect(screen.getByText("Bitte bald")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Link sperren" })).not.toBeInTheDocument();
});
