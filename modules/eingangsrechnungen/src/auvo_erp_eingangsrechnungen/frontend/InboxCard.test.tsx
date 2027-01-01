import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, expect, it, vi } from "vitest";

import { InboxCard } from "./InboxCard";
import { canTakeOver, type Import, type InboxFile } from "./importApi";

const json = (body: unknown) =>
  new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
const FILE: InboxFile = { attachment_id: "a1", filename: "rechnung.xml", also: ["ansicht.pdf"], entry: null, invoice_id: null, invoice_number: null };
const ENTRY = {
  id: "i1",
  filename: "rechnung.xml",
  status: "imported",
  supplier_name: "Papierwerk",
  invoice_number: "4711",
  total_gross: "69.00",
  invoice_id: "e1",
  invoice_state: "draft",
  message: null,
  has_file: false,
} as unknown as Import;

afterEach(() => vi.unstubAllGlobals());

it("übernimmt einen Anhang und zeigt, was daraus wurde", async () => {
  const other = { ...FILE, attachment_id: "a2", filename: "agb.pdf", also: [], entry: { ...ENTRY, filename: "agb.pdf", status: "unrecognized", supplier_name: null, invoice_number: null, total_gross: null, invoice_id: null, invoice_state: null, has_file: true, message: "Keine Rechnung erkannt" } };
  let taken = false;
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    if (String(input).includes("/auth/me")) return json({ permissions: ["*"], modules: [] });
    if (init?.method === "POST") taken = true;
    return json([taken ? { ...FILE, entry: ENTRY } : FILE, other]);
  });
  vi.stubGlobal("fetch", fetch);
  const router = createMemoryRouter([{ path: "/", element: <InboxCard id="m1" /> }]);
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  await userEvent.click(await screen.findByRole("button", { name: "rechnung.xml als Eingangsrechnung übernehmen" }));
  expect(await screen.findByRole("link", { name: "Zum Entwurf" })).toHaveAttribute("href", "/eingangsrechnungen/e1");
  expect(screen.getByText(/Papierwerk · Nr. 4711 · 69,00/)).toBeInTheDocument();
  expect(screen.queryByRole("button")).not.toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Im Rechnungsimport klären" })).toHaveAttribute("href", "/eingangsrechnungen/import?q=agb.pdf");
  const post = fetch.mock.calls.find(([, init]) => init?.method === "POST");
  expect(JSON.parse(String(post?.[1]?.body))).toEqual({ attachment_id: "a1" });
});

it("lässt nach gelöschtem Entwurf oder Storno neu übernehmen", () => {
  expect(canTakeOver(FILE)).toBe(true);
  expect(canTakeOver({ ...FILE, invoice_id: "e1" })).toBe(false);
  expect(canTakeOver({ ...FILE, entry: ENTRY })).toBe(false);
  expect(canTakeOver({ ...FILE, entry: { ...ENTRY, invoice_state: "deleted" } })).toBe(true);
  expect(canTakeOver({ ...FILE, entry: { ...ENTRY, invoice_state: "cancelled" } })).toBe(true);
});
