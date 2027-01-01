import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it } from "vitest";

import { DialogProvider, useDialog } from "./dialog";

function Probe() {
  const dialog = useDialog();
  const [result, setResult] = useState("–");
  return (
    <>
      <button onClick={async () => setResult(String(await dialog.confirm({ title: "Entwurf löschen?", confirmLabel: "Löschen", danger: true })))}>
        Löschen
      </button>
      <button onClick={async () => setResult(String(await dialog.prompt({ title: "Stornieren", label: "Grund", minLength: 3 })))}>
        Stornieren
      </button>
      <button
        onClick={async () => {
          await dialog.alert({ title: "Nicht gebucht", message: "Datum fehlt" });
          setResult("gelesen");
        }}
      >
        Hinweis
      </button>
      <output>{result}</output>
    </>
  );
}

function show() {
  render(
    <DialogProvider>
      <Probe />
    </DialogProvider>,
  );
  return userEvent.setup();
}

describe("Rückfragen", () => {
  it("gefährliche Aktion: Fokus auf Abbrechen, Escape bricht ab, Bestätigen liefert true", async () => {
    const user = show();
    await user.click(screen.getByRole("button", { name: "Löschen" }));
    const dialog = screen.getByRole("alertdialog", { name: "Entwurf löschen?" });
    expect(dialog).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Abbrechen" })).toHaveFocus();
    await user.keyboard("{Escape}");
    expect(screen.getByRole("status")).toHaveTextContent("false");
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Löschen" })).toHaveFocus(); // Fokus zurück

    await user.click(screen.getByRole("button", { name: "Löschen" }));
    await user.click(screen.getAllByRole("button", { name: "Löschen" }).at(-1)!);
    expect(screen.getByRole("status")).toHaveTextContent("true");
  });

  it("Eingabe mit Mindestlänge", async () => {
    const user = show();
    await user.click(screen.getByRole("button", { name: "Stornieren" }));
    const ok = screen.getByRole("button", { name: "OK" });
    expect(ok).toBeDisabled();
    await user.type(screen.getByRole("textbox", { name: "Grund" }), "  Doppelt erfasst ");
    await user.keyboard("{Enter}");
    expect(screen.getByRole("status")).toHaveTextContent("Doppelt erfasst");
  });

  it("Hinweis mit OK", async () => {
    const user = show();
    await user.click(screen.getByRole("button", { name: "Hinweis" }));
    expect(screen.getByRole("alertdialog", { name: "Nicht gebucht" })).toHaveTextContent("Datum fehlt");
    await user.click(screen.getByRole("button", { name: "OK" }));
    expect(screen.getByRole("status")).toHaveTextContent("gelesen");
  });
});
