import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { DocumentKind, DocumentTemplate } from "../../api/documents";
import { mockApi, renderPage } from "../../test/api";
import { DocumentTemplates } from "./DocumentTemplates";

const LETTER: DocumentKind = {
  key: "letter",
  label: "Brief an Kunden",
  variables: [{ name: "object_subject", description: "Betreff" }],
  rows: {},
  images: [{ name: "logo", description: "Firmenlogo" }],
  has_builtin_template: true,
};

const TEMPLATE: DocumentTemplate = {
  id: "t1",
  kind: "letter",
  name: "Mein Brief",
  notes: null,
  is_default: false,
  archived: false,
  filename: "brief.odt",
  size: 1000,
  created_at: "2026-12-05T10:00:00Z",
  check: { placeholders: ["kunde"], unknown: ["kunde"], blocks: {}, unknown_blocks: [], images: [] },
};

describe("DocumentTemplates", () => {
  it("zeigt unbekannte Platzhalter und setzt eine Vorlage als Standard", async () => {
    let current = TEMPLATE;
    const patched: unknown[] = [];
    mockApi({
      "GET /api/document-kinds": () => [200, [LETTER]],
      "GET /api/document-templates": () => [200, [current]],
      "PATCH /api/document-templates/t1": (body) => {
        patched.push(body);
        current = { ...current, is_default: true };
        return [200, current];
      },
    });
    renderPage(<DocumentTemplates />);
    const user = userEvent.setup();

    const item = (await screen.findByText("Mein Brief")).closest("li")!;
    expect(within(item).getByText("Unbekannt (bleibt leer): {kunde}")).toBeInTheDocument();
    expect(screen.getByText(/verwendet die mitgelieferte Vorlage/)).toBeInTheDocument();
    await user.click(within(item).getByRole("button", { name: "Als Standard" }));

    expect(await within(item).findByText("Standard")).toBeInTheDocument();
    expect(patched).toEqual([{ is_default: true }]);
    expect(within(item).getByRole("link", { name: "Mein Brief herunterladen" })).toHaveAttribute(
      "href",
      "/api/document-templates/t1/file",
    );
  });

  it("lädt eine Vorlage mit Namen aus dem Dateinamen hoch", async () => {
    const uploads: FormData[] = [];
    mockApi({
      "GET /api/document-kinds": () => [200, [LETTER]],
      "POST /api/document-templates": (body) => {
        uploads.push(body as FormData);
        return [201, { ...TEMPLATE, id: "t2", name: "Rechnung 2027", is_default: true }];
      },
    });
    renderPage(<DocumentTemplates />);
    const user = userEvent.setup();

    const file = new File(["odt"], "Rechnung 2027.odt", { type: "application/vnd.oasis.opendocument.text" });
    await user.upload(await screen.findByLabelText("Neue Vorlage (.odt)"), file);
    expect(screen.getByLabelText("Als Standard")).toBeChecked(); // erste Vorlage der Art
    await user.click(screen.getByRole("button", { name: "Hochladen" }));

    expect(await screen.findByText("Unbekannt (bleibt leer): {kunde}")).toBeInTheDocument();
    expect(JSON.parse(uploads[0].get("data") as string)).toEqual({
      kind: "letter",
      name: "Rechnung 2027",
      is_default: true,
    });
    expect((uploads[0].get("file") as File).name).toBe("Rechnung 2027.odt");
  });
});
