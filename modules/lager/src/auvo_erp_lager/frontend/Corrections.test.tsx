import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { CorrectionRow } from "./api";
import { Corrections } from "./Corrections";

const ROW: CorrectionRow = {
  id: "m1",
  item_id: "v1",
  parent_id: "a1",
  number: "10001-XL",
  name: "Shirt (XL)",
  unit: "C62",
  quantity: "-2.000",
  movement_date: "2026-12-10",
  reason_kind: "own_use",
  reason: "Messe",
  created_by_name: "Lea Hansen",
  created_at: "2026-12-10T09:00:00Z",
  reverses_id: null,
  reversed: false,
};

function show(permissions: string[] = ["*"]) {
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), "http://localhost");
    let body: unknown = [];
    if (url.pathname === "/api/auth/me") body = { permissions, modules: ["artikel", "lager"], mfa: { state: "ok" } };
    else if (url.pathname === "/api/lager/corrections") body = { total: 1, items: [ROW] };
    else if (init?.method === "POST") body = { movement: { ...ROW, id: "m2" }, stock: "5.000", warnings: [] };
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([{ path: "/lager/umbuchungen", element: <Corrections /> }], {
    initialEntries: ["/lager/umbuchungen?grund=own_use"],
  });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return fetch;
}

afterEach(() => vi.unstubAllGlobals());

describe("Umbuchungen", () => {
  it("zeigt Grund, Notiz, Benutzer und filtert über die Adresse", async () => {
    const fetch = show();
    expect(await screen.findByText("Shirt (XL)")).toBeTruthy();
    expect(screen.getByRole("link", { name: /Shirt \(XL\)/ }).getAttribute("href")).toBe("/artikel/a1");
    expect(screen.getByText("Messe")).toBeTruthy();
    expect(screen.getByText("Lea Hansen")).toBeTruthy();
    expect(fetch.mock.calls.some(([u]) => String(u).includes("reason_kind=own_use"))).toBe(true);
  });

  it("Stornieren nach Rückfrage", async () => {
    const fetch = show();
    // ohne DialogProvider fragt useDialog über window.confirm
    vi.stubGlobal("confirm", vi.fn(() => true));
    await userEvent.click(await screen.findByRole("button", { name: "Umbuchung vom 10.12.2026 stornieren" }));
    await vi.waitFor(() =>
      expect(fetch.mock.calls.some(([u, init]) => String(u).endsWith("/corrections/m1/reverse") && init?.method === "POST")).toBe(true),
    );
  });

  it("nur lesen: kein Erfassen, kein Storno", async () => {
    show(["lager.read"]);
    expect(await screen.findByText("Shirt (XL)")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Umbuchung erfassen/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /stornieren/ })).toBeNull();
  });
});
