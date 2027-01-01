import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { PartialState } from "./api";
import { FromOrder } from "./InvoiceParts";

const STATE: PartialState = {
  allowed: true,
  started: false,
  problem: null,
  lines: [
    { line_id: "l1", name: "Schild", unit: "C62", ordered: "10.000", delivered: "5.000", billed: "2.000", open: "8.000", suggested: "3.000" },
    { line_id: "l2", name: "Montage", unit: "C62", ordered: "1.000", delivered: "0.000", billed: "0.000", open: "1.000", suggested: "0.000" },
    { line_id: "l3", name: "Entwurf", unit: "C62", ordered: "1.000", delivered: "1.000", billed: "1.000", open: "0.000", suggested: "0.000" },
  ],
};

function show(state: PartialState) {
  const sent: unknown[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (_: RequestInfo | URL, init?: RequestInit) => {
      if (init?.method === "POST") sent.push(JSON.parse(String(init.body)));
      return new Response(JSON.stringify(init?.method === "POST" ? { id: "i1" } : state), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    }),
  );
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <FromOrder orderId="o1" />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return sent;
}

afterEach(() => vi.unstubAllGlobals());

describe("Rechnung aus Auftrag", () => {
  it("bietet Teilrechnungen nur an, wenn sie erlaubt sind", async () => {
    show({ ...STATE, allowed: false });
    await waitFor(() => expect(screen.getByRole("button", { name: "Entwurf anlegen" })).toBeEnabled());
    expect(screen.getAllByRole("radio")).toHaveLength(3);
    expect(screen.queryByLabelText(/^Teilrechnung/)).not.toBeInTheDocument();
  });

  it("schlägt das Gelieferte vor und weist auf mehr hin", async () => {
    const sent = show(STATE);
    const user = userEvent.setup();
    await user.click(await screen.findByLabelText(/^Teilrechnung/));
    expect(screen.getByLabelText("Jetzt berechnen: Schild")).toHaveValue("3");
    expect(screen.queryByLabelText("Jetzt berechnen: Entwurf")).not.toBeInTheDocument();
    expect(screen.queryByText(/Mehr als laut Lieferschein/)).not.toBeInTheDocument();
    await user.type(screen.getByLabelText("Jetzt berechnen: Montage"), "0,5");
    expect(screen.getByText(/Mehr als laut Lieferschein geliefert: Montage/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Entwurf anlegen" }));
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toMatchObject({
      kind: "partial",
      lines: [
        { line_id: "l1", quantity: "3" },
        { line_id: "l2", quantity: "0.5" },
      ],
    });
  });

  it("lässt nach der ersten nur noch Teilrechnungen zu und nennt den Grund, wenn nichts offen ist", async () => {
    show({ ...STATE, started: true, problem: "Es ist schon alles berechnet, zum Teil in Entwürfen" });
    expect(await screen.findByText(/schon alles berechnet/)).toBeInTheDocument();
    expect(screen.getAllByRole("radio")).toHaveLength(1);
    expect(screen.getByRole("button", { name: "Entwurf anlegen" })).toBeDisabled();
  });
});
