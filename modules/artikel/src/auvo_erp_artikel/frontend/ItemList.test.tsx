import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ItemList, ServiceList } from "./ItemList";

function show(element: ReactNode, url: string) {
  const fetch = vi.fn(async (input: RequestInfo | URL) => {
    const path = new URL(String(input), "http://localhost").pathname;
    let body: unknown = [];
    if (path === "/api/auth/me") body = { permissions: ["*"], modules: ["artikel"], mfa: { state: "ok" } };
    else if (path === "/api/artikel/items") body = { items: [], total: 0, limit: 50, offset: 0 };
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([{ path: url, element }], { initialEntries: [url] });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  const itemCalls = () => fetch.mock.calls.map(([u]) => String(u)).filter((u) => u.startsWith("/api/artikel/items"));
  return { itemCalls };
}

afterEach(() => vi.unstubAllGlobals());

describe("Artikel und Dienstleistungen", () => {
  it("Artikel zeigt nur Produkte, mit Tabs", async () => {
    const { itemCalls } = show(<ItemList />, "/artikel");
    expect(await screen.findByRole("heading", { name: "Artikel" })).toBeInTheDocument();
    await vi.waitFor(() => expect(itemCalls().some((u) => u.includes("kind=product"))).toBe(true));
    expect(screen.queryByRole("group", { name: "Art" })).not.toBeInTheDocument();
  });

  it("Dienstleistungen zeigt nur Leistungen, Neu legt eine Leistung an", async () => {
    const { itemCalls } = show(<ServiceList />, "/artikel/leistungen");
    expect(await screen.findByRole("heading", { name: "Dienstleistungen" })).toBeInTheDocument();
    await vi.waitFor(() => expect(itemCalls().some((u) => u.includes("kind=service"))).toBe(true));
    expect(await screen.findByRole("button", { name: "Neue Leistung" })).toBeInTheDocument();
    expect(await screen.findByText("Noch keine Leistungen. Lege die erste an.")).toBeInTheDocument();
  });
});
