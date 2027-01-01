import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { targetSize } from "./photo";
import { ReceiptsPage } from "./ReceiptsPage";
import { amountOf, sumOf } from "./receiptsApi";

vi.mock("./photo", async (original) => ({
  ...(await original<typeof import("./photo")>()),
  preparePhoto: vi.fn(async (f: File) => f),
}));

const OPTIONS = {
  categories: [
    { key: "werkzeug", label: "Werkzeug und Kleingeräte", account: "4985", account_label: "Werkzeuge" },
    { key: "porto", label: "Porto", account: "4910", account_label: "Porto" },
  ],
  suppliers: [{ name: "Post", category: "porto" }],
};
const DRAFT = {
  id: "a",
  supplier: "Baumarkt Muster",
  day: "2026-12-20",
  total_gross: "11.90",
  paid_with: "cash",
  notes: null,
  lines: [{ position: 1, name: "Werkzeug und Kleingeräte", tax_rate: "19.00", account: "4985" }],
  file: null,
  errors: [],
  warnings: [],
};

function show(drafts: unknown[] = [], duplicates: unknown[] = []) {
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(input), "http://localhost").pathname.replace("/api/eingangsrechnungen/receipts", "");
    let body: unknown = [];
    let status = 200;
    if (path === "/options") body = OPTIONS;
    else if (path === "/drafts") body = drafts;
    else if (path === "/duplicates") body = duplicates;
    else if (path === "/book") body = { booked: 1, failed: [], notices: [] };
    else if (path === "" && init?.method === "POST") [status, body] = [201, { supplier: "Post", total_gross: "15.40" }];
    return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  const router = createMemoryRouter([{ path: "/", element: <ReceiptsPage /> }]);
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return fetch;
}

beforeEach(() => {
  URL.createObjectURL = vi.fn(() => "blob:x");
  URL.revokeObjectURL = vi.fn();
});

describe("Beträge und Foto", () => {
  it("nimmt nur Beträge über 0 mit zwei Nachkommastellen", () => {
    expect(amountOf("12,50")).toBe("12.50");
    expect(amountOf("1.234,5")).toBe("1234.5");
    for (const v of ["", "0", "-3", "1,234", "abc"]) expect(amountOf(v)).toBeNull();
    expect(sumOf(["0,10", "0,20", ""])).toBe(0.3);
  });
  it("verkleinert nur große Fotos", () => {
    expect(targetSize(4000, 3000)).toEqual({ width: 2400, height: 1800 });
    expect(targetSize(800, 600)).toEqual({ width: 800, height: 600 });
  });
});

describe("Kleinbeleg erfassen", () => {
  it("nennt fehlende Angaben und speichert nichts", async () => {
    const fetch = show();
    await userEvent.click(await screen.findByRole("button", { name: "Speichern" }));
    for (const t of ["Foto oder Datei fehlt", "Händler fehlt", "Bitte auswählen"]) expect(screen.getByText(t)).toBeInTheDocument();
    expect(fetch.mock.calls.some(([, init]) => init?.method === "POST")).toBe(false);
  });

  it("schlägt die Kategorie vor, speichert und leert das Formular", async () => {
    const fetch = show();
    await screen.findByRole("option", { name: "Porto" });
    await userEvent.upload(screen.getByLabelText("Datei wählen"), new File(["x"], "bon.jpg", { type: "image/jpeg" }));
    await userEvent.type(screen.getByLabelText("Händler"), "post");
    expect(screen.getByLabelText("Wofür")).toHaveValue("porto");
    await userEvent.type(screen.getByLabelText("Betrag brutto"), "10,40");
    await userEvent.click(screen.getByRole("button", { name: "Weiterer Steuersatz" }));
    await userEvent.type(screen.getByLabelText("Betrag brutto (2. Satz)"), "5");
    await userEvent.click(screen.getByRole("radio", { name: "Karte" }));
    await userEvent.click(screen.getByRole("button", { name: "Speichern" }));

    expect(await screen.findByText(/Gespeichert: Post/)).toBeInTheDocument();
    const call = fetch.mock.calls.find(([, init]) => init?.method === "POST");
    const form = call?.[1]?.body as FormData;
    expect(JSON.parse(String(form.get("data")))).toMatchObject({
      supplier: "post",
      category: "porto",
      paid_with: "card",
      amounts: [
        { tax_rate: "19", gross: "10.40" },
        { tax_rate: "7", gross: "5" },
      ],
    });
    expect(form.get("file")).toBeInstanceOf(File);
    expect(screen.getByLabelText("Händler")).toHaveValue("");
    // Zahlart bleibt für den nächsten Beleg
    expect(screen.getByRole("radio", { name: "Karte" })).toBeChecked();
  });

  it("warnt vor einem doppelten Beleg", async () => {
    show([], [{ id: "a", number: "ER2026-00007" }]);
    await userEvent.type(await screen.findByLabelText("Händler"), "Post");
    await userEvent.type(screen.getByLabelText("Betrag brutto"), "3");
    expect(await screen.findByText("ER2026-00007")).toBeInTheDocument();
  });
});

describe("Kleinbelege prüfen", () => {
  it("bucht nur angehakte, fehlerhafte lassen sich nicht anhaken", async () => {
    const fetch = show([DRAFT, { ...DRAFT, id: "b", supplier: "Kiosk", errors: ["Rechnungsdatum fehlt"] }]);
    const box = await screen.findByRole("checkbox", { name: /Baumarkt Muster/ });
    expect(screen.getByRole("checkbox", { name: /Kiosk/ })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Geprüfte buchen" })).toBeDisabled();
    await userEvent.click(box);
    await userEvent.click(screen.getByRole("button", { name: /Geprüfte buchen \(1/ }));
    await waitFor(() => expect(screen.getByText("1 Beleg gebucht.")).toBeInTheDocument());
    const call = fetch.mock.calls.find(([url]) => String(url).endsWith("/book"));
    expect(JSON.parse(String(call?.[1]?.body))).toEqual({ ids: ["a"] });
  });
});
