// Datenzugriff und Hilfen für das Modul Lager (/api/lager).
import { formatNumber, http, query, UNITS, useMe, useMutation, useQuery, useQueryClient } from "@auvo/core";

export const KEY = ["lager"] as const;

export type StockFilter = "all" | "below" | "negative" | "untracked";
export type MovementKind = "receipt" | "issue" | "correction" | "inventory";
export type ReceiptStatus = "draft" | "booked" | "cancelled";

export type StockRow = {
  item_id: string;
  number: string;
  name: string;
  parent_id: string | null;
  category_id: string | null;
  unit: string;
  archived: boolean;
  tracked: boolean;
  stock: string;
  /** offene Aufträge, noch nicht ausgebucht (ab Lager 0.2, sonst "0") */
  reserved: string;
  /** Bestand − reserviert */
  available: string;
  min_stock: string | null;
  bin: string | null;
  purchase_price_net: string | null;
  value: string | null;
};
export type StockList = { total: number; items: StockRow[] };
export type Summary = {
  tracked_count: number;
  below_count: number;
  negative_count: number;
  value: string;
  without_price: number;
};
export type Category = { id: string; name: string };

export type Movement = {
  id: string;
  item_id: string;
  quantity: string;
  kind: MovementKind;
  movement_date: string;
  reason: string | null;
  /** Grund einer Umbuchung (seit 0.6) */
  reason_kind?: ReasonKind | null;
  /** Storno: aufgehobene Umbuchung */
  reverses_id?: string | null;
  source: string | null;
  source_id: string | null;
  source_label: string | null;
  created_at: string;
};
export type VariantStock = {
  item_id: string;
  number: string;
  name: string;
  variant_label: string | null;
  tracked: boolean;
  stock: string;
  reserved: string;
  available: string;
  min_stock: string | null;
  bin: string | null;
};
export type Reservation = {
  order_id: string;
  number: string | null;
  delivery_date: string | null;
  item_id: string;
  quantity: string;
  /** seit 0.48: Art (z. B. „Produktion“) und Pfad in der Oberfläche */
  kind?: string;
  link?: string | null;
};
export type ItemStock = {
  item_id: string;
  kind: "service" | "variants" | "single";
  unit: string;
  tracked: boolean;
  stock: string;
  reserved: string;
  available: string;
  min_stock: string | null;
  bin: string | null;
  note: string | null;
  variants: VariantStock[];
  movements: Movement[];
  reservations: Reservation[];
  orders_installed: boolean;
};
export type CorrectionOut = { movement: Movement; stock: string; warnings: string[] };

export type ReceiptLine = {
  id: string;
  position: number;
  item_id: string;
  item_number: string;
  item_name: string;
  quantity: string;
  note: string | null;
};
export type Receipt = {
  id: string;
  number: string | null;
  status: ReceiptStatus;
  party_id: string | null;
  party_name: string | null;
  receipt_date: string;
  delivery_note: string | null;
  note: string | null;
  /** verknüpfte Eingangsrechnung (seit 0.3) */
  invoice_id: string | null;
  invoice_number: string | null;
  /** Bestellung beim Lieferanten (Modul Bestellungen, seit 0.72) */
  purchase_order_id?: string | null;
  purchase_order_number?: string | null;
  file_name: string | null;
  booked_at: string | null;
  cancelled_at: string | null;
  cancel_reason: string | null;
  created_at: string;
  lines: ReceiptLine[];
  warnings: string[];
  /** Abweichungen zur verknüpften Rechnung */
  invoice_hints: string[];
  /** Modul Eingangsrechnungen aktiv */
  invoices_enabled: boolean;
};
export type ReceiptListItem = {
  id: string;
  number: string | null;
  status: ReceiptStatus;
  party_id: string | null;
  party_name: string | null;
  receipt_date: string;
  delivery_note: string | null;
  invoice_id: string | null;
  invoice_number: string | null;
  /** Bestellung beim Lieferanten (Modul Bestellungen, seit 0.72) */
  purchase_order_id?: string | null;
  purchase_order_number?: string | null;
  line_count: number;
  quantity: string;
  has_file: boolean;
};
export type ReceiptIn = {
  party_id: string | null;
  receipt_date: string;
  delivery_note: string | null;
  note: string | null;
  invoice_id: string | null;
  lines: { item_id: string; quantity: string; note: string | null }[];
};

export type InventoryLine = {
  id: string;
  position: number;
  item_id: string;
  item_number: string;
  item_name: string;
  bin: string | null;
  expected: string;
  counted: string | null;
  booked: string | null;
};
export type Inventory = {
  id: string;
  status: "open" | "closed";
  category_id: string | null;
  category_name: string | null;
  count_date: string;
  note: string | null;
  started_at: string;
  closed_at: string | null;
  lines: InventoryLine[];
};
export type InventoryListItem = {
  id: string;
  status: "open" | "closed";
  category_name: string | null;
  count_date: string;
  started_at: string;
  closed_at: string | null;
  line_count: number;
  counted_count: number;
  booked_count: number;
};
export type InventoryClosed = { inventory: Inventory; booked: number; not_counted: number };

export type SupplierOffer = {
  party_id: string;
  party_name: string;
  supplier_number: string | null;
  last_price_net: string | null;
  last_price_date: string | null;
};
export type ReorderRow = {
  item_id: string;
  number: string;
  name: string;
  unit: string;
  stock: string;
  reserved: string;
  available: string;
  min_stock: string;
  /** bestellt oder im Entwurf, noch nicht da (seit 0.72) */
  on_order: string;
  missing: string;
  suppliers: SupplierOffer[];
};

export type RecentReceipt = { id: string; number: string | null; party_name: string | null; receipt_date: string; line_count: number };
export type Dashboard = { summary: Summary; below: StockRow[]; receipts: RecentReceipt[] };

export type OrderStockLine = {
  item_id: string;
  number: string;
  name: string;
  unit: string;
  quantity: string;
  tracked: boolean;
  stock: string;
  /** Bestand − Reservierungen anderer Aufträge */
  available: string;
  issued: string;
};
export type OrderStock = {
  order_id: string;
  state: "reserved" | "partial" | "issued" | "exempt" | "none";
  issued_at: string | null;
  lines: OrderStockLine[];
};

/** Gebuchte Rechnung eines Lieferanten zur Auswahl im Wareneingang (seit 0.3). */
export type InvoiceChoice = {
  id: string;
  number: string | null;
  supplier_number: string | null;
  invoice_date: string | null;
  total_gross: string;
};
export type InvoiceStockLine = {
  item_id: string;
  item_number: string;
  item_name: string;
  invoiced: string;
  received: string;
  open: string;
};
export type InvoiceStock = {
  invoice_id: string;
  number: string | null;
  party_id: string | null;
  linkable: boolean;
  lines: InvoiceStockLine[];
  hints: string[];
  receipts: { id: string; number: string | null; status: ReceiptStatus; receipt_date: string; delivery_note: string | null }[];
};

/** Bezeichnung einer Rechnung in Auswahllisten: "ER2026-00012 · RE-4711 vom 01.12.2026". */
export function invoiceLabel(i: Pick<InvoiceChoice, "number" | "supplier_number" | "invoice_date">): string {
  const parts = [i.number ?? "Entwurf"];
  if (i.supplier_number) parts.push(i.supplier_number);
  const text = parts.join(" · ");
  if (!i.invoice_date) return text;
  const [y, m, d] = i.invoice_date.split("-");
  return `${text} vom ${d}.${m}.${y}`;
}

/** Positionen für einen Wareneingang aus den offenen Mengen einer Rechnung. */
export function openLines(stock: InvoiceStock): { item_id: string; item_number: string; item_name: string; quantity: string }[] {
  return stock.lines
    .filter((l) => Number(l.open) > 0)
    .map((l) => ({ item_id: l.item_id, item_number: l.item_number, item_name: l.item_name, quantity: String(Number(l.open)) }));
}

export const MOVEMENT_LABEL: Record<MovementKind, string> = {
  receipt: "Wareneingang",
  issue: "Abgang",
  correction: "Umbuchung",
  inventory: "Inventur",
};

/** Gründe für Umbuchungen (seit 0.6); bei „Sonstiges“ ist die Notiz Pflicht. */
export type ReasonKind = "own_use" | "loss" | "sample" | "correction" | "other";
export const REASON_LABEL: Record<ReasonKind, string> = {
  own_use: "Eigenverbrauch",
  loss: "Bruch/Schwund",
  sample: "Muster",
  correction: "Korrektur",
  other: "Sonstiges",
};
export const REASON_KINDS = Object.keys(REASON_LABEL) as ReasonKind[];

export type CorrectionRow = {
  id: string;
  item_id: string;
  parent_id: string | null;
  number: string | null;
  name: string | null;
  unit: string | null;
  quantity: string;
  movement_date: string;
  reason_kind: ReasonKind;
  reason: string | null;
  created_by_name: string | null;
  created_at: string;
  reverses_id: string | null;
  reversed: boolean;
};

export function useCorrections(params: {
  q?: string;
  reason_kind?: ReasonKind;
  date_from?: string;
  date_to?: string;
  limit: number;
  offset: number;
}) {
  return useQuery({
    queryKey: [...KEY, "corrections", params],
    queryFn: () => http.get<{ total: number; items: CorrectionRow[] }>(`/api/lager/corrections${query(params)}`),
    placeholderData: (prev) => prev,
  });
}
export const RECEIPT_STATUS_LABEL: Record<ReceiptStatus, string> = {
  draft: "Entwurf",
  booked: "Gebucht",
  cancelled: "Storniert",
};

/** Menge mit Einheit, z. B. "12 Stück" oder "2,5 Meter". */
export function formatQty(value: string | number, unit?: string): string {
  const n = formatNumber(value);
  return unit ? `${n} ${UNITS[unit] ?? unit}` : n;
}

/** Menge mit Vorzeichen für Bewegungen: "+5", "−2". */
export function signedQty(value: string | number): string {
  const n = Number(value);
  return n > 0 ? `+${formatNumber(n)}` : `−${formatNumber(Math.abs(n))}`;
}

/** Zustand des Bestands für Hervorhebung: negativ, unter Mindestbestand (gemessen am
 * verfügbaren Bestand, falls angegeben) oder in Ordnung. */
export function stockState(
  stock: string,
  min: string | null,
  tracked = true,
  available: string = stock,
): "negative" | "below" | "ok" {
  if (!tracked) return "ok";
  if (Number(stock) < 0) return "negative";
  if (min !== null && Number(available) < Number(min)) return "below";
  return "ok";
}

/** Kennzahlen für den Kopf der Artikelseite: Bestand und (mit Aufträgen) verfügbar;
 *  Leistungen und nicht geführte Artikel ohne Kennzahlen. */
export function stockFigures(data: ItemStock): { label: string; value: string; tone?: "warn" }[] {
  if (data.kind === "service" || !data.tracked) return [];
  const state = stockState(data.stock, data.min_stock, true, data.available);
  const tone = state === "ok" ? undefined : ("warn" as const);
  const figures: { label: string; value: string; tone?: "warn" }[] = [
    { label: "Bestand", value: formatQty(data.stock, data.unit), tone: Number(data.stock) < 0 ? "warn" : undefined },
  ];
  if (data.orders_installed) figures.push({ label: "Verfügbar", value: formatQty(data.available, data.unit), tone });
  else if (tone) figures[0].tone = tone;
  return figures;
}

/** Herkunft einer Bewegung als Link (Wareneingang, Inventur, Auftrag), sonst null. */
export function sourceLink(m: Pick<Movement, "source" | "source_id">): string | null {
  if (!m.source_id) return null;
  if (m.source === "lager.receipt") return `/lager/wareneingang/${m.source_id}`;
  if (m.source === "lager.inventory") return `/lager/inventur/${m.source_id}`;
  if (m.source === "auftraege.order") return `/auftraege/${m.source_id}`;
  if (m.source === "maerkte.market") return `/maerkte/${m.source_id}`; // seit 0.81
  return null;
}

/** Modul Aufträge im Mandanten aktiv: Spalten „reserviert“ und „verfügbar“ zeigen. */
export function useOrdersActive(): boolean {
  return useMe().data?.modules.includes("auftraege") ?? false;
}

/** Modul Eingangsrechnungen im Mandanten aktiv: Wareneingang mit Rechnung verknüpfen. */
export function useInvoicesActive(): boolean {
  return useMe().data?.modules.includes("eingangsrechnungen") ?? false;
}

/** Seite des Artikels, zu dem eine Zeile gehört (Varianten beim Grundartikel). */
export function itemLink(row: { item_id: string; parent_id?: string | null }): string {
  return `/artikel/${row.parent_id ?? row.item_id}`;
}

export function todayIso(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

/** Mutation, danach alle Lager-Abfragen neu laden. */
export function useLagerMutation<T, V>(fn: (v: V) => Promise<T>) {
  const qc = useQueryClient();
  return useMutation({ mutationFn: fn, onSuccess: () => qc.invalidateQueries({ queryKey: KEY }) });
}

export function useCategories() {
  return useQuery({ queryKey: [...KEY, "categories"], queryFn: () => http.get<Category[]>("/api/lager/categories") });
}

export function useStock(params: { q?: string; category_id?: string; filter?: StockFilter; limit: number; offset: number }) {
  return useQuery({
    queryKey: [...KEY, "stock", params],
    queryFn: () => http.get<StockList>(`/api/lager/stock${query(params)}`),
    placeholderData: (prev) => prev,
  });
}

export function useSummary() {
  return useQuery({ queryKey: [...KEY, "summary"], queryFn: () => http.get<Summary>("/api/lager/summary") });
}

export function useItemStock(itemId: string) {
  return useQuery({ queryKey: [...KEY, "item", itemId], queryFn: () => http.get<ItemStock>(`/api/lager/items/${itemId}`) });
}

export function useOrderStock(orderId: string) {
  return useQuery({ queryKey: [...KEY, "order", orderId], queryFn: () => http.get<OrderStock>(`/api/lager/orders/${orderId}`) });
}

export function useInvoiceStock(invoiceId: string | null | undefined) {
  return useQuery({
    queryKey: [...KEY, "invoice", invoiceId],
    queryFn: () => http.get<InvoiceStock>(`/api/lager/invoices/${invoiceId}`),
    enabled: !!invoiceId,
  });
}

export function useInvoiceChoices(partyId: string | null, enabled: boolean) {
  return useQuery({
    queryKey: [...KEY, "invoice-choices", partyId],
    queryFn: () => http.get<InvoiceChoice[]>(`/api/lager/invoices${query({ party_id: partyId ?? undefined })}`),
    enabled: enabled && !!partyId,
  });
}

export function useReceipts(params: {
  q?: string;
  status?: string;
  party_id?: string;
  without_invoice?: boolean;
  limit: number;
  offset: number;
}) {
  return useQuery({
    queryKey: [...KEY, "receipts", params],
    queryFn: () => http.get<{ total: number; items: ReceiptListItem[] }>(`/api/lager/receipts${query(params)}`),
    placeholderData: (prev) => prev,
  });
}

export function useReceipt(id: string | undefined) {
  return useQuery({
    queryKey: [...KEY, "receipt", id],
    queryFn: () => http.get<Receipt>(`/api/lager/receipts/${id}`),
    enabled: !!id,
  });
}

export function useInventories() {
  return useQuery({ queryKey: [...KEY, "inventories"], queryFn: () => http.get<InventoryListItem[]>("/api/lager/inventories") });
}

export function useInventory(id: string) {
  return useQuery({ queryKey: [...KEY, "inventory", id], queryFn: () => http.get<Inventory>(`/api/lager/inventories/${id}`) });
}

export function useReorder() {
  return useQuery({ queryKey: [...KEY, "reorder"], queryFn: () => http.get<ReorderRow[]>("/api/lager/reorder") });
}

export function useDashboard(limit: number) {
  return useQuery({ queryKey: [...KEY, "dashboard", limit], queryFn: () => http.get<Dashboard>(`/api/lager/dashboard${query({ limit })}`) });
}

/** Lagerfähige Artikel für die Positionen eines Wareneingangs. */
export function useProductSearch(q: string) {
  return useQuery({
    queryKey: [...KEY, "products", q],
    queryFn: () => http.get<StockList>(`/api/lager/stock${query({ q, limit: 10 })}`).then((r) => r.items),
    enabled: q.trim().length > 0,
  });
}
