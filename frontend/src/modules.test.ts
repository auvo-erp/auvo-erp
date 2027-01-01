import { describe, expect, it, vi } from "vitest";

import { moduleRoutes } from "./modules";

const Page = () => null;

describe("moduleRoutes", () => {
  it("übernimmt Pfade unter der eigenen Modul-ID", async () => {
    const routes = moduleRoutes({
      "./modules/hallo/index.tsx": {
        routes: [
          { path: "hallo", load: async () => Page },
          { path: "hallo/:id", load: async () => Page },
        ],
      },
    });
    expect(routes.map((r) => r.path)).toEqual(["hallo", "hallo/:id"]);
    const lazy = routes[0].lazy as () => Promise<{ Component: unknown }>;
    expect(typeof (await lazy()).Component).toBe("function"); // Seite hinter ModuleGate
  });

  it("ignoriert Pfade, die Kern-Seiten oder fremde Module überdecken würden", () => {
    const error = vi.spyOn(console, "error").mockImplementation(() => {});
    const routes = moduleRoutes({
      "./modules/hallo/index.tsx": {
        routes: [
          { path: "kunden", load: async () => Page },
          { path: "halloween", load: async () => Page },
          { path: "rechnungen/neu", load: async () => Page },
        ],
      },
      "./modules/kaputt/index.tsx": {},
    });
    expect(routes).toEqual([]);
    expect(error).toHaveBeenCalledTimes(3);
    error.mockRestore();
  });
});
