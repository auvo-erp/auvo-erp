import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";

import { formatMoney, type LineItemHit, previewTotals } from "./calc";
import { type LineRow, LinesEditor, LineTotals } from "./LinesEditor";

const SHIRT: LineItemHit = {
  id: "i1",
  number: "10001",
  name: "T-Shirt",
  description: "Baumwolle",
  unit: "C62",
  unit_label: "Stück",
  tax_rate: "19.00",
  price_gross: "20.0000",
};

function Harness({ onRows }: { onRows: (rows: LineRow[]) => void }) {
  const [rows, setRows] = useState<LineRow[]>([]);
  const totals = previewTotals(
    rows.map((r) => ({ kind: r.kind, quantity: r.quantity, price: r.price, discount: r.discount, tax: r.tax })),
    "",
    false,
  );
  return (
    <LinesEditor
      rows={rows}
      onChange={(next) => {
        setRows(next);
        onRows(next);
      }}
      totals={totals.lineTotals}
      errors={{ "lines.0.quantity": "Menge fehlt" }}
      itemSearch={{ key: "test", fn: async () => [SHIRT] }}
      texts={[{ id: "t1", name: "Lieferung", text: "Lieferung frei Haus" }]}
      readOnly={false}
    />
  );
}

function renderEditor(onRows = vi.fn<(rows: LineRow[]) => void>()) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <Harness onRows={onRows} />
    </QueryClientProvider>,
  );
  return onRows;
}

describe("LinesEditor", () => {
  it("fügt Artikel aus der Suche ein und rechnet die Zeile", async () => {
    const user = userEvent.setup();
    const onRows = renderEditor();
    await user.type(screen.getByLabelText("Artikel suchen und hinzufügen"), "shirt");
    await user.click(await screen.findByRole("button", { name: /T-Shirt/ }));
    const rows: LineRow[] = onRows.mock.lastCall?.[0] ?? [];
    expect(rows).toHaveLength(1);
    expect(rows[0]).toMatchObject({ kind: "item", item_id: "i1", name: "T-Shirt", manual: false, price: "20" });
    expect(rows[0].description).toBe(""); // Artikelbeschreibung nicht auf Belege
    await user.clear(screen.getByLabelText("Menge"));
    await user.type(screen.getByLabelText("Menge"), "3");
    expect(screen.getByText(formatMoney(60))).toBeInTheDocument();
    // Fehler der API am Feld
    expect(screen.getByLabelText("Menge")).toHaveAccessibleDescription("Menge fehlt");
  });

  it("legt freie Positionen, Texte und Textbausteine an und sortiert um", async () => {
    const user = userEvent.setup();
    const onRows = renderEditor();
    await user.click(screen.getByRole("button", { name: "Freie Position" }));
    await user.selectOptions(screen.getByLabelText("Textbaustein als Position einfügen"), "t1");
    let rows: LineRow[] = onRows.mock.lastCall?.[0] ?? [];
    expect(rows.map((r) => r.kind)).toEqual(["free", "text"]);
    expect(rows[1].description).toBe("Lieferung frei Haus");
    await user.click(screen.getByRole("button", { name: "Text nach oben" }));
    rows = onRows.mock.lastCall?.[0] ?? [];
    expect(rows.map((r) => r.kind)).toEqual(["text", "free"]);
    await user.click(screen.getByRole("button", { name: "Position 1 entfernen" }));
    rows = onRows.mock.lastCall?.[0] ?? [];
    expect(rows.map((r) => r.kind)).toEqual(["text"]);
  });
});

describe("LineTotals", () => {
  it("zeigt Rabatt nur, wenn es einen gibt, und Steuer je Satz", () => {
    render(
      <LineTotals
        linesGross="150.00"
        discountAmount="15.00"
        gross="135.00"
        vats={[{ rate: "19.00", net: "75.63", vat: "14.37" }]}
        smallBusiness={false}
      />,
    );
    expect(screen.getByText("Rabatt")).toBeInTheDocument();
    expect(screen.getByText(/enthaltene USt\. 19 % auf 75,63/)).toBeInTheDocument();
  });
});
