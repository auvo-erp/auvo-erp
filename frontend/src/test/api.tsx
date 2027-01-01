// Hilfen für Komponententests: nachgebildete API (fetch) und Rahmen mit Router und Query-Client.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactNode } from "react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { vi } from "vitest";

import { DialogProvider } from "../components/dialog";

type Handler = (body: unknown, init: RequestInit) => [number, unknown?];
export type Routes = Record<string, Handler>;

export function json(status: number, body?: unknown): Response {
  return status === 204
    ? new Response(null, { status })
    : new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

/** Ersetzt fetch. Schlüssel "METHODE /pfad" (ohne Query); unbekannte GETs liefern [], alles andere 404. */
export function mockApi(routes: Routes = {}) {
  const fn = vi.fn<typeof fetch>(async (input, init = {}) => {
    const url = new URL(String(input), "http://localhost");
    const method = init.method ?? "GET";
    const handler = routes[`${method} ${url.pathname}`];
    if (!handler) return method === "GET" ? json(200, []) : json(404, { detail: "Nicht gefunden" });
    const body = typeof init.body === "string" ? JSON.parse(init.body) : init.body;
    const [status, data] = handler(body, init);
    return json(status, data);
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}

/** Rendert eine Seite unter `path` mit Router und frischem Query-Client. */
export function renderPage(element: ReactNode, { path = "/", url = path }: { path?: string; url?: string } = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  const router = createMemoryRouter(
    [
      { path, element },
      { path: "*", element: <p>Andere Seite</p> },
    ],
    { initialEntries: [url] },
  );
  render(
    <QueryClientProvider client={client}>
      <DialogProvider>
        <RouterProvider router={router} />
      </DialogProvider>
    </QueryClientProvider>,
  );
  return { router, client };
}
