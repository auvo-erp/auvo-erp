import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Attributes, ServiceAttributes } from "./Attributes";
import { Manufacturers, ServiceCategories } from "./Categories";

function show(element: ReactNode) {
  const posted: unknown[] = [];
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(input), "http://localhost").pathname;
    let body: unknown = [];
    if (path === "/api/auth/me") body = { permissions: ["*"], modules: ["artikel"], mfa: { state: "ok" } };
    if (init?.method === "POST") {
      posted.push(JSON.parse(String(init.body)));
      body = { id: "c1", kind: "service", name: "Folierung", archived_at: null, position: 0, values: [] };
    }
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([{ path: "/", element }], { initialEntries: ["/"] });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  const urls = () => fetch.mock.calls.map(([u]) => String(u));
  return { posted, urls };
}

afterEach(() => vi.unstubAllGlobals());

describe("Gruppen und Merkmale je Art", () => {
  it("Dienstleistungsgruppen laden und anlegen mit Art „service“", async () => {
    const { posted, urls } = show(<ServiceCategories />);
    expect(await screen.findByRole("heading", { name: "Dienstleistungsgruppen" })).toBeInTheDocument();
    await vi.waitFor(() => expect(urls().some((u) => u.includes("/api/artikel/categories?kind=service"))).toBe(true));
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Neue Dienstleistungsgruppe"), "Folierung");
    await user.click(screen.getByRole("button", { name: "Anlegen" }));
    await vi.waitFor(() => expect(posted).toEqual([{ name: "Folierung", kind: "service" }]));
  });

  it("Merkmale getrennt für Artikel und Dienstleistungen", async () => {
    const { urls } = show(<ServiceAttributes />);
    expect(await screen.findByRole("heading", { name: "Merkmale für Dienstleistungen" })).toBeInTheDocument();
    await vi.waitFor(() => expect(urls().some((u) => u.includes("/api/artikel/attributes?kind=service"))).toBe(true));
  });

  it("Merkmale für Artikel", async () => {
    const { urls } = show(<Attributes />);
    expect(await screen.findByRole("heading", { name: "Merkmale für Artikel" })).toBeInTheDocument();
    await vi.waitFor(() => expect(urls().some((u) => u.includes("/api/artikel/attributes?kind=product"))).toBe(true));
  });

  it("Hersteller laden und anlegen, ohne Art", async () => {
    const { posted, urls } = show(<Manufacturers />);
    expect(await screen.findByRole("heading", { name: "Hersteller" })).toBeInTheDocument();
    await vi.waitFor(() => expect(urls().some((u) => u.endsWith("/api/artikel/manufacturers"))).toBe(true));
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Neuer Hersteller"), "Fruit of the Loom");
    await user.click(screen.getByRole("button", { name: "Anlegen" }));
    await vi.waitFor(() => expect(posted).toEqual([{ name: "Fruit of the Loom" }]));
  });
});
