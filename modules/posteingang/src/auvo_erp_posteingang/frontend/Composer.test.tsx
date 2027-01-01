import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { EMPTY } from "./compose";
import { Composer } from "./Composer";

const DOC = { kind: "rechnungen.invoice", id: "r1", label: "Rechnung", number: "RE-1", subtitle: null, day: "2026-12-01", path: null, filename: "RE-1.pdf", size: 2048 };
const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

afterEach(() => vi.unstubAllGlobals());

describe("Composer", () => {
  it("hängt Beleg und Datei an, zeigt Fehler am Feld und meldet den Versand", async () => {
    const sent: FormData[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url.includes("/auth/me")) return json(200, { permissions: ["*"], modules: [] });
        if (url.includes("/documents")) return json(200, [DOC, { ...DOC, id: "o1", label: "Auftrag", filename: null }]);
        if (url.includes("/mail-options")) return json(200, { templates: [{ id: "t1", name: "Dank" }] });
        if (url.includes("/mails/render")) return json(200, { subject: "Danke", body: "Vielen Dank" });
        sent.push(init?.body as FormData);
        return sent.length === 1
          ? json(422, { detail: [{ loc: ["body", "to", 0], msg: "Value error, Keine gültige E-Mail-Adresse: quatsch" }] })
          : json(200, { id: "neu" });
      }),
    );
    const done = vi.fn();
    const preset = { ...EMPTY, to: "quatsch", body: "\n\n-- \nGruß", tail: "\n\n-- \nGruß", partyId: "p1" };
    const router = createMemoryRouter([{ path: "/", element: <Composer preset={preset} onDone={done} onCancel={() => {}} /> }]);
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <RouterProvider router={router} />
      </QueryClientProvider>,
    );
    const user = userEvent.setup();

    // nur Belege mit PDF stehen zur Wahl
    const picker = await screen.findByLabelText("Beleg anhängen");
    expect(picker).toHaveTextContent("RE-1");
    expect(picker).not.toHaveTextContent("Auftrag");
    await user.selectOptions(picker, "r1");
    await user.upload(screen.getByLabelText("Dateien auswählen"), new File(["x"], "motiv.png", { type: "image/png" }));
    expect(screen.getByRole("list", { name: "Anhänge" })).toHaveTextContent("motiv.png");
    await user.selectOptions(await screen.findByLabelText("Textvorlage"), "t1");
    await waitFor(() => expect(screen.getByLabelText("Text")).toHaveValue("Vielen Dank\n\n-- \nGruß"));

    await user.click(screen.getByRole("button", { name: "Senden" }));
    expect(await screen.findByText("Keine gültige E-Mail-Adresse: quatsch")).toBeInTheDocument();
    expect(done).not.toHaveBeenCalled();
    await user.clear(screen.getByLabelText("An"));
    await user.type(screen.getByLabelText("An"), "Kunde <kunde@example.com>");
    await user.click(screen.getByRole("button", { name: "Senden" }));
    await waitFor(() => expect(done).toHaveBeenCalledWith("send", "neu"));
    const data = JSON.parse(String(sent[1].get("data")));
    expect(data).toMatchObject({ action: "send", to: ["kunde@example.com"], subject: "Danke", documents: [{ kind: "rechnungen.invoice", id: "r1" }] });
    expect((sent[1].get("files") as File).name).toBe("motiv.png");
  });
});
