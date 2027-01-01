import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { LineDraft } from "./api";
import { ItemPicker } from "./ItemPicker";

const LINE: LineDraft = { name: "Shirt weiß M", quantity: "10", unit_price: "4", tax_rate: "19", supplier_item_number: "TS-1" };

function show(line: LineDraft) {
  const onChange = vi.fn();
  vi.stubGlobal(
    "fetch",
    vi.fn(async () =>
      new Response(JSON.stringify([{ id: "i1", number: "10001", name: "T-Shirt Basic", unit: "C62" }]), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    ),
  );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([{ path: "/", element: <ItemPicker line={line} index={0} onChange={onChange} /> }]);
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return onChange;
}

afterEach(() => vi.unstubAllGlobals());

describe("Artikel einer Position", () => {
  it("sucht und ordnet zu", async () => {
    const onChange = show(LINE);
    await userEvent.type(screen.getByLabelText("Position 1: Artikel suchen"), "Shirt");
    await userEvent.click(await screen.findByRole("button", { name: /T-Shirt Basic/ }));
    expect(onChange).toHaveBeenCalledWith({ item_id: "i1", no_item: false, item_source: "manual", item_label: "10001 T-Shirt Basic" });
  });

  it("kein Artikel", async () => {
    const onChange = show(LINE);
    await userEvent.click(screen.getByRole("button", { name: "Kein Artikel" }));
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ item_id: null, no_item: true }));
  });

  it("zeigt automatische Zuordnung mit Herkunft und löst sie", async () => {
    const onChange = show({ ...LINE, item_id: "i1", item_source: "number", item_label: "10001 T-Shirt Basic" });
    expect(screen.getByRole("link", { name: "10001 T-Shirt Basic" })).toBeTruthy();
    expect(screen.getByText("(über Artikelnummer)")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Position 1: Artikelzuordnung lösen" }));
    expect(onChange).toHaveBeenCalledWith({ item_id: null, no_item: false, item_source: null, item_label: null });
  });
});
