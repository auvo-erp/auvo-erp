import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AccountPicker } from "./AccountPicker";

function show(props: Partial<Parameters<typeof AccountPicker>[0]> = {}) {
  const onChange = vi.fn();
  const fetch = vi.fn(async (_input: RequestInfo | URL) =>
    new Response(JSON.stringify([{ number: "4910", label: "Porto", group: "expense" }]), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    }),
  );
  vi.stubGlobal("fetch", fetch);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <AccountPicker
        account="3400"
        label="Wareneingang 19 % Vorsteuer"
        source="default"
        index={1}
        onChange={onChange}
        {...props}
      />
    </QueryClientProvider>,
  );
  return { onChange, fetch };
}

afterEach(() => vi.unstubAllGlobals());

describe("Konto einer Position", () => {
  it("zeigt Konto und Herkunft, ändert per Suche", async () => {
    const { onChange, fetch } = show();
    expect(screen.getByText("3400")).toBeTruthy();
    expect(screen.getByText("(Standard)")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Position 2: Konto ändern" }));
    await userEvent.type(screen.getByLabelText("Position 2: Konto suchen"), "porto");
    await userEvent.click(await screen.findByRole("button", { name: /Porto/ }));
    expect(onChange).toHaveBeenCalledWith({ account: "4910", account_source: "manual", account_label: "Porto" });
    expect(String(fetch.mock.calls.at(-1)?.[0])).toContain("/api/eingangsrechnungen/accounts?q=porto");
  });

  it("fehlendes Konto, nur lesen", () => {
    show({ account: null, label: null, source: null, readOnly: true });
    expect(screen.getByText("fehlt")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Konto ändern/ })).toBeNull();
  });
});
