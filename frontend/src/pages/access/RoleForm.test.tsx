import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { Role } from "../../api/access";
import { mockApi, renderPage } from "../../test/api";
import { RoleForm } from "./RoleForm";

const ROLE: Role = {
  id: "r1",
  key: "office",
  name: "Büro/Vertrieb",
  description: "Kunden und Mails",
  is_system: true,
  permissions: ["parties.*"],
  user_count: 2,
  group_count: 0,
};

describe("RoleForm", () => {
  it("belegt die Felder mit der geladenen Rolle vor", async () => {
    mockApi({ "GET /api/access/roles/r1": () => [200, ROLE] });
    renderPage(<RoleForm />, { path: "/system/rollen/:id", url: "/system/rollen/r1" });
    expect(await screen.findByLabelText("Name *")).toHaveValue("Büro/Vertrieb");
    expect(screen.getByLabelText("Beschreibung")).toHaveValue("Kunden und Mails");
  });

  it("überschreibt Eingaben nicht, wenn die Rolle im Hintergrund neu geladen wird", async () => {
    let name = "Büro/Vertrieb";
    mockApi({ "GET /api/access/roles/r1": () => [200, { ...ROLE, name }] });
    const { client } = renderPage(<RoleForm />, { path: "/system/rollen/:id", url: "/system/rollen/r1" });
    const user = userEvent.setup();
    const input = await screen.findByLabelText("Name *");
    await user.clear(input);
    await user.type(input, "Vertrieb");

    name = "Von woanders geändert";
    await client.refetchQueries({ queryKey: ["role", "r1"] });
    await waitFor(() => expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Von woanders geändert"));
    expect(screen.getByLabelText("Name *")).toHaveValue("Vertrieb");
  });

  it("startet leer für eine neue Rolle", async () => {
    mockApi();
    renderPage(<RoleForm />, { path: "/system/rollen/:id", url: "/system/rollen/neu" });
    expect(await screen.findByLabelText("Name *")).toHaveValue("");
    expect(screen.getByRole("button", { name: "Speichern" })).toBeDisabled();
  });
});
