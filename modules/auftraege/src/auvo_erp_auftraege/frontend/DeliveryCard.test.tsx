import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { afterEach, expect, it, vi } from "vitest";

import { openQuantity, type Order, type OrderDocument, type OrderLine } from "./api";
import { DeliveryCard, RestQuestion } from "./DeliveryCard";
import { DocumentsCard } from "./DocumentsCard";

const line = (id: string, name: string, quantity: string, delivered: string, kind = "item") =>
  ({ id, name, quantity, delivered, kind, unit: "C62" }) as OrderLine;
const NOTE: OrderDocument = {
  id: "d1",
  kind: "delivery_note",
  revision: 1,
  created_at: "2026-12-28T10:00:00Z",
  sent_at: null,
  number: "AT202600001-1",
  delivery_date: "2026-12-28",
  cancelled_at: null,
  lines: [{ name: "T-Shirt", quantity: "2.000", unit: "C62" }],
};
const ORDER = {
  id: "o1",
  number: "AT202600001",
  status: "confirmed",
  delivery_state: "partial",
  documents: [NOTE],
  lines: [line("l1", "T-Shirt", "5.000", "2.000"), line("l2", "Cap", "4.000", "4.000"), line("l3", "Hinweis", "0", "0", "text")],
} as unknown as Order;

function show(element: ReactNode, status = 200, body: unknown = ORDER) {
  const fetch = vi.fn(
    async (_input: RequestInfo | URL, _init?: RequestInit) =>
      new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }),
  );
  vi.stubGlobal("fetch", fetch);
  render(<QueryClientProvider client={new QueryClient()}>{element}</QueryClientProvider>);
  return fetch;
}

afterEach(() => vi.unstubAllGlobals());

it("rechnet den offenen Rest ohne Rundungsreste", () => {
  expect(openQuantity(line("a", "", "0.300", "0.100"))).toBe(0.2);
  expect(openQuantity(line("a", "", "-2.000", "-1.000"))).toBe(-1);
  expect(openQuantity(line("a", "", "3.000", "0", "heading"))).toBe(0);
});

it("belegt den Rest vor und schickt die geänderte Menge", async () => {
  const fetch = show(<DeliveryCard order={ORDER} canCreate unsaved={false} />);
  const field = screen.getByLabelText("Jetzt liefern: T-Shirt");
  expect(field).toHaveValue("3");
  expect(screen.queryByLabelText("Jetzt liefern: Cap")).not.toBeInTheDocument(); // schon geliefert
  await userEvent.clear(field);
  await userEvent.type(field, "1,5");
  await userEvent.click(screen.getByRole("button", { name: "Lieferschein erstellen" }));
  await waitFor(() => expect(fetch).toHaveBeenCalled());
  const [path, init] = fetch.mock.calls[0]!;
  expect(path).toBe("/api/auftraege/orders/o1/documents");
  expect(JSON.parse(String(init?.body))).toMatchObject({ kind: "delivery_note", lines: [{ line_id: "l1", quantity: "1.5" }] });
});

it("zeigt eine zu große Menge an der Position", async () => {
  show(<DeliveryCard order={ORDER} canCreate unsaved={false} />, 422, {
    detail: [{ loc: ["body", "lines", 0, "quantity"], msg: "Value error, Offen sind noch 3", type: "value_error" }],
  });
  await userEvent.click(screen.getByRole("button", { name: "Lieferschein erstellen" }));
  expect((await screen.findAllByText(/Offen sind noch 3/)).length).toBeGreaterThan(0);
});

it("wartet mit dem Lieferschein auf das Speichern", () => {
  show(<DeliveryCard order={ORDER} canCreate unsaved />);
  expect(screen.getByRole("button", { name: "Lieferschein erstellen" })).toBeDisabled();
});

it("storniert einen Lieferschein erst nach Rückfrage", async () => {
  const confirm = vi.fn(() => false);
  vi.stubGlobal("confirm", confirm);
  const fetch = show(<DocumentsCard order={ORDER} canWrite editable beforeStore={async () => true} />);
  expect(screen.getByText("2 Stück T-Shirt")).toBeInTheDocument();
  const button = screen.getByRole("button", { name: "Lieferschein AT202600001-1 stornieren" });
  await userEvent.click(button);
  expect(fetch).not.toHaveBeenCalled();
  confirm.mockReturnValue(true);
  await userEvent.click(button);
  await waitFor(() => expect(fetch.mock.calls[0]?.[0]).toBe("/api/auftraege/orders/o1/documents/d1/cancel"));
});

it("fragt nach dem offenen Rest", async () => {
  const choose = vi.fn();
  show(<RestQuestion order={ORDER} busy={false} onChoose={choose} onClose={() => {}} />);
  expect(screen.getByText("3 Stück T-Shirt")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Entfällt" }));
  expect(choose).toHaveBeenCalledWith("dropped");
});
