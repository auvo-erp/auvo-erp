import { screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { moduleListColumns, moduleSlotCards, moduleSlotTabs } from "../modules";
import { mockApi, renderPage } from "../test/api";
import { ME } from "../test/data";
import { DetailTabs } from "./DetailPage";
import { ListCellView, ModuleSlot, useListColumns, useSlotTabs } from "./ModuleSlot";

const Lager = ({ id }: { id: string }) => <p>Bestand von {id}</p>;
const Shop = () => <p>Shop</p>;
const Kaputt = () => {
  throw new Error("kaputt");
};

const FOUND = {
  "./modules/lager/index.tsx": {
    slotCards: {
      "artikel.item": [
        { key: "bestand", permission: "lager.read", order: 10, load: async () => Lager },
        { key: "kaputt", permission: "lager.read", load: async () => Kaputt },
      ],
    },
  },
  "./modules/shop/index.tsx": { slotCards: { "artikel.item": [{ key: "x", permission: "shop.read", order: 5, load: async () => Shop }] } },
  // eigener Platz: zeigt das Modul selbst, nicht über ModuleSlot
  "./modules/artikel/index.tsx": { slotCards: { "artikel.item": [{ key: "eigen", permission: "", load: async () => Shop }] } },
};

describe("Karten anderer Module auf der Seite eines Moduls", () => {
  it("je Platz sortiert, ohne Karten des Eigentümers", () => {
    expect(moduleSlotCards(FOUND, "artikel.item").map((c) => c.key)).toEqual(["shop.x", "lager.bestand", "lager.kaputt"]);
    expect(moduleSlotCards(FOUND, "auftraege.order")).toEqual([]);
  });

  it("nur aktive Module mit Recht, Fehler bleiben in der Karte", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    mockApi({
      "GET /api/auth/me": () => [200, { ...ME, permissions: ["lager.read", "shop.read"], modules: ["lager", "artikel"] }],
    });
    renderPage(<ModuleSlot slot="artikel.item" id="i1" cards={moduleSlotCards(FOUND, "artikel.item")} />);
    expect(await screen.findByText("Bestand von i1")).toBeInTheDocument();
    expect(await screen.findByText("Diese Karte konnte nicht angezeigt werden: kaputt")).toBeInTheDocument();
    expect(screen.queryByText("Shop")).not.toBeInTheDocument(); // Modul shop nicht aktiv
  });
});

describe("Tabs anderer Module auf einer Detailseite", () => {
  const TABS = {
    "./modules/lager/index.tsx": {
      slotTabs: { "artikel.item": [{ key: "lager", label: "Lager", permission: "lager.read", order: 10, load: async () => Lager }] },
    },
    "./modules/shop/index.tsx": {
      slotTabs: { "artikel.item": [{ key: "shop", label: "Shop", permission: "shop.read", load: async () => Shop }] },
    },
  };

  function Page() {
    const extra = useSlotTabs("artikel.item", "i7", moduleSlotTabs(TABS, "artikel.item"));
    return <DetailTabs label="Bereiche" tabs={[{ key: "overview", label: "Übersicht", render: () => <p>Stammdaten</p> }, ...extra]} />;
  }

  it("hängt Tabs aktiver Module mit Recht an", async () => {
    mockApi({
      "GET /api/auth/me": () => [200, { ...ME, permissions: ["lager.read"], modules: ["lager", "shop", "artikel"] }],
    });
    renderPage(<Page />, { url: "/?tab=lager.lager" });
    expect(await screen.findByText("Bestand von i7")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Lager" })).toHaveAttribute("aria-selected", "true");
    expect(screen.queryByRole("tab", { name: "Shop" })).not.toBeInTheDocument(); // ohne Recht
  });
});

describe("Spalten anderer Module in einer Liste", () => {
  const COLUMNS = {
    "./modules/lager/index.tsx": {
      listColumns: {
        "artikel.items": [
          {
            key: "bestand",
            label: "Bestand",
            permission: "lager.read",
            align: "right" as const,
            fetch: async (ids: string[]) => Object.fromEntries(ids.map((id) => [id, { text: `${id}: 5`, tone: "warn" as const }])),
          },
        ],
      },
    },
    "./modules/shop/index.tsx": {
      listColumns: { "artikel.items": [{ key: "shop", label: "Im Shop", permission: "shop.read", order: 1, fetch: async () => ({}) }] },
    },
  };

  function List() {
    const extra = useListColumns("artikel.items", ["i1", "i2"], moduleListColumns(COLUMNS, "artikel.items"));
    return (
      <table>
        <thead>
          <tr>
            {extra.columns.map((c) => (
              <th key={c.key}>{c.label}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {["i1", "i2"].map((id) => (
            <tr key={id}>
              {extra.columns.map((c) => (
                <td key={c.key}>
                  <ListCellView cell={extra.cell(c.key, id)} />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    );
  }

  it("sortiert, ohne Eigentümer, nur aktive Module mit Recht, Werte in einem Aufruf", async () => {
    expect(moduleListColumns(COLUMNS, "artikel.items").map((c) => c.key)).toEqual(["shop.shop", "lager.bestand"]);
    mockApi({
      "GET /api/auth/me": () => [200, { ...ME, permissions: ["lager.read"], modules: ["lager", "shop", "artikel"] }],
    });
    renderPage(<List />);
    expect(await screen.findByText("i2: 5")).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Bestand" })).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "Im Shop" })).not.toBeInTheDocument(); // ohne Recht
  });
});
