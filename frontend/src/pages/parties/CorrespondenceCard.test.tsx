import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { mockApi, renderPage } from "../../test/api";
import { ME } from "../../test/data";
import { CorrespondenceCard } from "./CorrespondenceCard";

const item = (over: object) => ({
  kind: "mail",
  id: "x1",
  at: "2026-12-01T10:00:00Z",
  direction: "out",
  title: "Rechnung",
  who: "kunde@example.com",
  path: null,
  status: "sent",
  error: null,
  attachments: 0,
  ...over,
});

describe("CorrespondenceCard", () => {
  it("zeigt Briefe und Mails in beide Richtungen, sucht und lädt ältere nach", async () => {
    const fetch = mockApi({
      "GET /api/auth/me": () => [200, ME],
      "GET /api/parties/p1/correspondence": () => [
        200,
        {
          items: [
            item({ kind: "posteingang.message", id: "m1", direction: "in", title: "Freigabe", who: "Muster GmbH", path: "/posteingang/m1", status: null, attachments: 2 }),
            item({}),
            item({ kind: "letter", id: "l1", title: "Zusage", who: "Jana Brandt", status: null }),
          ],
          more: true,
        },
      ],
      "GET /api/parties/p1/mails/x1": () => [
        200,
        { ...item({}), to_addrs: [], cc_addrs: [], bcc_addrs: [], from_address: "wir@example.com", sent_at: null, body_text: "Anbei die Rechnung", files: [] },
      ],
    });
    renderPage(<CorrespondenceCard partyId="p1" />);
    const user = userEvent.setup();

    expect(await screen.findByRole("link", { name: "Freigabe" })).toHaveAttribute("href", "/posteingang/m1");
    expect(screen.getByText(/von Muster GmbH/)).toBeInTheDocument();
    expect(screen.getByText(/an Jana Brandt/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Brief „Zusage“ herunterladen" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Rechnung" }));
    expect(await screen.findByText("Anbei die Rechnung")).toBeInTheDocument();

    const urls = () => fetch.mock.calls.map(([u]) => String(u)).filter((u) => u.includes("correspondence"));
    await user.click(screen.getByRole("button", { name: "Ältere anzeigen" }));
    await waitFor(() => expect(urls().at(-1)).toContain("limit=100"));
    await user.type(screen.getByLabelText("Schriftverkehr durchsuchen"), "Frei");
    await waitFor(() => expect(urls().at(-1)).toContain("q=Frei"));
    expect(urls().at(-1)).toContain("limit=50");
  });
});
