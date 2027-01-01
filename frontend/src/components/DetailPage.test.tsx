import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { Link } from "react-router";
import { describe, expect, it } from "vitest";

import { renderPage } from "../test/api";
import { DetailHeader, DetailTabs, FigureItem, useUnsavedChanges } from "./DetailPage";

function Page() {
  const [name, setName] = useState("T-Shirt");
  const dirty = name !== "T-Shirt";
  useUnsavedChanges(dirty);
  return (
    <>
      <DetailHeader
        back={{ to: "/artikel", label: "Artikel" }}
        number="10023"
        title={name}
        figures={[{ label: "VK", value: "12,00 €" }]}
        extraFigures={<FigureItem label="Bestand" value="−2" tone="warn" />}
        dirty={dirty}
        onSave={() => setName("T-Shirt")}
      />
      <DetailTabs
        label="Bereiche des Artikels"
        aside={<p>Kurzinfo</p>}
        tabs={[
          {
            key: "overview",
            label: "Übersicht",
            render: () => <input aria-label="Name" value={name} onChange={(e) => setName(e.target.value)} />,
          },
          { key: "variants", label: "Varianten", count: 6, render: () => <p>Variantenliste</p> },
          { key: "hidden", label: "Versteckt", hidden: true, render: () => <p>nie</p> },
        ]}
      />
      <Link to="/woanders">Weg</Link>
    </>
  );
}

describe("Detailseite", () => {
  it("Kopf mit Nummer, Kennzahl und Speichern erst bei Änderungen", async () => {
    const user = userEvent.setup();
    renderPage(<Page />, { path: "/artikel/:id", url: "/artikel/1" });
    expect(screen.getByRole("heading", { name: "10023 T-Shirt" })).toBeInTheDocument();
    expect(screen.getByText("−2")).toHaveClass("text-warn-text");
    expect(screen.getByRole("button", { name: "Speichern" })).toBeDisabled();
    await user.type(screen.getByRole("textbox", { name: "Name" }), " XL");
    expect(screen.getByText("Ungespeichert")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Speichern" })).toBeEnabled();
  });

  it("Tabs mit Pfeiltasten, Anzahl und Adresse; ausgeblendete fehlen", async () => {
    const user = userEvent.setup();
    const { router } = renderPage(<Page />, { path: "/artikel/:id", url: "/artikel/1" });
    expect(screen.queryByRole("tab", { name: /Versteckt/ })).not.toBeInTheDocument();
    screen.getByRole("tab", { name: "Übersicht" }).focus();
    await user.keyboard("{ArrowRight}");
    expect(screen.getByRole("tab", { name: "Varianten 6" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText("Variantenliste")).toBeInTheDocument();
    expect(router.state.location.search).toBe("?tab=variants");
    expect(screen.getByText("Kurzinfo")).toBeInTheDocument();
  });

  it("warnt beim Verlassen mit ungespeicherten Änderungen, nicht beim Tabwechsel", async () => {
    const user = userEvent.setup();
    const { router } = renderPage(<Page />, { path: "/artikel/:id", url: "/artikel/1" });
    await user.type(screen.getByRole("textbox", { name: "Name" }), " XL");
    await user.click(screen.getByRole("tab", { name: "Varianten 6" }));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    await user.click(screen.getByRole("link", { name: "Weg" }));
    expect(await screen.findByRole("alertdialog", { name: "Ungespeicherte Änderungen verwerfen?" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Weiter bearbeiten" }));
    expect(router.state.location.pathname).toBe("/artikel/1");
    await user.click(screen.getByRole("link", { name: "Weg" }));
    await user.click(await screen.findByRole("button", { name: "Verwerfen" }));
    expect(await screen.findByText("Andere Seite")).toBeInTheDocument();
  });
});
