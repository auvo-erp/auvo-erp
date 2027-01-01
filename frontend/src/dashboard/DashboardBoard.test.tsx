import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { WidgetItem } from "../api/dashboard";
import { mockApi, renderPage } from "../test/api";
import { ME } from "../test/data";
import { catalogEntries, defaultItems, visibleWidgets, withDefaults } from "./catalog";
import { adjust, DashboardBoard, mergeLayout } from "./DashboardBoard";
import type { WidgetProps } from "./types";

function Hello({ config }: WidgetProps) {
  return <p>Hallo {String(config.name)}</p>;
}
function Broken(): never {
  throw new Error("kaputt");
}

const CATALOG = catalogEntries("test", [
  {
    key: "hello",
    title: "Gruß",
    description: "Sagt Hallo.",
    permission: "",
    size: { w: 4, h: 2, minW: 2, maxW: 6 },
    settings: [{ key: "name", label: "Name", type: "text", default: "Welt" }],
    load: async () => Hello,
  },
  { key: "broken", title: "Kaputt", description: "Wirft.", permission: "", size: { w: 4, h: 2 }, load: async () => Broken },
]);

const item = (id: string, widget = "test.hello", extra: Partial<WidgetItem> = {}): WidgetItem => ({
  id,
  widget,
  x: 0,
  y: 0,
  w: 4,
  h: 2,
  config: {},
  ...extra,
});

describe("Raster-Hilfen", () => {
  it("hält Position und Größe in den Grenzen", () => {
    const w = CATALOG[0];
    expect(adjust(item("a"), w, { x: -1 })).toMatchObject({ x: 0 });
    expect(adjust(item("a", "test.hello", { x: 8 }), w, { x: 5 })).toMatchObject({ x: 8 });
    expect(adjust(item("a"), w, { w: 5 })).toMatchObject({ w: 6 }); // maxW
    expect(adjust(item("a"), w, { w: -5 })).toMatchObject({ w: 2 }); // minW
    expect(adjust(item("a"), w, { y: -1, h: 1 })).toMatchObject({ y: 0, h: 3 });
    // breiter am rechten Rand schiebt nach links
    expect(adjust(item("a", "test.hello", { x: 8, w: 4 }), w, { w: 2 })).toMatchObject({ x: 6, w: 6 });
  });

  it("übernimmt die Lage aus dem Raster und meldet keine Änderung, wenn alles gleich ist", () => {
    const items = [item("a"), item("b", "test.hello", { x: 4 })];
    expect(mergeLayout(items, [{ i: "a", x: 0, y: 0, w: 4, h: 2 }])).toBe(items);
    expect(mergeLayout(items, [{ i: "b", x: 4, y: 3, w: 4, h: 2 }])[1]).toMatchObject({ y: 3 });
  });

  it("ergänzt Standardwerte, filtert nach Modul und Recht, Standardauswahl nach Katalog", () => {
    expect(withDefaults(CATALOG[0], {})).toEqual({ name: "Welt" });
    expect(withDefaults(CATALOG[0], { name: "Kim" })).toEqual({ name: "Kim" });
    const mixed = [
      ...catalogEntries("core", [{ ...CATALOG[0], key: "quick" }]),
      ...catalogEntries("rechnungen", [{ ...CATALOG[0], key: "offen", permission: "rechnungen.read" }]),
      ...catalogEntries("lager", [{ ...CATALOG[0], key: "bestand" }]),
    ];
    const me = { ...ME, permissions: ["rechnungen.read"], modules: ["rechnungen"] };
    expect(visibleWidgets(me, mixed).map((w) => w.id)).toEqual(["core.quick", "rechnungen.offen"]);
    expect(visibleWidgets({ ...me, permissions: [] }, mixed).map((w) => w.id)).toEqual(["core.quick"]);
    expect(defaultItems(mixed).map((i) => [i.widget, i.x, i.w])).toEqual([["core.quick", 0, 6]]);
  });
});

describe("DashboardBoard", () => {
  it("zeigt Widgets, fängt Fehler je Widget ab und behält unbekannte im Layout", async () => {
    mockApi();
    const onSave = vi.fn<(items: WidgetItem[]) => Promise<undefined>>(async () => undefined);
    const items = [item("a"), item("b", "test.broken", { x: 4 }), item("c", "fremd.widget", { y: 4 })];
    renderPage(<DashboardBoard items={items} catalog={CATALOG} onSave={onSave} />);
    expect(await screen.findByText("Hallo Welt")).toBeInTheDocument();
    expect(await screen.findByRole("alert")).toHaveTextContent("kaputt");
    expect(screen.queryByRole("region", { name: /fremd/ })).not.toBeInTheDocument();

    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Dashboard anpassen" }));
    await user.click(screen.getByRole("button", { name: "Fertig" }));
    expect(onSave).toHaveBeenCalledWith(expect.arrayContaining([expect.objectContaining({ id: "c" })]));
  });

  it("fügt hinzu, konfiguriert, verschiebt per Tastatur und entfernt", async () => {
    mockApi();
    const onSave = vi.fn<(items: WidgetItem[]) => Promise<undefined>>(async () => undefined);
    renderPage(<DashboardBoard items={[item("a")]} catalog={CATALOG} onSave={onSave} />);
    const user = userEvent.setup();
    await screen.findByText("Hallo Welt");
    await user.click(screen.getByRole("button", { name: "Dashboard anpassen" }));

    await user.click(screen.getByRole("button", { name: "Widget hinzufügen" }));
    await user.click(screen.getByRole("button", { name: "Hinzufügen: Gruß" }));
    expect(await screen.findAllByText("Hallo Welt")).toHaveLength(2);

    const [first] = screen.getAllByRole("region", { name: "Gruß" });
    await user.click(within(first).getByRole("button", { name: "Einstellungen: Gruß" }));
    const name = within(first).getByLabelText("Name");
    await user.clear(name);
    await user.type(name, "Kim");
    await user.click(within(first).getByRole("button", { name: "Übernehmen" }));
    expect(await within(first).findByText("Hallo Kim")).toBeInTheDocument();

    await user.click(within(first).getByRole("button", { name: "Position und Größe: Gruß" }));
    await user.click(within(first).getByRole("button", { name: "Breiter" }));
    await user.click(within(first).getByRole("button", { name: "Nach rechts" }));

    const second = screen.getAllByRole("region", { name: "Gruß" })[1];
    await user.click(within(second).getByRole("button", { name: "Entfernen: Gruß" }));
    await user.click(screen.getByRole("button", { name: "Fertig" }));

    expect(onSave).toHaveBeenCalledTimes(1);
    const saved = onSave.mock.calls[0][0];
    expect(saved).toHaveLength(1);
    expect(saved[0]).toMatchObject({ id: "a", x: 1, w: 5, config: { name: "Kim" } });
  });

  it("verwirft Änderungen mit Abbrechen", async () => {
    mockApi();
    const onSave = vi.fn<(items: WidgetItem[]) => Promise<undefined>>(async () => undefined);
    renderPage(<DashboardBoard items={[item("a")]} catalog={CATALOG} onSave={onSave} />);
    const user = userEvent.setup();
    await screen.findByText("Hallo Welt");
    await user.click(screen.getByRole("button", { name: "Dashboard anpassen" }));
    await user.click(screen.getByRole("button", { name: "Entfernen: Gruß" }));
    expect(screen.queryByText("Hallo Welt")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Abbrechen" }));
    expect(await screen.findByText("Hallo Welt")).toBeInTheDocument();
    expect(onSave).not.toHaveBeenCalled();
  });
});
