// Frontend-Teil des Moduls Lager: Seiten unter /lager (Unterpunkte im Menü statt Tabs, seit 0.6), Tab und Kennzahlen auf der Artikelseite, Karten auf Auftrags- und Rechnungsseite, Spalten in der Artikelliste, Widget.
import { formatNumber, http, type ListCell, type ListColumn } from "@auvo/core";
import type { DashboardWidget, ModuleRoute, SlotCard, SlotTab } from "@auvo/core";

export const routes: ModuleRoute[] = [
  { path: "lager", load: () => import("./StockList").then((m) => m.StockList) },
  { path: "lager/wareneingang", load: () => import("./ReceiptList").then((m) => m.ReceiptList) },
  { path: "lager/wareneingang/neu", load: () => import("./ReceiptPage").then((m) => m.ReceiptPage) },
  { path: "lager/wareneingang/:id", load: () => import("./ReceiptPage").then((m) => m.ReceiptPage) },
  { path: "lager/inventur", load: () => import("./InventoryList").then((m) => m.InventoryList) },
  { path: "lager/inventur/:id", load: () => import("./InventoryPage").then((m) => m.InventoryPage) },
  { path: "lager/umbuchungen", load: () => import("./Corrections").then((m) => m.Corrections) },
  { path: "lager/nachbestellen", load: () => import("./Reorder").then((m) => m.Reorder) },
];

// Tab „Lager“ auf der Artikelseite (Platz des Moduls Artikel, id = Artikel; seit 0.4 Tab statt
// Karte) und an gebuchten Eingangsrechnungen (Eingangsrechnungen ab 0.10, id = Beleg; seit 0.5)
export const slotTabs: Record<string, SlotTab[]> = {
  "artikel.item": [
    { key: "lager", label: "Lager", permission: "lager.read", order: 10, load: () => import("./ItemCard").then((m) => m.ItemCard) },
  ],
  "eingangsrechnungen.invoice": [
    { key: "lager", label: "Lager", permission: "lager.read", order: 10, load: () => import("./InvoiceCard").then((m) => m.InvoiceCard) },
  ],
  // Tab auf der Auftragsseite (Aufträge ab 0.6, id = Auftrag; vorher Karte); ohne Aufträge nie angezeigt
  "auftraege.order": [
    { key: "lager", label: "Lager", permission: "lager.read", order: 10, load: () => import("./OrderCard").then((m) => m.OrderCard) },
  ],
};

type ListStock = { tracked: boolean; stock: string; available: string; low: boolean; variants: number };

// beide Spalten fragen dieselben Artikel ab: eine Anfrage, kurz wiederverwendet
let recent: { key: string; at: number; promise: Promise<Record<string, ListStock>> } | null = null;

function listStock(ids: string[]): Promise<Record<string, ListStock>> {
  const key = ids.join(",");
  if (!recent || recent.key !== key || Date.now() - recent.at > 2000) {
    const params = new URLSearchParams(ids.map((id) => ["ids", id]));
    recent = { key, at: Date.now(), promise: http.get<Record<string, ListStock>>(`/api/lager/stock/items?${params}`) };
  }
  return recent.promise;
}

function cells(ids: string[], pick: (s: ListStock) => ListCell) {
  return listStock(ids).then((data) => Object.fromEntries(Object.entries(data).map(([id, s]) => [id, s.tracked ? pick(s) : { text: "–", tone: "muted" as const, title: "Bestand wird nicht geführt" }])));
}

const summed = (s: ListStock) => (s.variants > 0 ? `Summe aus ${s.variants} Varianten` : undefined);

// Spalten in der Artikelliste (Artikel ab 0.51, Platz „artikel.items“, id = Artikel bzw. Grundartikel)
export const listColumns: Record<string, ListColumn[]> = {
  "artikel.items": [
    {
      key: "bestand",
      label: "BESTAND",
      permission: "lager.read",
      order: 10,
      align: "right",
      fetch: (ids) => cells(ids, (s) => ({ text: formatNumber(s.stock), title: summed(s) })),
    },
    {
      key: "verfuegbar",
      label: "VERFÜGBAR",
      permission: "lager.read",
      order: 11,
      align: "right",
      fetch: (ids) =>
        cells(ids, (s) => ({
          text: formatNumber(s.available),
          tone: s.low ? "warn" : undefined,
          title: [summed(s), s.low ? "Unter Mindestbestand oder negativ" : undefined].filter(Boolean).join(" · ") || undefined,
        })),
    },
  ],
};

export const slotCards: Record<string, SlotCard[]> = {
  // Kennzahlen im Kopf der Artikelseite (Artikel ab 0.6, id = Artikel)
  "artikel.figures": [
    { key: "lager", permission: "lager.read", order: 10, load: () => import("./ItemCard").then((m) => m.ItemFigures) },
  ],
};

export const dashboardWidgets: DashboardWidget[] = [
  {
    key: "lager",
    title: "Lager",
    description: "Unter Mindestbestand, negativer Bestand, Lagerwert und die letzten Wareneingänge.",
    permission: "lager.read",
    size: { w: 6, h: 4, minW: 4, minH: 2 },
    settings: [{ key: "limit", label: "Anzahl Einträge", type: "number", min: 1, max: 20, default: 5 }],
    load: () => import("./DashboardWidgets").then((m) => m.StockWidget),
  },
];
