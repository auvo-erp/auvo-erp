// Datenzugriff für das Modul Shop (/api/shop).
import { http, query, useMutation, useQuery, useQueryClient } from "@auvo/core";

export const KEY = ["shop"] as const;

export type System = "shopware" | "prestashop" | "shopify";

export const SYSTEMS: { value: System; label: string }[] = [
  { value: "shopware", label: "Shopware 6" },
  { value: "prestashop", label: "PrestaShop (vorläufig)" },
  { value: "shopify", label: "Shopify (vorläufig)" },
];

export const SYSTEM_LABEL: Record<string, string> = Object.fromEntries(SYSTEMS.map((s) => [s.value, s.label]));

export type Connection = {
  id: string;
  name: string;
  system: System;
  base_url: string;
  client_id: string | null;
  has_secret: boolean;
  enabled: boolean;
  sales_channel_id: string | null;
  orders_since: string | null;
  last_sync_at: string | null;
  last_error: string | null;
  last_result: Record<string, number> | null;
  products_linked: number;
  products_pending: number;
  products_unmatched: number;
  products_failed: number;
  orders_review: number;
  catalog: boolean;
};

export type ConnectionInput = {
  name: string;
  system: System;
  base_url: string;
  client_id: string | null;
  secret: string | null;
  enabled: boolean;
  sales_channel_id: string | null;
  orders_since: string | null;
};

export type SalesChannel = { id: string; name: string };

export type ProductState = "linked" | "pending" | "unmatched";

export type ShopProduct = {
  id: string;
  state: ProductState;
  item_id: string | null;
  item_parent_id: string | null;
  item_number: string | null;
  item_name: string | null;
  external_id: string | null;
  sku: string | null;
  name: string | null;
  is_variant: boolean;
  pushed_stock: string | null;
  last_error: string | null;
  category_ids: string[];
};

export type Category = {
  id: string;
  parent_id: string | null;
  name: string;
  position: number;
  active: boolean;
  /** falsch: später im Shop angelegt, nur angezeigt */
  managed: boolean;
  in_shop: boolean;
  last_error: string | null;
  product_count: number;
};

/** Kategorien als Baum in Anzeigereihenfolge, mit Tiefe und Pfad. */
export type CategoryNode = Category & { depth: number; path: string };

export function categoryTree(rows: Category[]): CategoryNode[] {
  const children = new Map<string | null, Category[]>();
  const ids = new Set(rows.map((c) => c.id));
  for (const c of rows) {
    const parent = c.parent_id && ids.has(c.parent_id) ? c.parent_id : null;
    children.set(parent, [...(children.get(parent) ?? []), c]);
  }
  const out: CategoryNode[] = [];
  const walk = (parent: string | null, depth: number, prefix: string) => {
    const list = [...(children.get(parent) ?? [])].sort((a, b) => a.position - b.position || a.name.localeCompare(b.name));
    for (const c of list) {
      const path = prefix ? `${prefix} › ${c.name}` : c.name;
      out.push({ ...c, depth, path });
      walk(c.id, depth + 1, path);
    }
  };
  walk(null, 0, "");
  return out;
}

export type OrderState = "imported" | "review" | "skipped";

export type ShopOrder = {
  id: string;
  connection_id: string;
  connection_name: string;
  number: string | null;
  ordered_at: string | null;
  customer_name: string | null;
  total_gross: string | null;
  shop_state: string | null;
  payment_state: string | null;
  state: OrderState;
  message: string | null;
  order_id: string | null;
  order_number: string | null;
  order_status: string | null;
  status_pushed_at: string | null;
};

export type ItemHit = { id: string; number: string; name: string; variant_count: number };

/** Kurzfassung des letzten Abgleichs für die Karte der Verbindung. */
export const RESULT_LABEL: Record<string, string> = {
  products_created: "Artikel angelegt",
  products_updated: "Artikel aktualisiert",
  products_found: "Produkte neu gefunden",
  stock_pushed: "Bestände gemeldet",
  orders_imported: "Aufträge angelegt",
  orders_confirmed: "davon bestätigt",
  orders_review: "Bestellungen zu klären",
  orders_cancelled: "im Shop storniert",
  status_pushed: "erledigt gemeldet",
  categories_created: "Kategorien angelegt",
  categories_updated: "Kategorien geändert",
  categories_deleted: "Kategorien gelöscht",
  categories_found: "Kategorien nur im Shop",
  product_categories: "Artikel neu einsortiert",
  errors: "Fehler",
};

function useInvalidate() {
  const qc = useQueryClient();
  return () => qc.invalidateQueries({ queryKey: KEY });
}

export function useShopMutation<A, R>(fn: (arg: A) => Promise<R>) {
  const invalidate = useInvalidate();
  return useMutation({ mutationFn: fn, onSuccess: () => invalidate() });
}

export function useConnections() {
  return useQuery({ queryKey: [...KEY, "connections"], queryFn: () => http.get<Connection[]>("/api/shop/connections") });
}

export function useProducts(
  connectionId: string | undefined,
  params: { state?: string; q?: string; category_id?: string; limit: number; offset: number },
) {
  return useQuery({
    queryKey: [...KEY, "products", connectionId, params],
    queryFn: () =>
      http.get<{ total: number; items: ShopProduct[] }>(
        `/api/shop/connections/${connectionId}/products${query({ ...params, q: params.q || undefined })}`,
      ),
    enabled: Boolean(connectionId),
  });
}

export function useShopOrders(params: { state?: string; q?: string; connection_id?: string; limit: number; offset: number }) {
  return useQuery({
    queryKey: [...KEY, "orders", params],
    queryFn: () => http.get<{ total: number; items: ShopOrder[] }>(`/api/shop/orders${query(params)}`),
  });
}

/** Produkte (Grundartikel) im Modul Artikel suchen. */
export function useItemSearch(q: string, variants = false) {
  return useQuery({
    queryKey: [...KEY, "items", q, variants],
    queryFn: () =>
      http
        .get<{ items: ItemHit[] }>(`/api/artikel/items${query({ q, kind: "product", variants: variants || undefined, limit: 10 })}`)
        .then((r) => r.items),
    enabled: q.trim().length > 0,
  });
}

export function useCategories(connectionId: string | undefined) {
  return useQuery({
    queryKey: [...KEY, "categories", connectionId],
    queryFn: () => http.get<Category[]>(`/api/shop/connections/${connectionId}/categories`),
    enabled: Boolean(connectionId),
  });
}

export function setProductCategories(connectionId: string, body: { product_ids: string[]; add?: string[]; remove?: string[] }) {
  return http.post<{ changed: number }>(`/api/shop/connections/${connectionId}/product-categories`, body);
}
