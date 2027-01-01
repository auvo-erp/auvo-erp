import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";

import { type LineRow, LinesEditor, lineRowFromLine } from "./LinesEditor";
import { partyTaxCase, type TaxCase, TaxCaseCard, type TaxParty } from "./TaxCaseCard";

const at = (country: string, more: TaxParty = {}): TaxParty => ({ addresses: [{ kind: "billing", country }], ...more });

describe("Vorschlag nach den Kundendaten", () => {
  it("achtet auf Land, USt-IdNr. und § 13b", () => {
    expect(partyTaxCase(undefined)).toBeNull();
    expect(partyTaxCase(at("DE", { vat_id: "DE123456789" }))).toBeNull();
    expect(partyTaxCase(at("AT", { vat_id: "ATU12345678" }))).toBe("eu");
    expect(partyTaxCase(at("AT"))).toBeNull(); // ohne USt-IdNr. mit Umsatzsteuer
    expect(partyTaxCase(at("CH"))).toBe("export");
    expect(partyTaxCase(at("DE", { reverse_charge: true }))).toBe("reverse");
  });
});

function Harness({ party, onChange }: { party: TaxParty; onChange: (v: TaxCase | null, r: string) => void }) {
  const [state, setState] = useState<{ value: TaxCase | null; reason: string }>({ value: null, reason: "" });
  return (
    <TaxCaseCard
      value={state.value}
      reason={state.reason}
      onChange={(value, reason) => {
        setState({ value, reason });
        onChange(value, reason);
      }}
      party={party}
      errors={{}}
      readOnly={false}
    />
  );
}

describe("Karte „Umsatzsteuer“", () => {
  it("schlägt vor, stellt aber erst auf Klick um", async () => {
    const onChange = vi.fn<(v: TaxCase | null, r: string) => void>();
    const user = userEvent.setup();
    render(<Harness party={at("CH")} onChange={onChange} />);
    expect(screen.getByLabelText("Berechnung")).toHaveValue("");
    await user.click(screen.getByRole("button", { name: /Drittland/ }));
    expect(onChange).toHaveBeenLastCalledWith("export", "");
    expect(screen.queryByRole("button", { name: /Drittland/ })).not.toBeInTheDocument();
  });

  it("fragt nach dem Grund und warnt ohne USt-IdNr.", async () => {
    const onChange = vi.fn<(v: TaxCase | null, r: string) => void>();
    const user = userEvent.setup();
    render(<Harness party={at("AT")} onChange={onChange} />);
    await user.selectOptions(screen.getByLabelText("Berechnung"), "eu");
    expect(screen.getByText(/fehlt die USt-IdNr/)).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Berechnung"), "exempt");
    await user.type(screen.getByLabelText("Grund der Steuerbefreiung"), "§ 4");
    expect(onChange).toHaveBeenLastCalledWith("exempt", "§ 4");
  });
});

describe("Positionen ohne Umsatzsteuer", () => {
  it("nimmt Nettopreise an und fragt Ware oder Leistung", async () => {
    const onRows = vi.fn<(rows: LineRow[]) => void>();
    function Lines() {
      const [rows, setRows] = useState<LineRow[]>([
        lineRowFromLine({
          kind: "free", name: "Montage", quantity: "1", unit_price_gross: "119", discount_percent: "0", tax_rate: "19", is_service: false,
        } as Parameters<typeof lineRowFromLine>[0]),
      ]);
      return (
        <LinesEditor
          rows={rows}
          onChange={(next) => {
            setRows(next);
            onRows(next);
          }}
          totals={[100]}
          errors={{}}
          itemSearch={{ key: ["x"], url: "/api/x", toHits: () => [] } as never}
          readOnly={false}
          untaxed="supply"
        />
      );
    }
    const user = userEvent.setup();
    render(
      <QueryClientProvider client={new QueryClient()}>
        <Lines />
      </QueryClientProvider>,
    );
    const price = screen.getByLabelText("Preis netto €");
    expect(price).toHaveValue("100");
    await user.clear(price);
    await user.type(price, "50,5");
    expect(price).toHaveValue("50,5");
    expect(onRows.mock.lastCall?.[0][0].price).toBe("60,095"); // gespeichert wird brutto
    await user.selectOptions(screen.getByLabelText("Art"), "service");
    expect(onRows.mock.lastCall?.[0][0].service).toBe(true);
  });
});

const card = (vat_check: TaxParty["vat_check"]) =>
  render(
    <TaxCaseCard value="eu" reason="" onChange={() => {}} party={at("AT", { vat_id: "ATU12345678", vat_check })} errors={{}} readOnly={false} />,
  );

describe("Prüfung der USt-IdNr.", () => {
  it("weist auf fehlende und ungültige Prüfung hin", () => {
    const { unmount } = card(null);
    expect(screen.getByText(/noch nicht geprüft/)).toBeInTheDocument();
    unmount();
    const second = card({ valid: false, message: "nicht vergeben" });
    expect(screen.getByText(/nicht vergeben/)).toBeInTheDocument();
    second.unmount();
    card({ valid: true, message: "gültig" });
    expect(screen.queryByText(/geprüft|Prüfung/)).not.toBeInTheDocument();
  });
});
