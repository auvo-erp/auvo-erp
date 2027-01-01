// Datenzugriff und Hilfen für das Modul Bestellungen (/api/bestellungen).
import { formatNumber, http, query, UNITS, useMe, useMutation, useQuery, useQueryClient } from "@auvo/core";

export type Status = "draft" | "ordered" | "partial" | "received" | "cancelled";
export type Channel = "webshop" | "mail" | "other";

export const STATUS_LABEL: Record<Status, string> = {
  draft: "Entwurf",
  ordered: "Bestellt",
  partial: "Teilweise geliefert",
  received: "Geliefert",
  cancelled: "Storniert",
};
export const CHANNEL_LABEL: Record<Channel, string> = { webshop: "im Webshop", mail: "per Mail", other: "anders" };

export type Line = {
  id: string;
  position: number;
  item_id: string | null;
  item_number: string | null;
  name: string;
  supplier_number: string | null;
  quantity: string;
  unit: string;
  price_net: string | null;
  total_net: string | null;
  note: string | null;
  sales_order_id: string | null;
  sales_order_number: string | null;
  received: string;
  open: string;
  /** Lieferung läuft über den Wareneingang im Lager */
  via_stock: boolean;
  /** Nummer gilt für den Grundartikel, Größe/Farbe im Webshop wählen */
  number_inherited: boolean;
};

export type Receipt = {
  id: string;
  number: string | null;
  status: "draft" | "booked" | "cancelled";
  receipt_date: string;
  delivery_note: string | null;
  quantity: string;
};

export type Order = {
  id: string;
  number: string | null;
  status: Status;
  party_id: string;
  party_name: string;
  contact_id: string | null;
  order_date: string;
  channel: Channel | null;
  usual_channel: Channel;
  supplier_reference: string | null;
  expected_date: string | null;
  overdue: boolean;
  show_prices: boolean;
  message: string | null;
  notes: string | null;
  total_net: string;
  revision: number;
  has_pdf: boolean;
  ordered_at: string | null;
  sent_at: string | null;
  closed_at: string | null;
  cancelled_at: string | null;
  reason: string | null;
  created_at: string;
  lines: Line[];
  receipts: Receipt[];
  stock_enabled: boolean;
};

export type OrderListItem = Pick<
  Order,
  "id" | "number" | "status" | "party_id" | "party_name" | "order_date" | "expected_date" | "overdue" | "supplier_reference" | "total_net"
> & { line_count: number; open_count: number };
export type OrderListData = { items: OrderListItem[]; total: number; limit: number; offset: number };

export type LineInput = {
  item_id: string | null;
  name: string | null;
  supplier_number: string | null;
  quantity: string;
  unit: string;
  price_net: string | null;
  note: string | null;
  sales_order_id: string | null;
};
export type OrderInput = Partial<{
  party_id: string;
  contact_id: string | null;
  supplier_reference: string | null;
  expected_date: string | null;
  show_prices: boolean;
  message: string | null;
  notes: string | null;
  lines: LineInput[];
}>;

export type ItemHit = {
  id: string;
  number: string;
  name: string;
  unit: string;
  variants: number;
  supplier_number: string | null;
  number_inherited: boolean;
  price_net: string | null;
};
export type VariantCell = Omit<ItemHit, "variants"> & { options: string[]; available: string | null };
export type Variants = { id: string; name: string; axes: string[]; values: string[][]; items: VariantCell[] };

export type Supplier = { party_id: string; party_name: string; supplier_number: string | null; last_price_net: string | null };
export type Need = {
  item_id: string;
  number: string;
  name: string;
  unit: string;
  stock: string;
  reserved: string;
  min_stock: string | null;
  ordered: string;
  draft: string;
  missing: string;
  reasons: { label: string; link: string | null; quantity: string }[];
  suppliers: Supplier[];
};
export type SalesNeed = Pick<Need, "item_id" | "number" | "name" | "unit" | "ordered" | "missing" | "suppliers"> & {
  quantity: string;
  available: string | null;
};
export type SalesOrderView = { needs: SalesNeed[]; orders: OrderListItem[] };
export type CollectLine = { party_id: string; item_id: string; quantity: string; sales_order_id?: string };
export type Collected = { id: string; number: string | null; party_name: string; lines: number };
export type DashboardData = { draft_count: number; open_count: number; open_net: string; overdue_count: number; items: OrderListItem[] };

// ---------- Eingangsrechnungen (seit 0.73) ----------

export type Hint = { level: "warn" | "info"; text: string };
/** Bestellposition im Abgleich; `here` ist die Menge auf dem betrachteten Beleg. */
export type MatchRow = {
  line_id: string;
  order_id: string;
  order_number: string | null;
  name: string;
  item_number: string | null;
  unit: string;
  sales_order_number: string | null;
  ordered: string;
  received: string;
  charged: string;
  here: string;
  price_net: string | null;
  invoice_price_net: string | null;
  hints: Hint[];
};
export type RestRow = { position: number; name: string; quantity: string; net: string; extra: boolean; chosen: boolean };
export type InvoiceOrder = Pick<Order, "id" | "number" | "status" | "order_date" | "supplier_reference" | "total_net">;
export type InvoiceView = {
  linkable: boolean;
  orders: InvoiceOrder[];
  rows: MatchRow[];
  rest: RestRow[];
  chosen: { position: number; name: string }[];
  warnings: number;
};
export type OrderChoice = InvoiceOrder & { reason: string | null };
export type LinkedInvoice = {
  id: string;
  number: string | null;
  supplier_number: string | null;
  kind: "invoice" | "credit_note";
  status: string;
  invoice_date: string | null;
  total_net: string;
};
export type OrderInvoices = { invoices: LinkedInvoice[]; rows: MatchRow[] };
export type CostRow = {
  label: string;
  source: "invoice" | "order" | "stock";
  order_id: string | null;
  order_number: string | null;
  quantity: string;
  unit: string;
  amount: string | null;
};
export type Costs = {
  gross: boolean;
  value: string;
  material: string;
  extras: string;
  total: string;
  rest: string;
  estimated: boolean;
  rows: CostRow[];
};

// ---------- Abfragen ----------

const KEY = ["bestellungen"] as const;
const BASE = "/api/bestellungen";

export function useOrders(params: { q?: string; status?: string; party_id?: string; limit: number; offset?: number }) {
  return useQuery({
    queryKey: [...KEY, "orders", params],
    queryFn: () => http.get<OrderListData>(`${BASE}/orders${query(params)}`),
    placeholderData: (previous) => previous,
  });
}

export function useOrder(id: string | undefined) {
  return useQuery({ queryKey: [...KEY, "order", id], queryFn: () => http.get<Order>(`${BASE}/orders/${id}`), enabled: !!id });
}

export function useItemSearch(q: string, partyId: string | null) {
  return useQuery({
    queryKey: [...KEY, "items", q, partyId],
    queryFn: () => http.get<ItemHit[]>(`${BASE}/items${query({ q, party_id: partyId })}`),
    enabled: q.trim().length > 1,
    placeholderData: (previous) => previous,
  });
}

export function useVariants(itemId: string | null, partyId: string | null) {
  return useQuery({
    queryKey: [...KEY, "variants", itemId, partyId],
    queryFn: () => http.get<Variants>(`${BASE}/items/${itemId}/variants${query({ party_id: partyId })}`),
    enabled: !!itemId,
  });
}

export function useNeeds() {
  return useQuery({ queryKey: [...KEY, "needs"], queryFn: () => http.get<Need[]>(`${BASE}/needs`) });
}

export function useSalesOrder(id: string) {
  return useQuery({ queryKey: [...KEY, "sales-order", id], queryFn: () => http.get<SalesOrderView>(`${BASE}/sales-orders/${id}`) });
}

export function useCosts(id: string) {
  return useQuery({ queryKey: [...KEY, "costs", id], queryFn: () => http.get<Costs>(`${BASE}/sales-orders/${id}/costs`) });
}

export const invoiceUrl = (id: string) => `${BASE}/invoices/${id}`;

export function useInvoiceView(id: string) {
  return useQuery({ queryKey: [...KEY, "invoice", id], queryFn: () => http.get<InvoiceView>(invoiceUrl(id)) });
}

export function useInvoiceChoices(id: string, enabled: boolean) {
  return useQuery({
    queryKey: [...KEY, "invoice-choices", id],
    queryFn: () => http.get<OrderChoice[]>(`${invoiceUrl(id)}/choices`),
    enabled,
  });
}

export function useOrderInvoices(id: string, enabled: boolean) {
  return useQuery({ queryKey: [...KEY, "order-invoices", id], queryFn: () => http.get<OrderInvoices>(`${BASE}/orders/${id}/invoices`), enabled });
}

export function useReceiptChoices(orderId: string, enabled: boolean) {
  return useQuery({
    queryKey: [...KEY, "receipt-choices", orderId],
    queryFn: () => http.get<Receipt[]>(`${BASE}/orders/${orderId}/receipt-choices`),
    enabled,
  });
}

export function useDashboard(limit: number) {
  return useQuery({ queryKey: [...KEY, "dashboard", limit], queryFn: () => http.get<DashboardData>(`${BASE}/dashboard${query({ limit })}`) });
}

export type Contact = { id: string; first_name: string | null; last_name: string; email: string | null; is_primary: boolean };
export type Party = { id: string; display_name: string; email: string | null; is_supplier: boolean; contacts: Contact[] };

export function useParty(id: string | null | undefined) {
  return useQuery({ queryKey: [...KEY, "party", id], queryFn: () => http.get<Party>(`/api/parties/${id}`), enabled: !!id });
}

/** Mutation, danach Bestellungen und Lager neu laden. */
export function useOrderMutation<T, V = void>(fn: (vars: V) => Promise<T>) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: async () => {
      await client.invalidateQueries({ queryKey: KEY });
      await client.invalidateQueries({ queryKey: ["lager"] });
    },
  });
}

export const orderUrl = (id: string) => `${BASE}/orders/${id}`;
export const collectNeeds = (lines: CollectLine[]) => http.post<Collected[]>(`${BASE}/collect`, { lines });

// ---------- Hilfen ----------

export function useModule(id: string): boolean {
  return useMe().data?.modules.includes(id) ?? false;
}

/** Menge mit Einheit, z. B. „4 Stück“. */
export function formatQty(value: string | number, unit?: string | null): string {
  return unit ? `${formatNumber(value)} ${UNITS[unit] ?? unit}` : formatNumber(value);
}

/** Menge zum Einlesen im Webshop: ohne Tausenderpunkt, deutsches Komma. */
export function plainQty(value: string): string {
  return String(Number(value)).replace(".", ",");
}

/** Liste für die Schnellbestellung: Artikelnummer und Menge, mit Tabulator getrennt. */
export function shopList(lines: Pick<Line, "supplier_number" | "quantity">[]): string {
  return lines
    .filter((l) => l.supplier_number)
    .map((l) => `${l.supplier_number}\t${plainQty(l.quantity)}`)
    .join("\n");
}
