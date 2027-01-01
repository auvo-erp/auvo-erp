import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { InboxPage } from "./InboxPage";
import type { MessageList } from "./api";

const LIST: MessageList = {
  total: 1,
  unread: 1,
  items: [
    {
      id: "m1",
      mailbox_id: "b1",
      mailbox_name: "Posteingang",
      mailbox_role: "inbox",
      sender_addr: "kunde@example.com",
      sender_name: "Muster GmbH",
      subject: "Frage zur Folierung",
      received_at: "2026-12-01T10:00:00Z",
      seen: false,
      flagged: false,
      answered: false,
      status: "new",
      party_id: "p1",
      party_name: "Muster GmbH",
      contact_id: null,
      suggestion_party_id: null,
      suggestion_party_name: null,
      attachments: 1,
    },
  ],
};

function show(element: ReactNode) {
  const fetch = vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    const body = url.includes("/mailboxes")
      ? [{ id: "b1", parent_id: null, name: "Posteingang", role: "inbox", unread: 1 }]
      : LIST;
    return new Response(JSON.stringify(body), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  });
  vi.stubGlobal("fetch", fetch);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={createMemoryRouter([{ path: "/", element }])} />
    </QueryClientProvider>,
  );
  return fetch;
}

afterEach(() => vi.unstubAllGlobals());

describe("Posteingang-Liste", () => {
  it("zeigt Mails mit Partei und Ungelesen-Zahl", async () => {
    show(<InboxPage />);
    expect(await screen.findByText("Frage zur Folierung")).toBeInTheDocument();
    expect(screen.getAllByText("Muster GmbH").length).toBeGreaterThan(0);
    expect(screen.getByText(/1 ungelesen/)).toBeInTheDocument();
  });
});
