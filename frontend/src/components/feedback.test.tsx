import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { Badge, Notices, setNotices } from "./feedback";

describe("Badges und Hinweise", () => {
  it("Badge mit Ton", () => {
    render(<Badge tone="cancelled">Storniert</Badge>);
    expect(screen.getByText("Storniert")).toHaveClass("line-through");
  });

  it("Hinweise je Bereich, bis OK oder Verlassen", async () => {
    const user = userEvent.setup();
    const { unmount } = render(<Notices scope="auftraege" />);
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    act(() => setNotices("auftraege", ["10001 Shirt: Bestand jetzt -2 (negativ)"]));
    act(() => setNotices("rechnungen", ["anderer Bereich"]));
    expect(screen.getByRole("status")).toHaveTextContent("Bestand jetzt -2");
    expect(screen.queryByText("anderer Bereich")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "OK" }));
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    act(() => setNotices("auftraege", ["wieder"]));
    unmount();
    render(<Notices scope="auftraege" />);
    expect(screen.queryByRole("status")).not.toBeInTheDocument(); // beim Verlassen verworfen
  });
});
