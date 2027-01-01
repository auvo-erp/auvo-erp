import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { type ImportKind, type ImportPreview, type ImportReport, reportCsv } from "../../api/imports";
import { mockApi, renderPage } from "../../test/api";
import { ImportPage } from "./ImportPage";

const KIND: ImportKind = {
  key: "core.parties",
  label: "Kunden und Lieferanten",
  description: "Mit Anschriften",
  max_rows: 5000,
  max_bytes: 1000,
  options: [
    {
      key: "role",
      label: "Einträge in der Datei sind",
      hint: "",
      default: "customer",
      choices: [
        { value: "customer", label: "Kunden" },
        { value: "supplier", label: "Lieferanten" },
      ],
    },
  ],
};
const PREVIEW: ImportPreview = {
  rows: 2,
  notes: [],
  columns: [
    { key: "company_name", label: "Firma", group: "Allgemein", hint: "", repeat: false },
    { key: "email", label: "E-Mail", group: "Kontakt", hint: "", repeat: false },
    { key: "attribute", label: "Merkmal", group: "Varianten", hint: "", repeat: true },
  ],
  file_columns: [
    { index: 0, header: "Firma", samples: ["A GmbH"], target: "company_name" },
    { index: 1, header: "Post", samples: ["a@example.com"], target: null },
  ],
  options: { role: "customer" },
};
const COUNTS = { created: 1, changed: 0, unchanged: 0, skipped: 1, rejected: 0 };
const REPORT: ImportReport = {
  applied: false,
  counts: COUNTS,
  notes: ["Kundennummern: Neue Nummern beginnen bei 10002"],
  entries: [
    { line: 2, lines: 1, ref: "10001", name: "A GmbH", status: "created", messages: [], changes: [], release: false },
    {
      line: 3,
      lines: 1,
      ref: "",
      name: "B GmbH",
      status: "skipped",
      messages: ["Mögliche Dublette: gleiche E-Mail wie B GmbH (1)"],
      changes: [],
      release: true,
    },
  ],
};

function setup(kinds = [KIND]) {
  const runs: Record<string, unknown>[] = [];
  mockApi({
    "GET /api/imports": () => [200, kinds],
    "POST /api/imports/core.parties/preview": () => [200, PREVIEW],
    "POST /api/imports/core.parties/run": (body) => {
      const data = JSON.parse(String((body as FormData).get("data")));
      expect((body as FormData).get("file")).toBeInstanceOf(File);
      runs.push(data);
      return [200, { ...REPORT, applied: data.apply }];
    },
  });
  renderPage(<ImportPage />);
  return runs;
}

async function pick(user: ReturnType<typeof userEvent.setup>, content = "Firma;Post\nA GmbH;a@example.com") {
  await user.upload(await screen.findByLabelText(/CSV- oder Excel-Datei/), new File([content], "k.csv", { type: "text/csv" }));
}

describe("Import", () => {
  it("führt über Zuordnung und Probelauf zur Übernahme", async () => {
    const runs = setup();
    const user = userEvent.setup();
    await pick(user);

    expect(await screen.findByLabelText("Firma")).toHaveValue("company_name");
    expect(screen.queryByRole("button", { name: "Übernehmen" })).not.toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Post"), "E-Mail");
    // jede Angabe nur einmal
    expect(within(screen.getByLabelText("Firma")).getByRole("option", { name: "E-Mail" })).toBeDisabled();
    await user.selectOptions(screen.getByLabelText("Einträge in der Datei sind"), "Lieferanten");
    await user.click(screen.getByRole("button", { name: "Probelauf" }));
    await screen.findByText("Probelauf, noch nichts geändert");
    expect(runs[0]).toEqual({
      mapping: { "0": "company_name", "1": "email" },
      options: { role: "supplier" },
      update: false,
      release: [],
      apply: false,
    });

    await user.click(screen.getByRole("checkbox", { name: "Trotzdem neu anlegen" }));
    await user.click(screen.getByRole("button", { name: "1 freigeben und neu prüfen" }));
    await waitFor(() => expect(runs).toHaveLength(2));
    expect(runs[1]).toMatchObject({ release: [3], apply: false });

    await user.click(await screen.findByRole("button", { name: "Übernehmen" }));
    const dialog = await screen.findByRole("alertdialog").catch(() => screen.getByRole("dialog"));
    expect(dialog).toHaveTextContent("1 neu anlegen");
    await user.click(within(dialog).getByRole("button", { name: "Übernehmen" }));
    await screen.findByText("Übernommen");
    expect(runs[2]).toMatchObject({ release: [3], apply: true });
    expect(screen.queryByRole("button", { name: "Probelauf" })).not.toBeInTheDocument();
  });

  it("verwirft den Probelauf nach einer Änderung", async () => {
    setup();
    const user = userEvent.setup();
    await pick(user);
    await user.click(await screen.findByRole("button", { name: "Probelauf" }));
    await screen.findByRole("button", { name: "Übernehmen" });
    await user.selectOptions(screen.getByLabelText("Nummer gibt es schon"), "aktualisieren");
    expect(screen.queryByRole("button", { name: "Übernehmen" })).not.toBeInTheDocument();
  });

  it("lässt Merkmale für mehrere Spalten zu", async () => {
    setup();
    const user = userEvent.setup();
    await pick(user);
    await user.selectOptions(await screen.findByLabelText("Post"), "Merkmal");
    expect(within(screen.getByLabelText("Firma")).getByRole("option", { name: "Merkmal" })).toBeEnabled();
  });

  it("lehnt zu große Dateien ohne Hochladen ab", async () => {
    setup();
    const user = userEvent.setup();
    await pick(user, "x".repeat(1001));
    expect(await screen.findByRole("alert")).toHaveTextContent("zu groß");
  });

  it("nennt fehlende Rechte", async () => {
    setup([]);
    expect(await screen.findByText(/fehlt dir das Schreibrecht/)).toBeInTheDocument();
  });

  it("schreibt den Bericht als CSV ohne Formeln", () => {
    const entry = { ...REPORT.entries[1], name: '=1+1;"x"', changes: ["Ort"] };
    expect(reportCsv({ ...REPORT, entries: [entry] })).toBe(
      "\ufeffZeile;Nummer;Name;Ergebnis;Hinweise\r\n" +
        `3;;"'=1+1;""x""";übersprungen;Geändert: Ort · Mögliche Dublette: gleiche E-Mail wie B GmbH (1)\r\n`,
    );
  });
});
