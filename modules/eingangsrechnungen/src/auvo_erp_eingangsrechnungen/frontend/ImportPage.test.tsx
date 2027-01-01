import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Import, ImportList } from "./importApi";
import { ImportPage } from "./ImportPage";

const DUP: Import = {
  id: "11111111-1111-1111-1111-111111111111",
  source: "mail",
  mail_from: "rechnung@papierwerk.example.com",
  mail_subject: "Ihre Rechnung",
  mail_path: null,
  received_at: "2026-11-03T09:00:00Z",
  filename: "re.xml",
  size: 1000,
  has_file: true,
  attachments: ["re.pdf"],
  format: "xrechnung_cii",
  format_label: "E-Rechnung (CII)",
  status: "duplicate",
  duplicate_reason: "number",
  message: "Rechnung RE-1 über 69,00 € gibt es schon: ein Entwurf",
  supplier_name: "Papierwerk Muster GmbH",
  invoice_number: "RE-1",
  total_gross: "69.00",
  invoice_id: "22222222-2222-2222-2222-222222222222",
  invoice_state: "booked",
  invoice_doc_number: "ER-2026-0001",
  created_at: "2026-11-03T09:01:00Z",
  can_accept: true,
};
const LIST: ImportList = { items: [DUP], total: 1, counts: { duplicate: 1 } };

function show(permissions: string[]) {
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(input), "http://localhost").pathname;
    let body: unknown = [];
    if (path === "/api/auth/me") body = { permissions, modules: ["eingangsrechnungen"], mfa: { state: "ok" } };
    else if (path === "/api/eingangsrechnungen/import/imports") body = LIST;
    else if (path === "/api/eingangsrechnungen/import/mailbox")
      body = { enabled: true, host: "imap.example.com", last_success_at: "2026-11-03T09:05:00Z", result: 1, error: null };
    else if (init?.method === "POST") body = { ...DUP, status: "imported", can_accept: false };
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([{ path: "/", element: <ImportPage /> }]);
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return fetch;
}

afterEach(() => vi.unstubAllGlobals());

describe("Rechnungsimport-Seite", () => {
  it("zeigt Dubletten und übernimmt sie auf Wunsch", async () => {
    const fetch = show(["eingangsrechnungen.import.*", "eingangsrechnungen.write"]);
    const user = userEvent.setup();
    expect(await screen.findByText("Papierwerk Muster GmbH")).toBeInTheDocument();
    expect(screen.getByText("+ re.pdf")).toBeInTheDocument();
    expect(screen.getByText("imap.example.com")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Zum Beleg ER-2026-0001" })).toHaveAttribute(
      "href",
      "/eingangsrechnungen/22222222-2222-2222-2222-222222222222",
    );
    // Standard „Zu prüfen“: ohne Gebuchte
    expect(fetch.mock.calls.some(([url]) => String(url).includes("/imports?") && String(url).includes("status=open"))).toBe(true);
    await user.click(screen.getByRole("button", { name: "Trotzdem übernehmen" }));
    expect(fetch.mock.calls.some(([url, init]) => String(url).endsWith(`/imports/${DUP.id}/accept`) && init?.method === "POST")).toBe(
      true,
    );
  });

  it("ohne Recht für Eingangsrechnungen kein Hochladen und Übernehmen", async () => {
    show(["eingangsrechnungen.import.read"]);
    expect(await screen.findByText("Papierwerk Muster GmbH")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Trotzdem übernehmen" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Dateien auswählen/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Entfernen" })).not.toBeInTheDocument();
  });
});
