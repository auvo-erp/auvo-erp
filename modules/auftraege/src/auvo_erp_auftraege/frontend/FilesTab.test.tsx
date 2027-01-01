import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, expect, it, vi } from "vitest";

import { fileSize, type MailFiles, type Order, type OrderFile } from "./api";
import { FilesTab } from "./FilesTab";
import { InboxFilesCard } from "./InboxFilesCard";

const FILE: OrderFile = { id: "f1", kind: "print", filename: "motiv.pdf", content_type: "application/pdf", size: 2048, note: null, created_at: "2026-12-28T10:00:00Z" };
const ORDER = { id: "o1", number: "AB1", folder: null } as unknown as Order;

type Handler = (path: string, init?: RequestInit) => [number, unknown];

function show(element: ReactNode, handler: Handler) {
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const [status, body] = String(input).endsWith("/approvals") ? [200, { portal: false, items: [] }] : handler(String(input), init);
    return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  const router = createMemoryRouter([{ path: "/", element }]);
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return fetch;
}

afterEach(() => vi.unstubAllGlobals());

it("lädt mehrere Dateien hoch; eine abgelehnte hält die übrigen nicht auf", async () => {
  const sent: [string, string][] = [];
  show(<FilesTab order={ORDER} canWrite />, (_path, init) => {
    if (init?.method !== "POST") return [200, []];
    const form = init.body as FormData;
    const name = (form.get("file") as File).name;
    sent.push([name, String(form.get("kind"))]);
    return name === "doppelt.pdf" ? [409, { detail: "Diese Datei hängt schon am Auftrag (motiv.pdf)" }] : [201, FILE];
  });
  const big = new File(["x"], "gross.tif");
  Object.defineProperty(big, "size", { value: 40 * 1024 * 1024 });
  await userEvent.selectOptions(screen.getByLabelText("Art der neuen Dateien"), "Freigabe");
  fireEvent.drop(screen.getByRole("group", { name: "Dateien hinzufügen" }), {
    dataTransfer: { files: [new File(["a"], "doppelt.pdf"), big, new File(["b"], "neu.pdf")] },
  });
  const alert = await screen.findByRole("alert");
  expect(alert).toHaveTextContent("doppelt.pdf: Diese Datei hängt schon am Auftrag (motiv.pdf)");
  expect(alert).toHaveTextContent("gross.tif: 40 MB, erlaubt sind 25 MB");
  // die zu große geht gar nicht erst auf die Leitung
  expect(sent).toEqual([["doppelt.pdf", "approval"], ["neu.pdf", "approval"]]);
});

it("speichert ein Kamerabild als Foto", async () => {
  const kinds: string[] = [];
  show(<FilesTab order={ORDER} canWrite />, (_path, init) => {
    if (init?.method !== "POST") return [200, []];
    kinds.push(String((init.body as FormData).get("kind")));
    return [201, FILE];
  });
  await userEvent.upload(screen.getByLabelText("Foto aufnehmen"), new File(["a"], "bild.jpg", { type: "image/jpeg" }));
  await waitFor(() => expect(kinds).toEqual(["photo"]));
});

it("ändert Art und Bemerkung und merkt sich den Ordner", async () => {
  const fetch = show(<FilesTab order={ORDER} canWrite />, (_path, init) => [200, init?.method === "PATCH" ? FILE : [FILE]]);
  await userEvent.selectOptions(await screen.findByLabelText("Art von motiv.pdf"), "Freigabe");
  const note = screen.getByLabelText("Bemerkung zu motiv.pdf");
  await userEvent.type(note, "Stand 2{Enter}");
  await userEvent.type(screen.getByLabelText("Ordner"), "\\\\nas\\druck");
  await userEvent.click(screen.getByRole("button", { name: "Ordner speichern" }));
  const bodies = () => fetch.mock.calls.filter(([, i]) => i?.method === "PATCH").map(([p, i]) => [String(p), JSON.parse(String(i?.body))]);
  await waitFor(() =>
    expect(bodies()).toEqual([
      ["/api/auftraege/files/f1", { kind: "approval" }],
      ["/api/auftraege/files/f1", { note: "Stand 2" }],
      ["/api/auftraege/orders/o1", { folder: "\\\\nas\\druck" }],
    ]),
  );
});

it("zeigt ohne Schreibrecht nur an", async () => {
  show(<FilesTab order={ORDER} canWrite={false} />, () => [200, [{ ...FILE, note: "Stand 2" }]]);
  expect(await screen.findByText("Stand 2")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "motiv.pdf herunterladen" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "motiv.pdf löschen" })).not.toBeInTheDocument();
  expect(screen.queryByLabelText("Ordner")).not.toBeInTheDocument();
  expect(screen.queryByRole("group", { name: "Dateien hinzufügen" })).not.toBeInTheDocument();
});

it("hängt einen Mailanhang an den gewählten Auftrag", async () => {
  const orders = ["o1", "o2"].map((id) => ({ id, number: id.toUpperCase(), subject: null, order_date: "2026-12-01" }));
  let state: MailFiles = { files: [{ attachment_id: "a1", filename: "motiv.pdf", size: 2048, order_ids: ["o1"] }], orders };
  const fetch = show(<InboxFilesCard id="m1" />, (_path, init) => {
    if (init?.method === "POST") state = { ...state, files: [{ ...state.files[0]!, order_ids: ["o1", "o2"] }] };
    return [200, state];
  });
  expect(await screen.findByRole("link", { name: "Hängt am Auftrag" })).toHaveAttribute("href", "/auftraege/o1?tab=files");
  await userEvent.selectOptions(screen.getByLabelText("Auftrag"), "o2");
  await userEvent.click(screen.getByRole("button", { name: "motiv.pdf an den Auftrag hängen" }));
  expect(await screen.findByRole("link", { name: "Hängt am Auftrag" })).toHaveAttribute("href", "/auftraege/o2?tab=files");
  const post = fetch.mock.calls.find(([, i]) => i?.method === "POST");
  expect(JSON.parse(String(post?.[1]?.body))).toEqual({ attachment_id: "a1", order_id: "o2", kind: "print" });
});

it("schreibt Größen lesbar", () => {
  expect([fileSize(12), fileSize(2048), fileSize(3.4 * 1024 * 1024)]).toEqual(["12 B", "2 KB", "3,4 MB"]);
});
