import { act, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useLocation } from "react-router";
import { describe, expect, it, vi } from "vitest";

import { renderPage } from "../test/api";
import { FilterChip, FilterChips, Pagination, SearchBar, useListParams } from "./listing";

function List() {
  const { get, set, offset, setOffset } = useListParams();
  const status = get("status") as "open" | "paid" | undefined;
  const location = useLocation();
  return (
    <>
      <SearchBar value={get("q") ?? ""} onSearch={(q) => set({ q })} label="Belege durchsuchen" delay={10} />
      <FilterChips
        label="Status"
        value={status}
        onChange={(v) => set({ status: v })}
        options={[
          { value: undefined, label: "Alle" },
          { value: "open", label: "Offen", count: 3 },
          { value: "paid", label: "Bezahlt" },
        ]}
      >
        <FilterChip pressed={get("ohne") === "1"} onClick={() => set({ ohne: get("ohne") ? null : "1" })}>
          Ohne Datei
        </FilterChip>
      </FilterChips>
      <Pagination offset={offset} limit={50} total={120} onChange={setOffset} />
      <p data-testid="url">{location.search}</p>
    </>
  );
}

const url = () => screen.getByTestId("url").textContent;

describe("Listenbausteine", () => {
  it("Suche, Filter und Seiten stehen in der Adresse; Filter springt auf Seite 1", async () => {
    const user = userEvent.setup();
    renderPage(<List />);
    await user.click(screen.getByRole("button", { name: "Nächste Seite" }));
    expect(url()).toBe("?ab=50");
    expect(screen.getByText("51–100 von 120")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Offen/ }));
    expect(url()).toBe("?status=open");
    expect(screen.getByRole("button", { name: /Offen/ })).toHaveAttribute("aria-pressed", "true");
    await user.click(screen.getByRole("button", { name: "Ohne Datei" }));
    expect(url()).toBe("?status=open&ohne=1");
    await user.type(screen.getByRole("searchbox", { name: "Belege durchsuchen" }), "Müller");
    await vi.waitFor(() => expect(url()).toBe("?status=open&ohne=1&q=M%C3%BCller"));
    await user.click(screen.getByRole("button", { name: "Alle" }));
    expect(url()).toBe("?ohne=1&q=M%C3%BCller");
  });

  it("Suchleiste übernimmt Änderungen von außen", async () => {
    const onSearch = vi.fn<(q: string) => void>();
    const { rerender } = await import("@testing-library/react").then(({ render }) =>
      render(<SearchBar value="alt" onSearch={onSearch} label="Suche" />),
    );
    expect(screen.getByRole("searchbox")).toHaveValue("alt");
    act(() => rerender(<SearchBar value="neu" onSearch={onSearch} label="Suche" />));
    expect(screen.getByRole("searchbox")).toHaveValue("neu");
    expect(onSearch).not.toHaveBeenCalled();
  });

  it("ohne weitere Seite kein Blättern", async () => {
    const { render } = await import("@testing-library/react");
    render(<Pagination offset={0} limit={50} total={12} onChange={() => {}} />);
    expect(screen.queryByRole("navigation", { name: "Seiten" })).not.toBeInTheDocument();
  });
});
