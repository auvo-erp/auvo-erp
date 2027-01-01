// Datenzugriff Märkte (/api/maerkte).
import { ApiError, http, query, useMutation, useQuery, useQueryClient } from "@auvo/core";

export type Account = { connected: boolean; client_id: string | null; missing: string[] | null };
export type Totals = { count: number; refunds: number; amount: string; cash: string; card: string; other: string };
export type MarketInput = {
  name: string;
  location: string | null;
  date_from: string;
  date_to: string;
  booth_fee: string | null;
  note: string | null;
};
export type Market = MarketInput & { id: string; fetched_at: string | null; totals: Totals; open_lines: number };
export type Line = {
  id: string;
  name: string;
  comment: string | null;
  quantity: string;
  amount: string;
  assignment: "open" | "item" | "none" | "deposit";
  item_id: string | null;
  item_number: string | null;
  item_name: string | null;
  invoice_id: string | null;
  /** null bei einer Anzahlung: Zahlung in der Rechnung entfernt */
  invoice_number: string | null;
  stock_booked: boolean;
  /** weitere offene Zeilen desselben Produkts der App */
  same_open: number;
};
export type Sale = {
  id: string;
  number: number | null;
  sold_at: string;
  day: string;
  amount: string;
  cash: string;
  card: string;
  other: string;
  refund: boolean;
  lines: Line[];
};
export type MarketDetail = Market & { days: (Totals & { day: string })[]; sales: Sale[] };
export type AssortmentRow = {
  item_id: string;
  number: string;
  name: string;
  unit: string;
  quantity: string;
  /** eigener Marktpreis; null: Artikelpreis */
  price: string | null;
  item_price: string;
  packed: boolean;
  archived: boolean;
  /** null: Lager nicht aktiv oder Bestand nicht geführt */
  stock: string | null;
  sold: string;
  app: "missing" | "current" | "changed";
  /** Variante: Grundartikel und, wenn sie in der App ein eigenes Produkt ist, der Grund */
  parent_id: string | null;
  parent_name: string | null;
  variant_label: string | null;
  single: string | null;
};
export type VariantHit = { id: string; number: string; label: string; price_gross: string; stock: string | null };
export type Leftover = { number: string; name: string };
export type AssortmentInput = { quantity: string; price: string | null; packed: boolean };
export type PushResult = { created: number; updated: number; unchanged: number };
export type PrintKind = "packliste" | "preisschilder" | "bestellzettel" | "notbelege";
export type ItemHit = { id: string; number: string; name: string; price_gross: string; has_variants?: boolean };
export type InvoiceHit = {
  id: string;
  number: string | null;
  kind: string;
  party_name: string;
  order_number: string | null;
  open_amount: string;
};
export type Assignment = { assignment: Line["assignment"]; item_id: string | null; invoice_id?: string; same: boolean };
export type ClosingInput = { opening: string; paid_in: string; paid_out: string; counted: string; note: string | null };
export type ClosingDay = {
  day: string;
  /** Barverkäufe laut App, aktuell */
  cash_sales: string;
  saved: (ClosingInput & { cash_sales: string; expected: string; difference: string }) | null;
};
export type ClosingView = {
  days: ClosingDay[];
  stock: { active: boolean; pending: number; booked: number };
  result: {
    small_business: boolean;
    revenue: string;
    deposits: string;
    goods: string;
    fees: string;
    booth_fee: string;
    profit: string;
    fees_missing: number;
    without_item: number;
    without_price: number;
  };
};

const KEY = ["maerkte"];
const BASE = "/api/maerkte";

export function useAccount() {
  return useQuery({ queryKey: [...KEY, "zugang"], queryFn: () => http.get<Account>(`${BASE}/account`) });
}

export function useMarkets() {
  return useQuery({ queryKey: [...KEY, "liste"], queryFn: () => http.get<Market[]>(`${BASE}/markets`) });
}

export function useMarket(id: string) {
  return useQuery({ queryKey: [...KEY, "markt", id], queryFn: () => http.get<MarketDetail>(`${BASE}/markets/${id}`) });
}

export function useAssortment(id: string) {
  return useQuery({
    queryKey: [...KEY, "sortiment", id],
    queryFn: () => http.get<AssortmentRow[]>(`${BASE}/markets/${id}/assortment`),
  });
}

export function useLeftovers() {
  return useQuery({ queryKey: [...KEY, "einzelprodukte"], queryFn: () => http.get<Leftover[]>(`${BASE}/leftovers`) });
}

export function useClosing(id: string) {
  return useQuery({ queryKey: [...KEY, "abschluss", id], queryFn: () => http.get<ClosingView>(`${BASE}/markets/${id}/closing`) });
}

export function useInvoiceSearch(q: string) {
  return useQuery({
    queryKey: [...KEY, "rechnungen", q],
    queryFn: () => http.get<InvoiceHit[]>(`${BASE}/invoices${query({ q })}`),
    placeholderData: (prev) => prev,
  });
}

/** `grouped`: mehrere passende Varianten als ein Treffer (Grundartikel) */
export function useItemSearch(q: string, grouped = false) {
  return useQuery({
    queryKey: [...KEY, "artikel", q, grouped],
    queryFn: () => http.get<ItemHit[]>(`${BASE}/items${query({ q, grouped: grouped || undefined })}`),
    enabled: q.trim().length > 0,
    placeholderData: (prev) => prev,
  });
}

/** Schreibender Aufruf; danach lädt alles vom Modul neu. */
export function useMarketMutation<V, R>(fn: (vars: V) => Promise<R>) {
  const client = useQueryClient();
  return useMutation({ mutationFn: fn, onSuccess: () => client.invalidateQueries({ queryKey: KEY }) });
}

export const saveMarket = ({ id, body }: { id?: string; body: MarketInput }) =>
  id ? http.put<Market>(`${BASE}/markets/${id}`, body) : http.post<Market>(`${BASE}/markets`, body);
export const deleteMarket = (id: string) => http.del(`${BASE}/markets/${id}`);
export const fetchSales = (id: string) => http.post<{ added: number; warning: string | null }>(`${BASE}/markets/${id}/fetch`, {});
export const assignLine = ({ id, body }: { id: string; body: Assignment }) =>
  http.put<{ changed: number }>(`${BASE}/lines/${id}/assignment`, body);
export const saveClosing = ({ id, day, body }: { id: string; day: string; body: ClosingInput }) =>
  http.put(`${BASE}/markets/${id}/closings/${day}`, body);
export const closingBlob = (id: string, day: string) => http.blob(`${BASE}/markets/${id}/closings/${day}/print`);
export const bookStock = (id: string) => http.post(`${BASE}/markets/${id}/stock`, {});
export const undoStock = (id: string) => http.del(`${BASE}/markets/${id}/stock`);
export const saveAssortment = ({ id, itemId, body }: { id: string; itemId: string; body: AssortmentInput }) =>
  http.put(`${BASE}/markets/${id}/assortment/${itemId}`, body);
/** Mengen mehrerer Artikel auf einmal; `null`: kommt nicht mit. */
export const saveQuantities = ({ id, items }: { id: string; items: { item_id: string; quantity: string | null }[] }) =>
  http.put(`${BASE}/markets/${id}/assortment`, { items });
export const fetchVariants = (itemId: string) => http.get<VariantHit[]>(`${BASE}/items/${itemId}/variants`);
export const clearLeftovers = () => http.del(`${BASE}/leftovers`);
export const removeAssortment = ({ id, itemId }: { id: string; itemId: string }) => http.del(`${BASE}/markets/${id}/assortment/${itemId}`);
export const copyAssortment = ({ id, from }: { id: string; from: string }) =>
  http.post<{ added: number }>(`${BASE}/markets/${id}/assortment/copy`, { market_id: from });
export const pushAssortment = (id: string) => http.post<PushResult>(`${BASE}/markets/${id}/push`, {});
export const printBlob = (id: string, kind: PrintKind, count: number) => http.blob(`${BASE}/markets/${id}/print/${kind}${query({ count })}`);
export const saveAccount = (body: { client_id: string; key: string }) => http.put<Account>(`${BASE}/account`, body);
export const testAccount = () => http.post<Account>(`${BASE}/account/test`, {});
export const deleteAccount = () => http.del(`${BASE}/account`);

export function errorText(err: unknown): string {
  if (err instanceof ApiError) return Object.values(err.fields)[0] ?? err.message;
  return err instanceof Error ? err.message : String(err);
}
